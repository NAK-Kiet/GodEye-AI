"""FFmpeg progress parsing and the unmodified camera service soak test."""
import argparse
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
import threading
import time

import psutil

import camera
from skywatch_config import RUNTIME


def write_bytes(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.with_suffix(".tmp").write_bytes(value)
    for _ in range(3):
        try:
            os.replace(path.with_suffix(".tmp"), path)
            return
        except PermissionError:
            time.sleep(0.02)
    raise OSError(f"Unable to replace telemetry file {path.name}")


def write_json(path, value):
    write_bytes(path, json.dumps(value, allow_nan=False).encode())


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Progress:
    def __init__(self):
        self.last_frame_at = time.monotonic()
        self.first_frame_at = None
        self.unauthorized = False
        self.last_error = None
        self.fields = {}

    def consume(self, process):
        block = {}
        with process.stdout as output:
            for line in output:
                if isinstance(line, bytes):
                    line = line.decode(errors="replace")
                key, separator, value = line.strip().partition("=")
                if key in {"frame", "fps", "speed", "drop_frames", "dup_frames", "out_time_us"}:
                    block[key] = value.strip()
                elif key == "progress" and separator:
                    if int(block.get("frame", 0)) > int(self.fields.get("frame", 0)):
                        self.last_frame_at = time.monotonic()
                        if self.first_frame_at is None:
                            self.first_frame_at = self.last_frame_at
                            camera.log("VIDEO", "FFmpeg reported its first published frame")
                    self.fields = block
                    block = {}
                elif line.strip():
                    if re.search(r"\b401\b.*Unauthorized", line, re.IGNORECASE):
                        self.unauthorized = True
                    safe = re.sub(r"(?i)rtsp://\S+", "[RTSP URL]", line.strip())
                    if re.search(r"error|failed|broken pipe|timed out|reset by peer", safe, re.IGNORECASE):
                        if self.last_error is None or "broken pipe" in safe.lower():
                            self.last_error = safe
                        camera.log("FFMPEG", safe)


def cpu_times(process):
    try:
        times = process.cpu_times()
        return times.user + times.system
    except psutil.Error:
        return None


def soak(seconds, report):
    if not os.environ.get("SKYWATCH_RTSP_PASSWORD"):
        raise SystemExit("Set SKYWATCH_RTSP_PASSWORD for the live soak test.")
    from _thread import interrupt_main

    publishers, tunnels, events = [], [], []
    original_publisher, original_tunnel, original_log = camera.Publisher, camera.start_tunnel, camera.log
    stop = threading.Event()
    result = {"passed": False, "samples": [], "events": events}

    class ObservedPublisher(original_publisher):
        def __init__(self, *args):
            self.progress = Progress()
            super().__init__(*args)
            publishers.append(self)

        def read_progress(self):
            self.progress.consume(self.process)

        @property
        def last_frame_at(self):
            return self.progress.last_frame_at

        @last_frame_at.setter
        def last_frame_at(self, value):
            self.progress.last_frame_at = value

    def tunnel(*args):
        process = original_tunnel(*args)
        tunnels.append(process)
        return process

    def log(level, message):
        if level in {"WARNING", "TUNNEL", "VIDEO"}:
            events.append({"timestamp": utc_now(), "level": level, "message": message})
        original_log(level, message)

    def sample():
        started = time.monotonic()
        previous_cpu = {}
        previous_at = started
        try:
            while not stop.wait(2):
                now = time.monotonic()
                if publishers and tunnels:
                    publisher = publishers[-1]
                    proxy = tunnels[-1]
                    progress = publisher.progress
                    if publisher.process.poll() is None and proxy.poll() is None:
                        values = {}
                        cpu = {}
                        workers = (("ffmpeg", publisher.process.pid), ("cloudflared", proxy.pid),
                                   ("python", os.getpid()))
                        for name, pid in workers:
                            try:
                                value = cpu_times(psutil.Process(pid))
                            except psutil.Error:
                                continue
                            if value is not None:
                                values[pid] = value
                                if pid in previous_cpu:
                                    cpu[name] = round(100*(value-previous_cpu[pid])/(now-previous_at), 2)
                        previous_cpu, previous_at = values, now
                        if progress.first_frame_at is not None:
                            continuous = progress.last_frame_at - progress.first_frame_at
                            point = {"timestamp": utc_now(), "continuous_seconds": round(continuous, 3),
                                     "publisher_pid": publisher.process.pid, "tunnel_pid": proxy.pid,
                                     "one_core_cpu_percent": cpu, **progress.fields}
                            result["samples"].append(point)
                            if continuous >= seconds:
                                result["passed"] = True
                                return
                if now-started > seconds+120:
                    return
        finally:
            if not stop.is_set():
                interrupt_main()

    camera.Publisher, camera.start_tunnel, camera.log = ObservedPublisher, tunnel, log
    observer = threading.Thread(target=sample, daemon=True)
    observer.start()
    try:
        camera.main()
    finally:
        stop.set()
        observer.join(3)
        camera.Publisher, camera.start_tunnel, camera.log = original_publisher, original_tunnel, original_log
        children = tunnels + [publisher.process for publisher in publishers]
        result["clean_shutdown"] = all(child.poll() is not None for child in children) and not camera.port_is_open()
        result["publisher_launches"] = len(publishers)
        result["tunnel_launches"] = len(tunnels)
        write_json(report, result)
    print(f"Live soak passed={result['passed']} clean_shutdown={result['clean_shutdown']}")
    return 0 if result["passed"] and result["clean_shutdown"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--report", type=Path, default=RUNTIME / "rtsp-soak.json")
    args = parser.parse_args()
    if args.seconds <= 0:
        parser.error("--seconds must be positive")
    raise SystemExit(soak(args.seconds, args.report))
