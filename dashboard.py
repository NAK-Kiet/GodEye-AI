"""Loopback-only workshop dashboard and Factory-AIoT MQTT bridge."""
import argparse
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
import re
import threading
import time
import uuid

import paho.mqtt.client as mqtt

from skywatch_config import (DEVICE_TOPIC, MQTT_HOST, MQTT_USERNAME, RELAY_COMMAND,
                             RELAY_STATE, ROOT, RUNTIME, SENSOR_TOPIC)
from stream_tools import utc_now

DEVICE_TIMEOUT = 8
COMMAND_TIMEOUT = 4
TARGET_ID = re.compile(r"[0-9a-f]{16}")
REQUEST_ID = re.compile(r"[0-9a-f]{32}")
DETECTION_NAME = re.compile(r"lock-\d{8}T\d{6}-\d+\.(?:jpg|mp4)")


class Bridge:
    def __init__(self):
        self.lock = threading.RLock()
        self.started = time.monotonic()
        self.events = deque(maxlen=30)
        self.connected = False
        self.subscribed = False
        self.relay_topics = False
        self.vision_status = None
        self.vision_snapshot = {"status": "idle"}
        self.recent_recognition_keys = deque(maxlen=64)
        self.sensor = self.device = self.relay = self.pending = self.last_command = None
        self.client = None

    def event(self, message):
        self.events.appendleft({"timestamp": utc_now(), "message": message})

    def start(self, password):
        if not password:
            self.event("MQTT waiting for credentials")
            return
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id="skywatch-ui-"+uuid.uuid4().hex[:12],
                                  transport="websockets")
        self.client.username_pw_set(MQTT_USERNAME, password)
        self.client.tls_set()
        self.client.ws_set_options(path="/")
        self.client.reconnect_delay_set(1, 30)
        self.client.on_connect = self.on_connect
        self.client.on_disconnect = self.on_disconnect
        self.client.on_subscribe = self.on_subscribe
        self.client.on_message = self.on_message
        self.client.connect_async(MQTT_HOST, 443, 20)
        self.client.loop_start()

    def on_connect(self, client, userdata, flags, reason_code, properties):
        with self.lock:
            if reason_code.is_failure:
                self.event(f"MQTT refused connection ({reason_code})")
                return
            self.connected = True
            self.event("MQTT connected")
            result, _ = client.subscribe([(SENSOR_TOPIC, 0), (DEVICE_TOPIC, 0), (RELAY_STATE, 0)])
            if result != mqtt.MQTT_ERR_SUCCESS:
                self.event("MQTT subscription request failed")

    def on_subscribe(self, client, userdata, packet_id, reason_codes, properties):
        with self.lock:
            granted = [not code.is_failure for code in reason_codes]
            self.subscribed = len(granted) == 3 and all(granted)
            self.relay_topics = len(granted) == 3 and all(granted[1:])
            self.event("MQTT topics subscribed" if len(granted) == 3 and all(granted) else
                       "Broker refused one or more MQTT topics")

    def on_disconnect(self, client, userdata, flags, reason_code, properties):
        with self.lock:
            self.connected = False
            self.subscribed = False
            self.relay_topics = False
            self.sensor = self.device = self.relay = None
            self.expire_command("MQTT disconnected")
            self.event("MQTT disconnected")

    def on_message(self, client, userdata, message):
        if message.retain or len(message.payload) > 2048:
            return
        try:
            value = json.loads(message.payload)
        except (UnicodeError, ValueError):
            return
        self.ingest(message.topic, value)

    def ingest(self, topic, value):
        if not isinstance(value, dict):
            return
        now = time.monotonic()
        with self.lock:
            if topic == SENSOR_TOPIC:
                d = value.get("distance_cm")
                s = value.get("sensor_status")
                if (s == "ok" and type(d) in (int, float) and 0 < d <= 1000 or
                        s in ("no_echo", "out_of_range") and d is None):
                    previous_status = self.sensor and self.sensor["sensor_status"]
                    if previous_status != s:
                        self.event(f"Ultrasonic sensor {s.replace('_', ' ')}")
                    self.sensor = {"distance_cm": d, "sensor_status": s,
                                   "timestamp_ms": self.timestamp(value), "received": now}
            if topic in (DEVICE_TOPIC, RELAY_STATE):
                boot = value.get("boot_id")
                if not isinstance(boot, str) or not TARGET_ID.fullmatch(boot):
                    return
                if topic == DEVICE_TOPIC and value.get("connectivity_status") == "online":
                    if not self.device or self.device["boot_id"] != boot:
                        self.relay = None
                        self.expire_command("ESP32 session changed")
                        self.event("ESP32 online")
                    self.device = {"boot_id": boot, "last_seen": now,
                                   "relay_ready": value.get("relay_ready") is True}
                if (topic == RELAY_STATE and self.device and self.device["boot_id"] == boot
                        and value.get("state") in ("on", "off")):
                    self.relay = {"state": value["state"], "received": now}
                    request = value.get("request_id")
                    if self.pending and request == self.pending["request_id"]:
                        applied = value["state"] == self.pending["state"]
                        self.last_command = {"state": value["state"], "result": "applied" if applied else "rejected",
                                             "latency_ms": round((time.perf_counter()-self.pending["counter"])*1000, 2)}
                        self.pending = None
                        self.event(f"Relay {self.last_command['result']} ({value['state'].upper()})")

    @staticmethod
    def timestamp(value):
        stamp = value.get("timestamp_ms")
        return stamp if type(stamp) is int and 0 < stamp <= 8_640_000_000_000_000 else None

    def expire_command(self, reason):
        if self.pending:
            self.pending = None
            self.last_command = {"result": reason}
            self.event(f"Relay command expired ({reason})")

    def update_freshness(self, now):
        if self.device and now-self.device["last_seen"] >= DEVICE_TIMEOUT:
            self.device = self.relay = None
            self.expire_command("ESP32 heartbeat lost")
            self.event("ESP32 heartbeat lost")
        if self.pending and now-self.pending["sent"] >= COMMAND_TIMEOUT:
            self.expire_command("no device acknowledgement")

    def command(self, desired):
        with self.lock:
            now = time.monotonic()
            self.update_freshness(now)
            if not self.connected or not self.relay_topics or not self.device or not self.device["relay_ready"]:
                return False, "Relay unavailable"
            if self.pending and desired == "on":
                return False, "A relay command is pending"
            request = uuid.uuid4().hex
            self.pending = {"request_id": request, "state": desired, "sent": now,
                            "counter": time.perf_counter()}
            self.last_command = None
            payload = {"request_id": request, "boot_id": self.device["boot_id"],
                       "state": desired, "issued_at_ms": int(time.time()*1000)}
            # QoS 0 with explicit device acknowledgement keeps disconnected commands
            # out of the MQTT client's resend queue.
            if self.client.publish(RELAY_COMMAND, json.dumps(payload), qos=0, retain=False).rc != mqtt.MQTT_ERR_SUCCESS:
                self.expire_command("publish failed")
                return False, "MQTT publish failed"
            self.event(f"Manual relay {desired.upper()} requested")
            return True, request

    def read_vision(self):
        for attempt in range(3):
            try:
                data = json.loads((RUNTIME / "vision.json").read_text(encoding="utf-8"))
                if (isinstance(data, dict) and isinstance(data.get("status"), str)
                        and type(data.get("updated")) in (int, float)
                        and math.isfinite(data["updated"])):
                    self.vision_snapshot = data
                break
            except (PermissionError, FileNotFoundError):
                if attempt < 2:
                    time.sleep(0.01)
            except (OSError, ValueError):
                break
        vision = self.vision_snapshot
        if vision["status"] not in ("idle", "stopped") and time.time()-vision["updated"] > 5:
            return {**vision, "status": "stale"}
        return vision

    def record_recognition_events(self, history):
        if isinstance(history, list):
            for record in history:
                if not isinstance(record, dict) or record.get("event") != "lock":
                    continue
                key = (record.get("at"), record.get("id"))
                if key in self.recent_recognition_keys:
                    continue
                self.recent_recognition_keys.append(key)
                self.event(f"Recognition event recorded for drone #{record.get('id')}")

    def snapshot(self):
        with self.lock:
            vision = self.read_vision()
            self.record_recognition_events(vision.get("detection_history"))
            now = time.monotonic()
            self.update_freshness(now)
            if vision["status"] != self.vision_status:
                self.vision_status = vision["status"]
                self.event(f"Recognition {self.vision_status}")
            sensor = self.sensor if self.sensor and now-self.sensor["received"] < DEVICE_TIMEOUT else None
            relay = self.relay if self.relay and now-self.relay["received"] < DEVICE_TIMEOUT else None
            return {"mqtt": self.connected, "mqtt_subscribed": self.subscribed,
                    "esp32": bool(self.device), "sensor": sensor,
                    "relay": relay and relay["state"],
                    "relay_ready": bool(self.connected and self.relay_topics and self.device and self.device["relay_ready"]),
                    "pending": bool(self.pending), "last_command": self.last_command,
                    "vision": vision, "uptime_seconds": math.floor(now-self.started),
                    "events": list(self.events)}


ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/radar": ("radar.html", "text/html"), "/radar.js": ("radar.js", "text/javascript"),
          "/style.css": ("style.css", "text/css"), "/media/ingenuity.mp4": ("media/ingenuity.mp4", "video/mp4")}


