"""Offline contract checks with a loopback MQTT 3.1.1 test peer."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import socketserver
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np
import paho.mqtt.client as mqtt

from dashboard import Bridge, handler_for
from skywatch_config import DEVICE_TOPIC, RELAY_COMMAND, RELAY_STATE, SENSOR_TOPIC
from vision import (Detection, DroneDetector, DroneSwarmTracker, DroneTracker, MotionDetector,
                    annotate, assess_threat, decode, estimate_camera_shift, fuse_boxes, grow_box,
                    model_input_size)

BOOT = "0123456789abcdef"
SENSOR = {"distance_cm": 42.5, "timestamp_ms": 1796100000000, "sensor_status": "ok"}
DEVICE = {"boot_id": BOOT, "connectivity_status": "online", "relay_ready": True}


class VisionObservabilityTests(unittest.TestCase):
    def test_transient_read_preserves_status_and_history_without_duplicate_events(self):
        bridge = Bridge()
        report = {
            "updated": 100.0,
            "status": "local recognition",
            "detection_history": [{"event": "lock", "at": "t", "id": i} for i in (1, 2)],
        }
        with patch("dashboard.time.time", return_value=100.0) as clock, \
                patch.object(Path, "read_text", side_effect=[
                    FileNotFoundError, PermissionError, json.dumps(report),
                    PermissionError, PermissionError, PermissionError,
                    "{", json.dumps({**report, "status": "stopped"}),
                ]) as read:
            self.assertEqual(bridge.snapshot()["vision"], report)
            self.assertEqual(read.call_count, 3)
            recovered = bridge.snapshot()
            self.assertEqual(recovered["vision"], report)
            self.assertEqual(sum(e["message"].startswith("Recognition event ")
                                 for e in recovered["events"]), 2)
            clock.return_value = 106.0
            self.assertEqual(bridge.snapshot()["vision"], {**report, "status": "stale"})
            self.assertEqual(bridge.snapshot()["vision"]["status"], "stopped")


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
                replay = "/media/ingenuity.mp4"
                with patch.object(Path, "read_bytes", return_value=b"0123456789"):
                    connection.request("GET", replay, headers={"Range": "bytes=2-4"})
                    response = connection.getresponse()
                    self.assertEqual(response.status, 206)
                    self.assertEqual(response.getheader("Content-Range"), "bytes 2-4/10")
                    self.assertEqual(response.read(), b"234")
                    self.assertEqual(request("GET", replay, headers={"Range": "bytes=-2"}), (206, b"89"))
                    self.assertEqual(request("GET", replay, headers={"Range": "bytes=10-"}), (416, b""))
                with patch.object(Path, "read_bytes", side_effect=FileNotFoundError):
                    self.assertEqual(request("GET", replay)[0], 404)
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
        tracker = DroneTracker(confirm_hits=1, max_age=.8, lock_max_age=.8, coast_frames=0)
        frame = np.zeros((100, 120, 3), dtype=np.uint8)
        detection = Detection((10, 20, 30, 25), "DRONE", .87)
        visible = tracker.update(frame, [detection], 10.0)
        self.assertEqual(visible[0].box, (10, 20, 30, 25))
        self.assertEqual(visible[0].confidence, .87)
        self.assertEqual(tracker.state(10.4)["visible"], True)
        # With coast_frames=0, a missed frame after lock can coast at most 0 -> drop.
        tracker.update(frame, [], 10.5)
        self.assertEqual(tracker.update(frame, [], 10.81), [])
        self.assertFalse(tracker.state(10.81)["visible"])

    def test_tracker_follows_optical_flow_between_detections(self):
        tracker = DroneTracker(confirm_hits=1)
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
        tracker = DroneTracker(confirm_hits=1)
        frame = np.zeros((100, 120, 3), dtype=np.uint8)
        outside = Detection((150, 20, 20, 20), "DRONE", .87)
        self.assertEqual(tracker.update(frame, [outside], 1.0), [])
        self.assertFalse(tracker.state(1.0)["visible"])
        sliver = Detection((117, 20, 20, 20), "DRONE", .80)
        self.assertEqual(tracker.update(frame, [sliver], 1.1), [])
        self.assertFalse(tracker.state(1.1)["visible"])

    def test_tracker_requires_repeated_detection(self):
        tracker = DroneTracker(confirm_hits=3, start_confidence=.40, motion_min=0,
                               warmup_frames=0)
        frame = np.zeros((200, 300, 3), dtype=np.uint8)
        detection = Detection((80, 80, 40, 40), "DRONE", .45)
        self.assertEqual(tracker.update(frame, [detection], 0.0), [])
        self.assertEqual(tracker.update(frame, [detection], 0.15), [])
        self.assertFalse(tracker.state(0.20)["visible"])
        self.assertEqual(tracker.update(frame, [], 0.25), [])
        visible = tracker.update(frame, [detection], 0.30)
        self.assertEqual(visible[0].label, "DRONE")

        weak = DroneTracker(confirm_hits=3, start_confidence=.40, motion_min=0,
                            warmup_frames=0)
        low = Detection((80, 80, 40, 40), "DRONE", .30)
        for moment in (0.0, 0.15, 0.30, 0.45):
            self.assertEqual(weak.update(frame, [low], moment), [])
        self.assertFalse(weak.state(0.45)["visible"])

    def test_tracker_rejects_static_candidate(self):
        tracker = DroneTracker(confirm_hits=3, start_confidence=.40)
        frame = np.zeros((200, 300, 3), dtype=np.uint8)
        detection = Detection((80, 80, 40, 40), "DRONE", .55)
        for index in range(6):
            self.assertEqual(tracker.update(frame, [detection], index*.15), [])
        self.assertFalse(tracker.state(1.0)["visible"])

    def test_tracker_confirms_moving_candidate(self):
        tracker = DroneTracker(confirm_hits=3, start_confidence=.40)
        generator = np.random.default_rng(11)
        visible = []
        for index in range(3):
            frame = np.zeros((200, 300, 3), dtype=np.uint8)
            frame[80:120, 80:120] = generator.integers(0, 255, (40, 40, 3), dtype=np.uint8)
            detection = Detection((80, 80, 40, 40), "DRONE", .60)
            visible = tracker.update(frame, [detection], index*.15)
        self.assertEqual(visible[0].label, "DRONE")

    def test_tracker_confirms_high_confidence_static_drone(self):
        tracker = DroneTracker(confirm_hits=3, start_confidence=.30, static_confidence=.65)
        frame = np.zeros((200, 300, 3), dtype=np.uint8)
        detection = Detection((80, 80, 40, 40), "DRONE", .70)
        visible = []
        for index in range(3):
            visible = tracker.update(frame, [detection], index*.15)
        self.assertEqual(visible[0].label, "DRONE")

    def test_partial_boxes_fuse_to_full_extent(self):
        fused = fuse_boxes([((10, 10, 20, 20), .50), ((20, 15, 60, 50), .40),
                            ((200, 200, 10, 10), .20)])
        self.assertEqual(len(fused), 2)
        full_box = max(fused, key=lambda item: item[1])
        self.assertEqual(full_box, ((10, 10, 70, 55), .50))
        self.assertEqual(grow_box((50, 50, 20, 20), 1.5), (45.0, 45.0, 30.0, 30.0))

    def test_tracker_locks_and_keeps_optical_flow_track(self):
        tracker = DroneTracker(confirm_hits=1, max_age=.5, lock_max_age=10, lock_flow_max_age=10)
        patch = np.random.default_rng(21).integers(0, 255, (70, 90, 3), dtype=np.uint8)
        x, y = 50, 50
        frame = np.zeros((200, 300, 3), dtype=np.uint8)
        frame[y:y+70, x:x+90] = patch
        visible = tracker.update(frame, [Detection((x, y, 90, 70), "DRONE", .90)], 0.0)
        self.assertTrue(visible)
        self.assertTrue(tracker.state(0.0)["locked"])
        for index in range(1, 40):
            x += 2
            frame = np.zeros((200, 300, 3), dtype=np.uint8)
            frame[y:y+70, x:x+90] = patch
            visible = tracker.update(frame, [], index*.1)
        state = tracker.state(3.9)
        self.assertTrue(visible)
        self.assertTrue(state["locked"])
        self.assertTrue(state["visible"])
        self.assertGreater(state["confidence"], 0.0)

    def test_lock_expires_shortly_after_last_detection(self):
        tracker = DroneTracker(confirm_hits=1, max_age=.5, lock_max_age=10, lock_flow_max_age=2.5)
        patch = np.random.default_rng(31).integers(0, 255, (70, 90, 3), dtype=np.uint8)
        x, y = 50, 50
        frame = np.zeros((200, 300, 3), dtype=np.uint8)
        frame[y:y+70, x:x+90] = patch
        tracker.update(frame, [Detection((x, y, 90, 70), "DRONE", .90)], 0.0)
        visible = []
        for index in range(1, 16):
            x += 2
            frame = np.zeros((200, 300, 3), dtype=np.uint8)
            frame[y:y+70, x:x+90] = patch
            visible = tracker.update(frame, [], index*.1)
        self.assertTrue(visible)
        self.assertTrue(tracker.state(1.5)["locked"])
        for index in range(16, 31):
            x += 2
            frame = np.zeros((200, 300, 3), dtype=np.uint8)
            frame[y:y+70, x:x+90] = patch
            visible = tracker.update(frame, [], index*.1)
        self.assertEqual(visible, [])
        self.assertFalse(tracker.state(3.0)["visible"])

    def test_locked_track_does_not_collapse_below_size_floor(self):
        tracker = DroneTracker(confirm_hits=1, max_age=.5, lock_max_age=10)
        frame = np.zeros((300, 400, 3), dtype=np.uint8)
        visible = tracker.update(frame, [Detection((100, 100, 100, 80), "DRONE", .80)], 0.0)
        self.assertEqual(visible[0].box, (100, 100, 100, 80))
        for index in range(1, 12):
            tiny = Detection((145, 135, 12, 12), "DRONE", .80)
            visible = tracker.update(frame, [tiny], index*.1)
        self.assertTrue(visible)
        self.assertGreaterEqual(visible[0].box[2], 30)
        self.assertGreaterEqual(visible[0].box[3], 24)

    def test_locked_track_ignores_far_reacquire(self):
        tracker = DroneTracker(confirm_hits=1, max_age=.5, lock_max_age=10,
                               lock_reacquire_reach=3.0)
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        visible = tracker.update(frame, [Detection((100, 100, 100, 80), "DRONE", .80)], 0.0)
        self.assertEqual(visible[0].box[0], 100)
        far = Detection((1000, 550, 100, 80), "DRONE", .95)
        visible = tracker.update(frame, [far], 0.8)
        self.assertTrue(visible)
        self.assertLess(visible[0].box[0], 300)
        self.assertLess(visible[0].box[1], 300)

    def test_motion_candidate_needs_extra_hits(self):
        tracker = DroneTracker(confirm_hits=2, motion_confirm_hits=3,
                               start_confidence=.20, motion_min=0)
        generator = np.random.default_rng(3)
        for index in range(2):
            frame = np.zeros((200, 300, 3), dtype=np.uint8)
            frame[80:120, 80:120] = generator.integers(0, 255, (40, 40, 3), dtype=np.uint8)
            detection = Detection((80, 80, 40, 40), "DRONE", .34, "motion")
            self.assertEqual(tracker.update(frame, [detection], index*.1), [])
            self.assertIsNone(tracker.state(index*.1)["source"])
        frame = np.zeros((200, 300, 3), dtype=np.uint8)
        frame[80:120, 80:120] = generator.integers(0, 255, (40, 40, 3), dtype=np.uint8)
        detection = Detection((80, 80, 40, 40), "DRONE", .34, "motion")
        # The third hit starts an internal motion track, but motion is never drawn.
        self.assertEqual(tracker.update(frame, [detection], .2), [])
        state = tracker.state(.2)
        self.assertEqual(state["source"], "motion")
        self.assertFalse(state["visible"])
        self.assertFalse(state["locked"])

    def test_motion_only_track_is_not_shown(self):
        tracker = DroneTracker(confirm_hits=1, motion_confirm_hits=2,
                               start_confidence=.20, motion_min=0)
        generator = np.random.default_rng(7)
        visible = []
        for index in range(2):
            frame = np.zeros((200, 300, 3), dtype=np.uint8)
            frame[80:120, 80:120] = generator.integers(0, 255, (40, 40, 3), dtype=np.uint8)
            detection = Detection((80, 80, 40, 40), "MOTION", .34, "motion")
            visible = tracker.update(frame, [detection], index*.1)
        self.assertEqual(visible, [])
        state = tracker.state(.2)
        self.assertFalse(state["visible"])
        self.assertFalse(state["locked"])
        self.assertEqual(state["source"], "motion")

    def test_motion_track_locks_when_model_confirms(self):
        tracker = DroneTracker(confirm_hits=1, motion_confirm_hits=2,
                               start_confidence=.20, lock_confidence=.20, motion_min=0)
        generator = np.random.default_rng(8)
        frame = np.zeros((200, 300, 3), dtype=np.uint8)
        frame[80:120, 80:120] = generator.integers(0, 255, (40, 40, 3), dtype=np.uint8)
        tracker.update(frame, [Detection((80, 80, 40, 40), "MOTION", .34, "motion")], 0.0)
        visible = tracker.update(frame, [Detection((80, 80, 40, 40), "MOTION", .34, "motion")], 0.1)
        self.assertEqual(visible, [])
        self.assertFalse(tracker.state(.1)["locked"])
        visible = tracker.update(frame, [Detection((80, 80, 40, 40), "DRONE", .55)], 0.2)
        self.assertEqual(visible[0].label, "DRONE")
        state = tracker.state(.2)
        self.assertTrue(state["locked"])
        self.assertEqual(state["source"], "model")

    def test_single_motion_tick_does_not_start_low_confidence_model(self):
        tracker = DroneTracker(confirm_hits=2, start_confidence=.20,
                               static_confidence=.60, motion_min=.0015, warmup_frames=0)
        detection = Detection((100, 80, 60, 50), "DRONE", .45)
        tracker.update(np.zeros((240, 360, 3), dtype=np.uint8), [], 0.0)
        moving = np.zeros((240, 360, 3), dtype=np.uint8)
        moving[80:130, 100:160] = 255
        self.assertEqual(tracker.update(moving, [detection], .1), [])
        self.assertEqual(tracker.update(moving, [detection], .2), [])
        self.assertFalse(tracker.state(.2)["visible"])

    def test_startup_exposure_shift_does_not_start_static_model_track(self):
        tracker = DroneTracker(confirm_hits=2, start_confidence=.20,
                               static_confidence=.60, motion_min=.0015, warmup_frames=5)
        detection = Detection((100, 80, 60, 50), "DRONE", .50)
        tracker.update(np.zeros((240, 360, 3), dtype=np.uint8), [], 0.0)
        visible = []
        for index in range(1, 9):
            frame = np.full((240, 360, 3), 60 if index > 1 else 0, dtype=np.uint8)
            visible = tracker.update(frame, [detection], index*.1)
        self.assertEqual(visible, [])
        self.assertFalse(tracker.state(.9)["visible"])

    def test_low_confidence_model_starts_after_warmup_with_motion(self):
        tracker = DroneTracker(confirm_hits=2, start_confidence=.20,
                               static_confidence=.60, motion_min=.0015, warmup_frames=2)
        for index in range(3):
            tracker.update(np.zeros((200, 300, 3), dtype=np.uint8), [], index*.1)
        visible = []
        for index in range(2):
            x = 80+index*12
            frame = np.zeros((200, 300, 3), dtype=np.uint8)
            frame[80:120, x:x+40] = 255
            detection = Detection((x, 80, 40, 40), "DRONE", .45)
            visible = tracker.update(frame, [detection], .3+index*.1)
        self.assertTrue(visible)
        self.assertTrue(tracker.state(.5)["locked"])

    def test_model_input_size_follows_filename(self):
        self.assertEqual(model_input_size("models/drone-yolo11n-480.onnx"), 480)
        self.assertEqual(model_input_size("models/drone-yolo11n-finetuned-640.onnx"), 640)
        self.assertEqual(model_input_size("models/yolo11n-drone.onnx"), 480)

    def test_motion_zoom_crops_expand_and_dedupe(self):
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        motion = [Detection((600, 300, 80, 60), "MOTION", .34, "motion")]
        crops = DroneDetector._crops(frame, motion)
        self.assertEqual(len(crops), 1)
        x0, y0, x1, y1 = crops[0]
        self.assertLess(x0, 600)
        self.assertGreater(x1, 680)
        self.assertLess(y0, 300)
        self.assertGreater(y1, 360)
        self.assertGreater((x1-x0)*(y1-y0), 80*60*4)
        self.assertEqual(len(DroneDetector._crops(frame, motion*2)), 1)
        edge = DroneDetector._crops(frame, [Detection((0, 0, 60, 60), "MOTION", .34)])[0]
        self.assertEqual((edge[0], edge[1]), (0, 0))

    def test_camera_shift_estimation(self):
        generator = np.random.default_rng(41)
        canvas = generator.integers(0, 255, (240, 320), dtype=np.uint8)
        shifted = cv2.warpAffine(canvas, np.float32([[1, 0, 11], [0, 1, 6]]), (320, 240),
                                 flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        dx, dy = estimate_camera_shift(canvas, shifted)
        self.assertAlmostEqual(dx, 11, delta=1.5)
        self.assertAlmostEqual(dy, 6, delta=1.5)
        still_x, still_y = estimate_camera_shift(canvas, canvas.copy())
        self.assertLess(abs(still_x), .5)
        self.assertLess(abs(still_y), .5)

    def test_roi_closeup_drone_allowed_only_with_confidence(self):
        import vision

        class FakeDetector(vision.DroneDetector):
            def __init__(self, fraction, score):
                self.size, self.tiles = 640, 0
                self.fraction, self.score = fraction, score

            def _infer(self, frame):
                height, width = frame.shape[:2]
                if (width, height) == (400, 300):
                    return []
                return [([0, 0, round(width*self.fraction), height], self.score)]

        frame = np.zeros((300, 400, 3), dtype=np.uint8)
        roi = [(100, 80, 80, 60)]
        saved = (vision.ROI_MAX_AREA_FRAC, vision.ROI_CLOSEUP_AREA_FRAC,
                 vision.ROI_CLOSEUP_CONFIDENCE)
        try:
            vision.ROI_MAX_AREA_FRAC = .20
            vision.ROI_CLOSEUP_AREA_FRAC = .85
            vision.ROI_CLOSEUP_CONFIDENCE = .45
            accepted = FakeDetector(.60, .60).detect(frame, roi)
            self.assertTrue(accepted)
            self.assertFalse(FakeDetector(.60, .30).detect(frame, roi))
            self.assertFalse(FakeDetector(.95, .90).detect(frame, roi))
        finally:
            (vision.ROI_MAX_AREA_FRAC, vision.ROI_CLOSEUP_AREA_FRAC,
             vision.ROI_CLOSEUP_CONFIDENCE) = saved

    def test_range_estimate_scales_with_box_width(self):
        from vision import estimated_range_m

        near = estimated_range_m((0, 0, 200, 100), 1280)
        far = estimated_range_m((0, 0, 50, 25), 1280)
        self.assertGreater(near, 0)
        self.assertAlmostEqual(far/near, 4, delta=.05)
        self.assertEqual(estimated_range_m((0, 0, 0, 0), 1280),
                         estimated_range_m((0, 0, 1, 1), 1280))

    def test_motion_detector_rejects_global_camera_pan(self):
        generator = np.random.default_rng(77)
        canvas = np.full((480, 800, 3), 20, dtype=np.uint8)
        for row in range(3):
            for column in range(4):
                patch = generator.integers(40, 255, (60, 60, 3), dtype=np.uint8)
                top, left = 60+row*120, 60+column*180
                canvas[top:top+60, left:left+60] = patch
        detector = MotionDetector()
        found = []
        for index in range(16):
            found = detector.update(canvas[:, 4*index:4*index+640])
        self.assertEqual(found, [])

    def test_temporal_verification_requires_time_span(self):
        tracker = DroneTracker(confirm_hits=2, start_confidence=.20,
                               static_confidence=.60, motion_min=0, warmup_frames=0)
        frame = np.zeros((200, 300, 3), dtype=np.uint8)
        detection = Detection((80, 80, 40, 40), "DRONE", .70)
        self.assertEqual(tracker.update(frame, [detection], 0.0), [])
        self.assertEqual(tracker.update(frame, [detection], 0.01), [])
        self.assertFalse(tracker.state(0.01)["visible"])
        visible = tracker.update(frame, [detection], 0.12)
        self.assertTrue(visible)
        self.assertTrue(tracker.state(0.12)["locked"])

    def test_swarm_tracks_two_drones_with_separate_locks(self):
        swarm = DroneSwarmTracker(confirm_hits=1, motion_min=0, warmup_frames=0)
        frame = np.zeros((300, 400, 3), dtype=np.uint8)
        visible = swarm.update(frame, [Detection((40, 40, 40, 40), "DRONE", .90),
                                       Detection((260, 190, 50, 40), "DRONE", .85)], 0.0)
        self.assertEqual(len(visible), 2)
        identifiers = {item.track for item in visible}
        self.assertEqual(len(identifiers), 2)
        self.assertTrue(all(item.locked for item in visible))
        state = swarm.state(0.0)
        self.assertEqual(len(state["drones"]), 2)
        self.assertTrue(state["locked"])
        for report in state["drones"]:
            self.assertIn("bearing_deg", report)
            self.assertIn("size_frac", report)
            self.assertGreater(report["range_m"], 0)
        visible = swarm.update(frame, [Detection((46, 42, 40, 40), "DRONE", .88),
                                       Detection((266, 192, 50, 40), "DRONE", .84)], 0.1)
        self.assertEqual(len(visible), 2)
        self.assertEqual({item.track for item in visible}, identifiers)

    def test_swarm_keeps_motion_internal_until_model_confirms(self):
        swarm = DroneSwarmTracker(confirm_hits=2, motion_confirm_hits=2,
                                  start_confidence=.20, lock_confidence=.20,
                                  motion_min=0, warmup_frames=0)
        frame = np.zeros((200, 300, 3), dtype=np.uint8)
        motion = Detection((80, 80, 40, 40), "MOTION", .34, "motion")
        self.assertEqual(swarm.update(frame, [motion], 0.0), [])
        self.assertEqual(swarm.update(frame, [motion], 0.1), [])
        self.assertFalse(swarm.state(0.1)["visible"])
        visible = swarm.update(frame, [Detection((80, 80, 40, 40), "DRONE", .55)], 0.2)
        self.assertEqual(visible[0].label, "DRONE")
        self.assertTrue(swarm.state(0.2)["locked"])

    def test_detection_recorder_saves_snapshot_and_history(self):
        from recognize import DetectionRecorder

        with tempfile.TemporaryDirectory() as folder:
            recorder = DetectionRecorder(Path(folder))
            frame = np.zeros((180, 320, 3), dtype=np.uint8)
            for index in range(6):
                recorder.add(frame, index*.1)
            recorder.observe(frame, .6, [{"id": 1, "locked": True, "confidence": .82,
                                          "box": [10, 10, 40, 40], "bearing_deg": 3.2,
                                          "size_frac": .02}])
            self.assertTrue(list(Path(folder).glob("lock-*.jpg")))
            history = [json.loads(line) for line in
                       (Path(folder) / "history.jsonl").read_text().splitlines()]
            self.assertEqual(history[0]["event"], "lock")
            self.assertEqual(history[0]["id"], 1)
            recorder.observe(frame, .7, [])
            history = [json.loads(line) for line in
                       (Path(folder) / "history.jsonl").read_text().splitlines()]
            self.assertEqual(history[-1]["event"], "unlock")
            for clip in recorder.clips:
                clip.join(2)

    def test_assess_threat_levels_and_approaching(self):
        low = assess_threat({"confidence": .3, "size_frac": .001, "range_m": 60,
                             "closing_rate": 0.0, "locked": False})
        self.assertEqual(low["threat_level"], "LOW")
        self.assertFalse(low["approaching"])
        medium = assess_threat({"confidence": .75, "size_frac": .01, "range_m": 15,
                                "closing_rate": 0.0, "locked": True})
        self.assertIn(medium["threat_level"], {"MEDIUM", "HIGH", "CRITICAL"})
        critical = assess_threat({"confidence": .95, "size_frac": .05, "range_m": 3,
                                  "closing_rate": .02, "locked": True})
        self.assertEqual(critical["threat_level"], "CRITICAL")
        self.assertTrue(critical["approaching"])
        self.assertGreater(critical["threat_score"], medium["threat_score"])

    def test_tracker_predicted_box_and_motion_state(self):
        tracker = DroneTracker(confirm_hits=1, motion_min=0, warmup_frames=0)
        patch = np.random.default_rng(5).integers(0, 255, (40, 40, 3), dtype=np.uint8)
        x, y = 40, 50
        frame = np.zeros((200, 300, 3), dtype=np.uint8)
        frame[y:y+40, x:x+40] = patch
        tracker.update(frame, [Detection((x, y, 40, 40), "DRONE", .9)], 0.0)
        for index in range(1, 5):
            x += 6
            frame = np.zeros((200, 300, 3), dtype=np.uint8)
            frame[y:y+40, x:x+40] = patch
            tracker.update(frame, [], index*.1)
        predicted = tracker.predicted_box(.5)
        self.assertIsNotNone(predicted)
        self.assertGreater(predicted[0], 50)
        state = tracker.state(.5)
        self.assertTrue(state["visible"])
        self.assertIn("predicted_box", state)
        self.assertIn("closing_rate", state)
        self.assertIn("last_seen_age_s", state)
        self.assertIn("coasting", state)

    def test_swarm_prioritizes_higher_threat_track(self):
        swarm = DroneSwarmTracker(confirm_hits=1, motion_min=0, warmup_frames=0)
        frame = np.zeros((300, 500, 3), dtype=np.uint8)
        far = Detection((20, 120, 30, 20), "DRONE", .70)
        near = Detection((300, 90, 120, 90), "DRONE", .90)
        swarm.update(frame, [far, near], 0.0)
        state = swarm.state(0.0)
        self.assertTrue(state["visible"])
        self.assertEqual(len(state["drones"]), 2)
        self.assertEqual(state["drones"][0]["id"], state["id"])
        self.assertGreaterEqual(state["drones"][0]["threat_score"], state["drones"][1]["threat_score"])
        self.assertIn(state["threat_level"], {"LOW", "MEDIUM", "HIGH", "CRITICAL"})

    def test_swarm_does_not_spawn_duplicate_for_same_target(self):
        swarm = DroneSwarmTracker(confirm_hits=1, motion_min=0, warmup_frames=0)
        frame = np.zeros((240, 360, 3), dtype=np.uint8)
        det = Detection((100, 90, 60, 50), "DRONE", .90)
        swarm.update(frame, [det], 0.0)
        swarm.update(frame, [Detection((104, 92, 60, 50), "DRONE", .88),
                             Detection((106, 94, 60, 50), "DRONE", .87)], 0.1)
        state = swarm.state(0.1)
        self.assertEqual(len(state["drones"]), 1)

    def test_track_roi_crops_are_prioritized(self):
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        motion = Detection((600, 300, 80, 60), "MOTION", .34, "motion")
        track = Detection((100, 100, 60, 50), "DRONE", .80, "track")
        crops = DroneDetector._crops(frame, [motion, track])
        self.assertGreaterEqual(len(crops), 2)
        x0, y0, _, _ = crops[0]
        self.assertLess(x0, 300)
        self.assertLess(y0, 300)

    def test_motion_detector_finds_moving_blob(self):
        detector = MotionDetector()
        blank = np.zeros((180, 320, 3), dtype=np.uint8)
        for _ in range(10):
            detector.update(blank)
        found = []
        for index in range(4):
            frame = blank.copy()
            x = 40+index*20
            frame[80:112, x:x+32] = 255
            found = detector.update(frame)
        self.assertTrue(found)
        self.assertEqual(found[0].label, "MOTION")
        self.assertGreater(found[0].box[2], 20)

    def test_tracker_smooths_jitter_and_coasts(self):
        frame = np.zeros((300, 400, 3), dtype=np.uint8)
        tracker = DroneTracker(confirm_hits=1, max_age=.8)
        tracker.update(frame, [Detection((150, 100, 40, 40), "DRONE", .60)], 0.0)
        positions = []
        for index in range(1, 9):
            offset = 8 if index % 2 else -8
            noisy = Detection((150+offset, 100, 40, 40), "DRONE", .60)
            visible = tracker.update(frame, [noisy], index*.1)
            positions.append(visible[0].box[0])
        self.assertLess(max(positions)-min(positions), 16)

        tracker = DroneTracker(confirm_hits=1, max_age=.8, lock_max_age=.8)
        x = 100
        for index in range(8):
            tracker.update(frame, [Detection((x, 100, 40, 40), "DRONE", .60)], index*.1)
            x += 5
        first = tracker.update(frame, [], .8)[0].box[0]
        second = tracker.update(frame, [], .9)[0].box[0]
        self.assertGreater(second, first)
        self.assertEqual(tracker.update(frame, [], 1.55), [])


class MaintenanceContractTests(unittest.TestCase):
    def test_latest_writer_keeps_newest_frame_and_counts_drops(self):
        from recognize import LatestWriter

        entered, release = threading.Event(), threading.Event()
        seen = []

        def write(frame):
            seen.append(bytes(frame))
            entered.set()
            release.wait(2)

        writer = LatestWriter(write)
        try:
            writer.submit(b"first")
            self.assertTrue(entered.wait(2))
            writer.submit(b"second")
            writer.submit(b"third")
            release.set()
            deadline = time.monotonic() + 2
            while b"third" not in seen and time.monotonic() < deadline:
                time.sleep(.01)
        finally:
            release.set()
            writer.stopped.set()
            writer.thread.join(2)
        self.assertEqual(seen[-1], b"third")
        self.assertEqual(writer.dropped, 1)

    def test_radar_path_is_separate_and_exactly_validated(self):
        from radar_stream import validate_path

        path = "factory.io/Kaine/skywatch_simulated_radar"
        self.assertEqual(validate_path(path), path)
        for rejected in ("factory.io/Kaine/esp32_object_detechtion",
                         "factory.io/Kaine/ESP32_OBJECT_DETECHTION",
                         "factory.io/Other/esp32_ultrasonic",
                         "factory.io/Kaine/radar with spaces"):
            with self.subTest(rejected=rejected), self.assertRaises(ValueError):
                validate_path(rejected)

    def test_exclusive_lock_releases_after_exception(self):
        from process_guard import exclusive_file

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "owner.lock"
            with self.assertRaises(RuntimeError):
                with exclusive_file(path, "test owner"):
                    with exclusive_file(path, "test owner"):
                        self.fail("a second lock must fail")
            with exclusive_file(path, "test owner"):
                pass


if __name__ == "__main__":
    unittest.main()
