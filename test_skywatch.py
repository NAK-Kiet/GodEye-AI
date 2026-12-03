"""Offline contract checks with a loopback MQTT 3.1.1 test peer."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import socketserver
import threading
import time
import unittest
from unittest.mock import Mock

import numpy as np
import paho.mqtt.client as mqtt

from dashboard import Bridge, handler_for
from skywatch_config import DEVICE_TOPIC, RELAY_COMMAND, RELAY_STATE, SENSOR_TOPIC
from vision import Detection, DroneTracker, decode

BOOT = "0123456789abcdef"
SENSOR = {"distance_cm": 42.5, "timestamp_ms": 1796100000000, "sensor_status": "ok"}
DEVICE = {"boot_id": BOOT, "connectivity_status": "online", "relay_ready": True}


def wait_until(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def wire_publish(topic, payload):
    topic_bytes = topic.encode()
    content = len(topic_bytes).to_bytes(2, "big") + topic_bytes + json.dumps(payload).encode()
    length = bytearray()
    remaining = len(content)
    while remaining >= 128:
        length.append(0x80 | remaining % 128)
        remaining //= 128
    length.append(remaining)
    return b"\x30" + bytes(length) + content


class Peer(socketserver.StreamRequestHandler):
    def packet(self):
        head = self.rfile.read(1)
        if not head:
            return 0, b""
        length = 0
        for shift in range(0, 28, 7):
            octet = self.rfile.read(1)[0]
            length += (octet & 127) << shift
            if not octet & 128:
                return head[0], self.rfile.read(length)
        raise ValueError("Invalid MQTT packet length")

    def handle(self):
        if self.packet()[0] != 0x10:
            return
        self.wfile.write(b"\x20\x02\x00\x00")
        header, body = self.packet()
        if header != 0x82:
            return
        self.wfile.write(b"\x90\x05" + body[:2] + b"\x00\x00\x00")
        self.wfile.write(wire_publish(DEVICE_TOPIC, DEVICE) + wire_publish(SENSOR_TOPIC, SENSOR))
        self.server.connections += 1
        if self.server.connections == 1:
            self.server.drop_first.wait(15)
            return
        while True:
            header, body = self.packet()
            if header == 0x30:
                length = int.from_bytes(body[:2], "big")
                if body[2:2+length].decode() == RELAY_COMMAND:
                    request = json.loads(body[2+length:])
                    self.wfile.write(wire_publish(RELAY_STATE, request))
            elif header in (0, 0xE0):
                return
            elif header == 0xC0:
                self.wfile.write(b"\xd0\x00")


class Tests(unittest.TestCase):
    def test_loopback_mqtt_reconnect_and_manual_feedback(self):
        bridge = Bridge()
        with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Peer) as server:
            server.daemon_threads = True
            server.connections, server.drop_first = 0, threading.Event()
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
            bridge.client = client
            client.on_connect, client.on_subscribe = bridge.on_connect, bridge.on_subscribe
            client.on_disconnect, client.on_message = bridge.on_disconnect, bridge.on_message
            client.reconnect_delay_set(1, 1)
            client.connect_async("127.0.0.1", server.server_address[1], 5)
            client.loop_start()
            try:
                self.assertTrue(wait_until(lambda: bridge.snapshot()["sensor"] is not None))
                self.assertEqual(bridge.snapshot()["sensor"]["distance_cm"], 42.5)
                server.drop_first.set()
                self.assertTrue(wait_until(lambda: not bridge.snapshot()["mqtt"]))
                self.assertIsNone(bridge.snapshot()["sensor"])
                self.assertFalse(bridge.command("on")[0])
                began = time.monotonic()
                self.assertTrue(wait_until(lambda: server.connections == 2 and bridge.snapshot()["relay_ready"]))
                print(f"Loopback MQTT reconnected in {time.monotonic()-began:.3f}s")
                for state in ("on", "off"):
                    self.assertTrue(bridge.command(state)[0])
                    self.assertTrue(wait_until(lambda: bridge.snapshot()["last_command"] is not None))
                    result = bridge.snapshot()["last_command"]
                    self.assertEqual((result["state"], result["result"]), (state, "applied"))
                    print(f"Loopback relay {state} acknowledged in {result['latency_ms']} ms")
            finally:
                server.drop_first.set()
                client.disconnect()
                client.loop_stop()
                server.shutdown()
                thread.join(2)

    def test_stale_sensor_device_and_invalid_feedback(self):
        bridge = Bridge()
        bridge.connected = bridge.relay_topics = True
        bridge.client = Mock()
        bridge.client.publish.return_value.rc = mqtt.MQTT_ERR_SUCCESS
        bridge.ingest(SENSOR_TOPIC, {"distance_cm": float("inf"), "sensor_status": "ok"})
        self.assertIsNone(bridge.snapshot()["sensor"])
        bridge.ingest(SENSOR_TOPIC, {**SENSOR, "distance_cm": None, "sensor_status": "no_echo"})
        self.assertEqual(bridge.snapshot()["sensor"]["sensor_status"], "no_echo")
        bridge.ingest(DEVICE_TOPIC, DEVICE)
        accepted, request = bridge.command("on")
        self.assertTrue(accepted)
        bridge.ingest(RELAY_STATE, {"state": "on", "boot_id": "1111111111111111", "request_id": request})
        self.assertTrue(bridge.snapshot()["pending"])
        bridge.sensor["received"] -= 9
        bridge.device["last_seen"] -= 9
        snapshot = bridge.snapshot()
        self.assertIsNone(snapshot["sensor"])
        self.assertFalse(snapshot["esp32"])
        self.assertFalse(snapshot["relay_ready"])
        self.assertFalse(snapshot["pending"])

    def test_dashboard_http_and_relay_origin(self):
        bridge = Bridge()
        with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(bridge)) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)

            def request(method, path, body=None, headers=None):
                connection.request(method, path, body=body, headers=headers or {})
                response = connection.getresponse()
                return response.status, response.read()

            try:
                root = request("GET", "/")
                self.assertEqual(root[0], 200)
                self.assertIn(b"SIMULATED", root[1])
                self.assertEqual(request("GET", "/?utm_source=chatgpt.com"), root)
                self.assertEqual(request("GET", "/unknown?utm_source=chatgpt.com")[0], 404)
                self.assertEqual(request("GET", "/app.js")[0], 200)
                radar_status, radar_html = request("GET", "/radar")
                self.assertEqual(radar_status, 200)
                self.assertIn(b"SIMULATED RADAR", radar_html)
                self.assertIn(b'src="/radar.js"', radar_html)
                self.assertEqual(request("GET", "/radar.js")[0], 200)
                self.assertEqual(request("GET", "/style.css?v=1"), request("GET", "/style.css"))
                status, body = request("GET", "/api/status?v=1")
                self.assertEqual(status, 200)
                self.assertFalse(json.loads(body)["mqtt"])
                self.assertEqual(request("GET", "/", headers={"Host": "foreign.invalid"})[0], 403)
                headers = {"Content-Type": "application/json", "X-SkyWatch-Action": "relay"}
                self.assertEqual(request("POST", "/api/relay", '{"state":"on"}', headers)[0], 403)
                headers["Origin"] = f"http://127.0.0.1:{server.server_port}"
                self.assertEqual(request("POST", "/api/relay", '{"state":"bad"}', headers)[0], 400)
                self.assertEqual(request("POST", "/api/relay", '{"state":"on"}', headers)[0], 409)
            finally:
                connection.close()
                server.shutdown()
                thread.join(2)

    def test_firmware_contract_and_disarmed_bench_pins(self):
        from skywatch_config import ROOT

        firmware = (ROOT / "firmware/main/skywatch.c").read_text()
        for topic in (DEVICE_TOPIC, RELAY_COMMAND, RELAY_STATE, SENSOR_TOPIC):
            self.assertIn(f'"{topic}"', firmware)
        kconfig = (ROOT / "firmware/main/Kconfig.projbuild").read_text()
        self.assertEqual(kconfig.count("default -1"), 3)
        self.assertIn("default n", kconfig.split("config SKYWATCH_RELAY_ARM", 1)[1])
        defaults = set((ROOT / "firmware/sdkconfig.defaults").read_text().splitlines())
        self.assertTrue({
            'CONFIG_IDF_TARGET="esp32"', "CONFIG_ESPTOOLPY_FLASHSIZE_4MB=y",
            "CONFIG_SKYWATCH_TRIGGER_GPIO=25",
            "CONFIG_SKYWATCH_ECHO_GPIO=26", "CONFIG_SKYWATCH_RELAY_GPIO=27",
            "# CONFIG_SKYWATCH_RELAY_ARM is not set",
        }.issubset(defaults))


class VisionTests(unittest.TestCase):
    def test_yolo_tensor_decoding(self):
        output = np.zeros((1, 5, 100), dtype=np.float32)
        output[0, :, 0] = [100, 100, 40, 30, .90]
        output[0, :, 1] = [300, 300, 100, 100, .10]
        detections = decode(output)
        self.assertEqual(len(detections), 1)
        np.testing.assert_allclose(detections[0][0], [80, 85, 120, 115])
        self.assertAlmostEqual(detections[0][1], .90, places=5)

        end_to_end = np.array([[[10, 20, 40, 50, .80, 0], [0, 0, 10, 10, .10, 0]]],
                              dtype=np.float32)
        detections = decode(end_to_end)
        self.assertEqual(len(detections), 1)
        np.testing.assert_allclose(detections[0][0], [10, 20, 40, 50])

    def test_tracker_holds_detection_then_expires(self):
        tracker = DroneTracker()
        frame = np.zeros((100, 120, 3), dtype=np.uint8)
        detection = Detection((10, 20, 30, 25), "DRONE", .87)
        visible = tracker.update(frame, [detection], 10.0)
        self.assertEqual(visible[0].box, (10, 20, 30, 25))
        self.assertEqual(visible[0].confidence, .87)
        self.assertEqual(tracker.state(10.4)["visible"], True)
        self.assertEqual(tracker.update(frame, [], 10.5)[0].label, "DRONE")
        self.assertEqual(tracker.update(frame, [], 10.81), [])
        self.assertFalse(tracker.state(10.81)["visible"])

    def test_tracker_follows_optical_flow_between_detections(self):
        tracker = DroneTracker()
        patch = np.random.default_rng(7).integers(0, 255, (70, 90, 3), dtype=np.uint8)
        x = y = 50
        visible = None
        for index in range(10):
            frame = np.zeros((200, 300, 3), dtype=np.uint8)
            frame[y:y+70, x:x+90] = patch
            detections = [Detection((x, y, 90, 70), "DRONE", .90)] if index == 0 else []
            visible = tracker.update(frame, detections, index*.04)
            x += 4
        self.assertEqual(visible[0].box, (86, 50, 90, 70))

    def test_tracker_rejects_box_already_outside_frame(self):
        tracker = DroneTracker()
        frame = np.zeros((100, 120, 3), dtype=np.uint8)
        outside = Detection((150, 20, 20, 20), "DRONE", .87)
        self.assertEqual(tracker.update(frame, [outside], 1.0), [])
        self.assertFalse(tracker.state(1.0)["visible"])


if __name__ == "__main__":
    unittest.main()