def handler_for(bridge):
    class Handler(BaseHTTPRequestHandler):
        def valid_host(self):
            port = self.server.server_port
            return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def send(self, status, data, kind="application/json", headers=()):
            if not isinstance(data, bytes):
                data = json.dumps(data, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", kind if kind.startswith(("image/", "video/")) else kind+"; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'")
            for name, value in headers:
                self.send_header(name, value)
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

        def send_replay(self, data):
            headers = [("Accept-Ranges", "bytes")]
            requested = self.headers.get("Range", "")
            match = re.fullmatch(r"bytes=(\d{1,18})?-(\d{1,18})?", requested)
            if not match or not any(match.groups()):
                self.send(200, data, "video/mp4", headers)
                return
            first, last = match.groups()
            size = len(data)
            start = int(first) if first else max(size-int(last), 0)
            end = min(int(last), size-1) if first and last else size-1
            if start > end:
                self.send(416, b"", "video/mp4", headers + [("Content-Range", f"bytes */{size}")])
                return
            headers.append(("Content-Range", f"bytes {start}-{end}/{size}"))
            self.send(206, data[start:end+1], "video/mp4", headers)

        def do_GET(self):
            path = self.path.partition("?")[0]
            if not self.valid_host():
                self.send(403, {"error": "Invalid host"})
            elif path == "/api/status":
                self.send(200, bridge.snapshot())
            elif path == "/api/preview":
                preview = RUNTIME / "preview.jpg"
                try:
                    if time.time() - preview.stat().st_mtime > 3:
                        raise FileNotFoundError
                    image = preview.read_bytes()
                except OSError:
                    self.send(204, b"", "image/jpeg")
                else:
                    self.send(200, image, "image/jpeg")
            elif path == "/favicon.ico":
                self.send(204, b"", "image/x-icon")
            elif path.startswith("/detections/"):
                name = path[len("/detections/"):]
                target = RUNTIME / "detections" / name
                if not DETECTION_NAME.fullmatch(name) or not target.is_file():
                    self.send(404, {"error": "Unknown detection"})
                else:
                    try:
                        data = target.read_bytes()
                    except OSError:
                        self.send(404, {"error": "Unknown detection"})
                    else:
                        self.send(200, data, "video/mp4" if name.endswith(".mp4")
                                  else "image/jpeg")
            elif path in ASSETS:
                name, kind = ASSETS[path]
                try:
                    data = (ROOT / "web" / name).read_bytes()
                except OSError:
                    self.send(404, {"error": "Asset unavailable"})
                else:
                    if kind == "video/mp4":
                        self.send_replay(data)
                    else:
                        self.send(200, data, kind)
            else:
                self.send(404, {"error": "Unknown route"})

        def do_POST(self):
            if (not self.valid_host() or self.headers.get("Origin") != f"http://{self.headers.get('Host')}"
                    or self.headers.get("X-SkyWatch-Action") != "relay"):
                self.send(403, {"error": "Local dashboard origin required"})
                return
            if self.path.partition("?")[0] != "/api/relay":
                self.send(404, {"error": "Unknown route"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 128 or self.headers.get_content_type() != "application/json":
                    raise ValueError
                value = json.loads(self.rfile.read(size))
                desired = value["state"]
                if desired not in ("on", "off"):
                    raise ValueError
            except (TypeError, KeyError, ValueError):
                self.send(400, {"error": "Expected state on or off"})
                return
            accepted, message = bridge.command(desired)
            self.send(202 if accepted else 409, {"accepted": accepted, "message": message})

        def log_message(self, format, *args):
            pass

    return Handler


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=8765, type=int)
    args = parser.parse_args()
    bridge = Bridge()
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(bridge)) as server:
        bridge.start(os.environ.pop("SKYWATCH_MQTT_PASSWORD", ""))
        print(f"GODEYE AI dashboard at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            if bridge.client:
                bridge.client.disconnect()
                bridge.client.loop_stop()
