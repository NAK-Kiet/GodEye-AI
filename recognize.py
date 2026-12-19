"""Run the webcam recognition demo, a recorded benchmark, or annotated RTSP."""
import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
from queue import Empty, Full, Queue
import shutil
import statistics
import subprocess
import threading
import time
from urllib.parse import quote

import cv2
import numpy as np
import psutil

import camera
from skywatch_config import ROOT, RUNTIME
from stream_tools import Progress, write_bytes, write_json
from vision import Detection, DroneDetector, DroneSwarmTracker, DroneTracker, MotionDetector, LABEL, annotate
from guidance_output import GuidanceOutput

WIDTH, HEIGHT = map(int, camera.VIDEO_SIZE.split("x"))
TELEMETRY = RUNTIME / "vision.json"
PREVIEW = RUNTIME / "preview.jpg"
WORKSHOP_FPS = 24
STARTUP_ATTEMPTS = 3
CAMERA_FILTER = "eq=gamma=1.10"
DETECTION_INTERVAL = max(.04, float(os.environ.get("SKYWATCH_DETECTION_INTERVAL", ".08")))
DETECT_STRIDE = max(1, int(os.environ.get("SKYWATCH_DETECT_STRIDE", "1")))
DIAGNOSTICS = RUNTIME / "diag"
DIAGNOSTIC_FRAMES = 60
DIAGNOSTIC_INTERVAL = .5
DIAGNOSTIC_DETECTIONS = 40
DETECTIONS = RUNTIME / "detections"
CLIP_FPS = max(2, int(os.environ.get("SKYWATCH_CLIP_FPS", "12")))
CLIP_SECONDS = max(1, int(os.environ.get("SKYWATCH_CLIP_SECONDS", "3")))
CLIP_LIMIT = max(4, int(os.environ.get("SKYWATCH_CLIP_LIMIT", "120")))


class DetectionRecorder:
    """Keep a short rolling video buffer and save a snapshot + clip on every fresh lock.

    A lock is an event worth reviewing, so each one writes an annotated JPEG, a three-second
    MP4 ending at the lock, and a JSON line in ``runtime/detections/history.jsonl``. Bounded
    history keeps the folder from growing without limit.
    """

    def __init__(self, directory=DETECTIONS, alert_cooldown=2.0):
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.buffer = deque(maxlen=CLIP_FPS*CLIP_SECONDS)
        self.last_add = 0.0
        self.locked = set()
        self.alerted_at = {}
        self.alert_cooldown = max(0.0, float(alert_cooldown))
        self.recent = deque(maxlen=8)
        self.last_prune = 0.0
        self.clips = []
        self._io = ThreadPoolExecutor(max_workers=1, thread_name_prefix="detection-io")

    def add(self, frame, now):
        if now-self.last_add < 1/CLIP_FPS:
            return
        self.last_add = now
        height, width = frame.shape[:2]
        scale = min(1.0, 640/max(width, 1))
        self.buffer.append(cv2.resize(frame, (max(2, round(width*scale)),
                                              max(2, round(height*scale))),
                                      interpolation=cv2.INTER_AREA))

    def _write_clip(self, frames, path):
        height, width = frames[0].shape[:2]
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"),
                                 CLIP_FPS, (width, height))
        if not writer.isOpened():
            return
        for image in frames:
            writer.write(image)
        writer.release()

    def _history(self, record):
        path = self.directory / "history.jsonl"
        try:
            if path.exists() and path.stat().st_size > 2_000_000:
                path.replace(self.directory / "history.1.jsonl")
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record)+"\n")
        except OSError:
            return
        self.recent.append(record)

    def _prune(self, now):
        if now-self.last_prune < 30:
            return
        self.last_prune = now
        files = sorted(path for path in self.directory.glob("lock-*") if path.is_file())
        for old in files[:-CLIP_LIMIT]:
            old.unlink(missing_ok=True)

    def _save_snapshot(self, frame, path):
        try:
            cv2.imwrite(str(path), frame)
        except cv2.error:
            pass

    def observe(self, frame, now, drones):
        active = {drone["id"] for drone in drones if drone.get("locked")}
        saved = False
        for drone in drones:
            if not drone.get("locked") or drone["id"] in self.locked:
                continue
            identifier = drone["id"]
            self.locked.add(identifier)
            stamp = datetime.now(timezone.utc)
            stem = f"lock-{stamp.strftime('%Y%m%dT%H%M%S')}-{identifier}"
            record = {"at": stamp.isoformat(timespec="seconds"), "event": "lock",
                      "id": identifier, "confidence": drone.get("confidence"),
                      "box": drone.get("box"), "bearing_deg": drone.get("bearing_deg"),
                      "size_frac": drone.get("size_frac"), "range_m": drone.get("range_m"),
                      "threat_level": drone.get("threat_level"),
                      "threat_score": drone.get("threat_score"),
                      "approaching": bool(drone.get("approaching")),
                      "snapshot": f"{stem}.jpg", "clip": f"{stem}.mp4"}
            # Snapshot write is offloaded to avoid blocking the hot vision thread.
            try:
                self._io.submit(self._save_snapshot, frame.copy(), self.directory / record["snapshot"])
            except RuntimeError:
                record["snapshot"] = None
            frames = list(self.buffer)
            if len(frames) >= 2:
                writer = threading.Thread(target=self._write_clip,
                                          args=(frames, self.directory / record["clip"]),
                                          daemon=True)
                writer.start()
                self.clips.append(writer)
            else:
                record["clip"] = None
            self._history(record)
            saved = True
            camera.log("DRONE", f"Locked drone #{identifier} "
                                f"({(drone.get('confidence') or 0)*100:.0f}%) "
                                f"bearing {drone.get('bearing_deg')} deg "
                                f"threat {str(drone.get('threat_level') or 'LOW').upper()}")
            threat = str(drone.get("threat_level") or "").upper()
            if threat in {"HIGH", "CRITICAL"}:
                last = self.alerted_at.get(identifier, 0.0)
                if now - last >= self.alert_cooldown:
                    self.alerted_at[identifier] = now
                    camera.log("ALERT", f"High-threat drone #{identifier} {threat} "
                                        f"score {drone.get('threat_score')} "
                                        f"range {drone.get('range_m')}m approaching={bool(drone.get('approaching'))}")
        for identifier in self.locked-active:
            self.locked.discard(identifier)
            self._history({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                           "event": "unlock", "id": identifier})
            saved = True
        self.clips = [clip for clip in self.clips if clip.is_alive()]
        if saved:
            self._prune(now)

    def history(self):
        return list(self.recent)

    def close(self):
        self._io.shutdown(wait=False, cancel_futures=False)



class Diagnostics:
    """Keep clean frames and detection events so accuracy can be reviewed offline."""

    def __init__(self):
        self.directory = DIAGNOSTICS
        self.directory.mkdir(exist_ok=True)
        self.index = 0
        self.last_snapshot = 0.0
        self.last_detection = 0.0
        self.was_visible = False

    def _event(self, kind, now, fields):
        path = self.directory / "events.jsonl"
        if path.exists() and path.stat().st_size > 1_000_000:
            path.replace(self.directory / "events.1.jsonl")
        record = {"updated": datetime.now(timezone.utc).timestamp(), "at": round(now, 3),
                  "kind": kind, **fields}
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record)+"\n")

    def snapshot(self, frame, now, visible, detections, inference_ms, tracker):
        if now-self.last_snapshot < DIAGNOSTIC_INTERVAL:
            return
        self.last_snapshot = now
        path = self.directory / f"raw-{self.index % DIAGNOSTIC_FRAMES:02d}.jpg"
        cv2.imwrite(str(path), frame)
        self.index += 1
        state = tracker.state(now)
        (self.directory / "state.json").write_text(json.dumps({
            "updated": datetime.now(timezone.utc).timestamp(),
            "inference_ms": round(inference_ms, 2) if inference_ms is not None else None,
            "detections": [{"box": list(item.box), "confidence": round(item.confidence, 4)}
                           for item in detections],
            "tracker": state,
        }), encoding="utf-8")
        if bool(visible) != self.was_visible:
            self._event("track_start" if visible else "track_end", now, {"tracker": state})
            self.was_visible = bool(visible)
        if detections and now-self.last_detection >= 1:
            self.last_detection = now
            stamp = int(datetime.now(timezone.utc).timestamp()*1000)
            cv2.imwrite(str(self.directory / f"detect-{stamp}.jpg"), frame)
            saved = sorted(self.directory.glob("detect-*.jpg"))
            for old in saved[:-DIAGNOSTIC_DETECTIONS]:
                old.unlink(missing_ok=True)
            self._event("model_detections", now, {
                "detections": [{"box": list(item.box), "confidence": round(item.confidence, 4)}
                               for item in detections],
            })


def benchmark(detector, source, count):
    image = cv2.imread(str(source)) if source.suffix.lower() in {".png", ".jpg", ".jpeg"} else None
    capture = None if image is not None else cv2.VideoCapture(str(source))
    durations = []
    total_latencies = []
    counts = {}
    tracker = DroneSwarmTracker()
    motion = MotionDetector()
    try:
        for _ in range(count):
            if capture is not None:
                valid, image = capture.read()
                if not valid:
                    break
            frame_t0 = time.perf_counter()
            motion_rois = motion.update(image)
            started = time.perf_counter()
            objects = detector.detect(image, motion_rois)
            inference_ms = (time.perf_counter()-started)*1000
            durations.append(inference_ms)
            tracker.update(image, objects + motion_rois, time.perf_counter())
            total_latencies.append((time.perf_counter()-frame_t0)*1000)
            for item in objects:
                counts[item.label] = counts.get(item.label, 0)+1
    finally:
        if capture is not None:
            capture.release()
    if not durations:
        raise ValueError("No readable frames in benchmark source")
    ordered = sorted(durations)
    total_ordered = sorted(total_latencies)
    report = {"source": source.name, "frames": len(durations),
              "median_ms": round(statistics.median(durations), 2),
              "p95_ms": round(ordered[int((len(ordered)-1)*0.95)], 2),
              "inference_fps": round(1000/statistics.mean(durations), 2),
              "total_latency_ms": {
                  "median": round(statistics.median(total_latencies), 2),
                  "p95": round(total_ordered[int((len(total_ordered)-1)*0.95)], 2),
              },
              "detections": counts}
    write_json(RUNTIME / "inference-benchmark.json", report)
    print(report)


class Webcam:
    def __init__(self, ffmpeg, fps):
        self.process = subprocess.Popen([
            ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-f", "dshow",
            "-rtbufsize", "8M", "-framerate", str(camera.VIDEO_FPS),
            "-video_size", camera.VIDEO_SIZE, "-pixel_format", "yuyv422", "-i", f"video={camera.CAMERA}",
            "-map", "0:v:0", "-an", "-filter_threads", "2",
            "-vf", f"fps={fps},{CAMERA_FILTER}", "-c:v", "rawvideo", "-threads:v", "1",
            "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1",
        ], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
        self.condition = threading.Condition()
        self.frame = None
        self.captured_at = 0
        self.sequence = 0
        self.ended = False
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        size = WIDTH*HEIGHT*3
        with self.process.stdout as pipe:
            while len(data := pipe.read(size)) == size:
                with self.condition:
                    self.frame = data
                    self.captured_at = time.perf_counter()
                    self.sequence += 1
                    self.condition.notify()
        with self.condition:
            self.ended = True
            self.condition.notify()

    def next(self, previous):
        with self.condition:
            ready = self.condition.wait_for(
                lambda: self.sequence > previous or self.ended, timeout=5)
            if not ready or self.ended:
                detail = f"FFmpeg exit {self.process.poll()}" if self.ended else "5 seconds without a frame"
                raise RuntimeError(f"Integrated Webcam capture stopped ({detail})")
            sequence, data, captured_at = self.sequence, self.frame, self.captured_at
        frame = np.frombuffer(data, dtype=np.uint8).reshape(HEIGHT, WIDTH, 3)
        return sequence, frame, captured_at

    def close(self):
        camera.stop_process(self.process)
        self.reader.join(2)


def start_encoder(ffmpeg, username, password, fps=WORKSHOP_FPS, benchmark_only=False,
                  *, port=None, path=camera.STREAM_PATH, size=camera.VIDEO_SIZE):
    port = camera.LOCAL_PORT if port is None else port
    url = (f"rtsp://{quote(username, safe='')}:{quote(password, safe='')}"
           f"@{camera.LOCAL_HOST}:{port}/{quote(path, safe='/')}")
    output = ["-f", "null", "-"] if benchmark_only else ["-f", "rtsp", "-rtsp_transport", "tcp", url]
    process = subprocess.Popen([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostats", "-nostdin",
        "-progress", "pipe:1", "-f", "rawvideo", "-pix_fmt", "bgr24",
        "-video_size", size, "-framerate", str(fps),
        "-use_wallclock_as_timestamps", "1", "-i", "pipe:0",
        "-an", "-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency",
        "-pix_fmt", "yuv420p", "-fps_mode", "passthrough",
        "-vf", "setpts='if(isnan(PREV_OUTPTS),PTS,max(PTS,PREV_OUTPTS+1))'",
        "-b:v", "2400k", "-maxrate", "2400k", "-bufsize", "1200k",
        "-g", str(fps), "-keyint_min", str(fps), "-sc_threshold", "0", "-bf", "0", *output,
    ], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        env={key: value for key, value in os.environ.items() if key != "FFREPORT"})
    progress = Progress()
    reader = threading.Thread(target=progress.consume, args=(process,), daemon=True)
    reader.start()
    return process, progress, reader


class LatestWriter:
    def __init__(self, write_frame):
        self.queue = Queue(maxsize=1)
        self.stopped = threading.Event()
        self.failed = threading.Event()
        self.dropped = 0
        self.write_latency_ms = deque(maxlen=900)
        self.thread = threading.Thread(target=self.write, args=(write_frame,), daemon=True)
        self.thread.start()

    def submit(self, frame, captured_at=None):
        item = frame, captured_at
        try:
            self.queue.put_nowait(item)
        except Full:
            try:
                self.queue.get_nowait()
                self.dropped += 1
            except Empty:
                pass
            self.queue.put_nowait(item)

    def write(self, write_frame):
        try:
            while not self.stopped.is_set():
                try:
                    frame, captured_at = self.queue.get(timeout=.2)
                except Empty:
                    continue
                write_frame(memoryview(frame))
                if captured_at is not None:
                    self.write_latency_ms.append((time.perf_counter() - captured_at) * 1000)
        except (OSError, ValueError):
            self.failed.set()

    def latency(self):
        samples = sorted(self.write_latency_ms.copy())
        if samples:
            return {"samples": len(samples), "median": round(statistics.median(samples), 2),
                    "p95": round(samples[math.ceil(len(samples) * .95) - 1], 2)}
        return None


def write_preview(frame):
    encoded, jpeg = cv2.imencode(".jpg", np.asarray(frame), [cv2.IMWRITE_JPEG_QUALITY, 88])
    if encoded:
        try:
            write_bytes(PREVIEW, jpeg.tobytes())
        except OSError:
            # A reader can briefly hold the previous file open on Windows.
            pass


def infer(detector, frame, motion=()):
    began = time.perf_counter()
    return detector.detect(frame, motion), (time.perf_counter()-began)*1000


@dataclass(frozen=True)
class PublisherState:
    writer: LatestWriter | None = None
    progress: Progress | None = None
    error: str | None = None
    last_disconnect: str | None = None
    reconnects: int = 0
    encoder_pid: int | None = None
    tunnel_pid: int | None = None


class AnnotatedPublisher:
    def __init__(self, ffmpeg, cloudflared, username, password, fps, *,
                 port=None, path=camera.STREAM_PATH, size=camera.VIDEO_SIZE):
        self.ffmpeg, self.cloudflared = ffmpeg, cloudflared
        self.username, self.password, self.fps = username, password, fps
        self.port, self.path, self.size = port, path, size
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rtsp-tunnel")
        self.opening = None
        self.tunnel = self.encoder = self.writer = self.reader = self.progress = None
        self.retry_at = 0
        self.consecutive_failures = 0
        self.error = None
        self.last_disconnect = None
        self.reconnects = 0
        self.tunnel_failures = 0
        self.state = PublisherState()
        self.stopped = threading.Event()
        self.manager = threading.Thread(target=self.manage, name="rtsp-publisher", daemon=True)
        self.manager.start()

    def manage(self):
        while not self.stopped.is_set():
            self.update(time.monotonic())
            self.state = PublisherState(
                self.writer, self.progress, self.error, self.last_disconnect, self.reconnects,
                self.encoder.pid if self.encoder else None, self.tunnel.pid if self.tunnel else None,
            )
            self.stopped.wait(.05)

    def stop_encoder(self):
        if self.encoder is not None:
            self.state = PublisherState(
                error=self.error, last_disconnect=self.last_disconnect, reconnects=self.reconnects,
                tunnel_pid=self.tunnel.pid if self.tunnel else None,
            )
            self.writer.stopped.set()
            camera.stop_process(self.encoder)
            self.writer.thread.join(2)
            try:
                self.encoder.stdin.close()
            except OSError:
                pass
            self.reader.join(2)
            self.encoder = self.writer = self.reader = self.progress = None

    def update(self, now):
        if self.error or now < self.retry_at:
            return
        try:
            if self.encoder is not None:
                tunnel_exit = self.tunnel.poll()
                encoder_exit = self.encoder.poll()
                if tunnel_exit is not None:
                    raise RuntimeError(f"Cloudflare tunnel exited ({tunnel_exit})")
                if encoder_exit is not None:
                    raise RuntimeError(f"RTSP encoder exited ({encoder_exit})")
                if self.writer.failed.is_set():
                    raise RuntimeError("RTSP encoder input pipe closed")
                if now - self.progress.last_frame_at > camera.FRAME_TIMEOUT:
                    raise RuntimeError("RTSP encoder stopped reporting frame progress")
                if self.progress.first_frame_at is not None:
                    if now - self.progress.first_frame_at >= camera.FRAME_TIMEOUT:
                        self.tunnel_failures = 0
                        self.consecutive_failures = 0
                return
            if self.opening is not None:
                if not self.opening.done():
                    return
                opening, self.opening = self.opening, None
                self.tunnel = opening.result()
            if self.tunnel is None or self.tunnel.poll() is not None:
                self.opening = self.worker.submit(camera.start_tunnel, self.cloudflared, self.port)
                return
            self.encoder, self.progress, self.reader = start_encoder(
                self.ffmpeg, self.username, self.password, self.fps,
                port=self.port, path=self.path, size=self.size)
            self.writer = LatestWriter(self.encoder.stdin.write)
        except (OSError, RuntimeError) as error:
            progress = self.progress
            self.stop_encoder()
            self.last_disconnect = str(error)
            if progress and progress.last_error:
                self.last_disconnect += f": {progress.last_error}"
            if progress and progress.unauthorized:
                self.error = "Factory-AIoT rejected RTSP publishing (401 Unauthorized)"
            else:
                self.reconnects += 1
                delay = min(30, camera.RETRY_DELAY * (2 ** min(self.consecutive_failures, 4)))
                self.consecutive_failures += 1
                self.retry_at = time.monotonic() + delay
            self.tunnel_failures += 1
            if (self.error or self.tunnel is None or self.tunnel.poll() is not None
                    or self.tunnel_failures >= 2):
                camera.stop_process(self.tunnel)
                self.tunnel = None
                self.tunnel_failures = 0
            camera.log("RTSP", self.error or f"{self.last_disconnect}. Retrying.")

    def close(self):
        self.stopped.set()
        self.manager.join()
        self.stop_encoder()
        self.worker.shutdown(cancel_futures=True)
        if self.opening is not None and not self.opening.cancelled() and self.opening.exception() is None:
            camera.stop_process(self.opening.result())
        camera.stop_process(self.tunnel)


def _telemetry_for_track(track_state, width, height, fps=24.0):
    state = dict(track_state or {})
    box = state.get("box")
    if box and len(box) == 4:
        cx = float(box[0]) + float(box[2]) / 2.0
        cy = float(box[1]) + float(box[3]) / 2.0
        err_x = max(-1.0, min(1.0, (cx - width / 2.0) / max(width / 2.0, 1.0)))
        err_y = max(-1.0, min(1.0, (cy - height / 2.0) / max(height / 2.0, 1.0)))
        hfov = 70.0
        vfov = hfov * (height / max(width, 1))
        az_deg = err_x * (hfov / 2.0)
        el_deg = -err_y * (vfov / 2.0)
        state.setdefault("err_x", round(err_x, 4))
        state.setdefault("err_y", round(err_y, 4))
        state.setdefault("az_deg", round(az_deg, 2))
        state.setdefault("el_deg", round(el_deg, 2))
        vel = state.get("velocity_px_s")
        if vel and len(vel) == 2:
            state.setdefault("vel_x_deg_s", round((float(vel[0]) / max(width, 1)) * hfov, 2))
            state.setdefault("vel_y_deg_s", round((-float(vel[1]) / max(height, 1)) * vfov, 2))
        else:
            state.setdefault("vel_x_deg_s", 0.0)
            state.setdefault("vel_y_deg_s", 0.0)
    else:
        state.setdefault("err_x", None)
        state.setdefault("err_y", None)
        state.setdefault("az_deg", None)
        state.setdefault("el_deg", None)
        state.setdefault("vel_x_deg_s", None)
        state.setdefault("vel_y_deg_s", None)
    return state


def run(detector, publish, seconds, fps_target=WORKSHOP_FPS, benchmark_only=False):
    ffmpeg, cloudflared = shutil.which("ffmpeg"), shutil.which("cloudflared")
    username = os.environ.get("SKYWATCH_RTSP_USERNAME", "Kaine")
    password = os.environ.pop("SKYWATCH_RTSP_PASSWORD", "")
    if not ffmpeg or (publish and not all((cloudflared, username, password))):
        raise SystemExit("FFmpeg is required. RTSP also requires cloudflared and SKYWATCH_RTSP_PASSWORD.")
    deadline = time.monotonic()+seconds if seconds else float("inf")
    started = time.monotonic()
    retries = 0
    publisher = AnnotatedPublisher(ffmpeg, cloudflared, username, password, fps_target) if publish else None
    camera_ready = False
    healthy = False
    camera.log("CAMERA", f"Opening {camera.CAMERA} at {camera.VIDEO_SIZE}, output {fps_target} FPS")
    pool = (ThreadPoolExecutor(max_workers=1, thread_name_prefix="recognition")
            if detector is not None else None)
    report_path = RUNTIME / f"camera-720p-{fps_target}.json" if benchmark_only else TELEMETRY
    preview_writer = None if benchmark_only else LatestWriter(write_preview)
    recorder = None
    guidance = None
    if detector is not None and not benchmark_only:
        try:
            recorder = DetectionRecorder()
        except OSError:
            camera.log("WARNING", "Optional detection recorder unavailable")
        try:
            guidance = GuidanceOutput.from_env()
        except Exception:
            guidance = None
            camera.log("WARNING", "Optional guidance output unavailable")
    resource_samples = []
    previous_cpu = {}
    previous_cpu_at = None
    try:
        while time.monotonic() < deadline:
            webcam = encoder = reader = guard = writer = pending = None
            stop_guard = threading.Event()
            try:
                webcam = Webcam(ffmpeg, fps_target)
                if benchmark_only:
                    encoder, progress, reader = start_encoder(ffmpeg, username, password, fps_target, benchmark_only)
                    writer = LatestWriter(encoder.stdin.write)

                    def watch():
                        while not stop_guard.wait(0.5):
                            if (time.monotonic() >= deadline or
                                    time.monotonic()-progress.last_frame_at > camera.FRAME_TIMEOUT):
                                camera.stop_process(encoder)
                                return

                    guard = threading.Thread(target=watch, daemon=True)
                    guard.start()
                sequence = skipped = 0
                frames = deque()
                detections = []
                fresh_detections = []
                tracker = DroneSwarmTracker()
                motion_detector = MotionDetector()
                diagnostics = None
                if detector is not None and not benchmark_only:
                    try:
                        diagnostics = Diagnostics()
                    except OSError:
                        camera.log("WARNING", "Could not initialize optional diagnostics")
                inference_ms = None
                detect_at = report_at = preview_at = 0
                frame_index = 0
                detect_stride = DETECT_STRIDE
                capture_ms = track_ms = 0.0
                total_latency_samples = deque(maxlen=300)
                latency_report = {"median": None, "p95": None}
                track_state = {"visible": False, "confidence": None, "tracking": False,
                               "locked": False, "coasting": False, "drones": []}
                while time.monotonic() < deadline:
                    frame_wait_t0 = time.perf_counter()
                    current, frame, captured_at = webcam.next(sequence)
                    capture_ms = (time.perf_counter() - captured_at) * 1000 if captured_at else (time.perf_counter() - frame_wait_t0) * 1000
                    skipped += current-sequence-1
                    sequence = current
                    frame_index += 1
                    now = time.monotonic()
                    if not camera_ready:
                        camera_ready = True
                        camera.log("CAMERA", "Received the first complete webcam frame")
                    state = publisher.state if publisher else PublisherState()
                    frames.append(now)
                    while now-frames[0] > 2:
                        frames.popleft()
                    elapsed = now - frames[0]
                    fps = (len(frames)-1)/elapsed if elapsed > 0 else 0
                    if pending and pending.done():
                        try:
                            detections, inference_ms = pending.result()
                        except (cv2.error, RuntimeError, ValueError):
                            camera.log("WARNING", "Drone inference failed; continuing video without labels")
                            detections = []
                            inference_ms = None
                            detect_at = now + 2
                        fresh_detections = detections
                        pending = None
                        # Defense posture: reacquire/confirm faster for unlocked, approaching,
                        # or high-threat tracks; keep a steady cadence for stable locks.
                        threat = str(track_state.get("threat_level") or "").upper()
                        urgent = threat in {"HIGH", "CRITICAL"} or any(
                            item.get("approaching") for item in track_state.get("drones", []))
                        if track_state.get("locked") and not urgent:
                            detect_at = max(detect_at, now + DETECTION_INTERVAL)
                        elif track_state.get("visible") or urgent:
                            detect_at = max(detect_at, now + min(DETECTION_INTERVAL, .04))
                        else:
                            detect_at = now
                    motion_detections = (motion_detector.update(frame)
                                         if detector is not None else [])
                    should_detect = False
                    if pool is not None and pending is None and now >= detect_at:
                        # Decoupled detection: skip full inference on intermediate frames when
                        # a lock/coast is stable and no urgent reacquire is needed.
                        stride_due = (frame_index % detect_stride == 0)
                        urgent = str(track_state.get("threat_level") or "").upper() in {"HIGH", "CRITICAL"}
                        if not track_state.get("visible") or not track_state.get("locked") or track_state.get("coasting") or urgent or stride_due:
                            should_detect = True
                    if should_detect:
                        rois = []
                        # When locked/coasting, restrict ROI zoom to Kalman-predicted window
                        # (plus motion ROIs) to cut redundant inference.
                        for drone in track_state.get("drones", [])[:2]:
                            pbox = drone.get("predicted_box") or drone.get("box")
                            if pbox and len(pbox) == 4:
                                rois.append(Detection(tuple(int(v) for v in pbox), LABEL,
                                                      float(drone.get("confidence") or 0.0),
                                                      "track"))
                        if not track_state.get("locked") and not track_state.get("coasting"):
                            # During search/unlocked, also allow motion ROIs to seed discovery.
                            rois.extend(motion_detections)
                        elif not rois:
                            rois.extend(motion_detections)
                        pending = pool.submit(infer, detector, frame, rois[:4])
                        # Locked targets: keep steady cadence. Searching/unlocked: scan faster.
                        interval = DETECTION_INTERVAL if track_state.get("locked") else min(DETECTION_INTERVAL, .04)
                        detect_at = now + interval
                    track_t0 = time.perf_counter()
                    # Intermediate frames: no new model detections; tracker uses Kalman+flow.
                    found = fresh_detections+([] if (track_state.get("locked") or track_state.get("coasting")) else motion_detections)
                    visible = tracker.update(frame, found, now) if detector is not None else []
                    track_ms = (time.perf_counter() - track_t0) * 1000
                    track_state = (tracker.state(now) if detector is not None
                                   else {"visible": False, "confidence": None,
                                         "tracking": False, "locked": False, "coasting": False, "drones": [],
                                         "threat_level": None, "threat_score": None})
                    track_state = _telemetry_for_track(track_state, frame.shape[1], frame.shape[0], fps)
                    total_latency_ms = (time.perf_counter() - captured_at) * 1000 if captured_at else (time.perf_counter() - frame_wait_t0) * 1000
                    total_latency_samples.append(total_latency_ms)
                    if total_latency_samples:
                        ordered_lat = sorted(total_latency_samples)
                        latency_report = {
                            "median": round(statistics.median(ordered_lat), 2),
                            "p95": round(ordered_lat[min(len(ordered_lat)-1, int(len(ordered_lat)*0.95))], 2),
                        }
                    if diagnostics is not None:
                        try:
                            diagnostics.snapshot(frame, now, visible, found, inference_ms, tracker)
                        except (OSError, cv2.error):
                            diagnostics = None
                            camera.log("WARNING", "Optional diagnostics stopped after a snapshot error")
                    fresh_detections = []
                    if encoder is not None and (encoder.poll() is not None or writer.failed.is_set()):
                        raise RuntimeError("Annotated encoder stopped")
                    on_air = bool(state.progress and state.progress.first_frame_at is not None)
                    if on_air:
                        mode = "SENDING"
                    elif publisher and not state.error:
                        mode = "RECONNECTING" if state.reconnects else "CONNECTING"
                    else:
                        mode = "LOCAL"
                    annotated = annotate(frame.copy(), visible, fps, mode,
                                         inference_ms is not None if pool is not None else None,
                                         locked=track_state.get("locked", False))
                    if recorder is not None:
                        try:
                            recorder.add(annotated, now)
                            recorder.observe(annotated, now, track_state.get("drones", []))
                        except (OSError, cv2.error):
                            recorder = None
                            camera.log("WARNING", "Optional detection recorder stopped")
                    if guidance is not None:
                        try:
                            guidance.publish(track_state, latency_ms=total_latency_ms, now=now)
                        except Exception:
                            pass
                    encoder_writer = writer or state.writer
                    if encoder_writer is not None:
                        encoder_writer.submit(annotated, captured_at)
                    if preview_writer is not None and now >= preview_at:
                        preview_writer.submit(annotated)
                        preview_at = now+.125
                    if now >= report_at:
                        healthy = not publish or on_air
                        if benchmark_only:
                            processes = [psutil.Process(), psutil.Process(webcam.process.pid), psutil.Process(encoder.pid)]
                            counters = {}
                            rss = 0
                            for process in processes:
                                try:
                                    cpu = process.cpu_times()
                                    counters[process.pid] = cpu.user + cpu.system
                                    rss += process.memory_info().rss
                                except psutil.Error:
                                    continue
                            if previous_cpu_at is not None:
                                cpu = 100*sum(value-previous_cpu[pid] for pid, value in counters.items()
                                              if pid in previous_cpu)/(now-previous_cpu_at)
                                resource_samples.append([round(cpu, 2), round(rss/1048576, 2)])
                            previous_cpu, previous_cpu_at = counters, now
                        write_json(report_path, {
                            "updated": datetime.now(timezone.utc).timestamp(),
                            "status": "publishing" if publish and healthy else
                                      "publish failed" if state.error else
                                      "connecting" if publish else "local recognition",
                            "publish_error": state.error,
                            "rtsp_reconnects": state.reconnects,
                            "rtsp_last_disconnect": state.last_disconnect,
                            "fps": round(fps, 2), "inference_ms": round(inference_ms, 2) if inference_ms is not None else None,
                            "dropped_input_frames": skipped, "retries": retries,
                            "capture_frames": sequence,
                            "recognition_enabled": detector is not None,
                            "camera_id": "CAM-01",
                            "resolution": f"{WIDTH}x{HEIGHT}",
                            "encoder_queue_drops": encoder_writer.dropped if encoder_writer else 0,
                            "capture_to_encoder_input_ms": encoder_writer.latency() if encoder_writer else None,
                            "uptime_seconds": round(now-started),
                            "detections": [item.label for item in visible],
                            "drone": track_state,
                            "drones": track_state.get("drones", []),
                            "detection_history": recorder.history() if recorder else [],
                            "encoder": (state.progress.fields if state.progress
                                        else progress.fields if encoder is not None else {}),
                            "resources": resource_samples,
                            "encoder_pid": state.encoder_pid,
                            "tunnel_pid": state.tunnel_pid,
                            "latency_ms": {
                                "capture_ms": round(capture_ms, 2),
                                "inference_ms": round(inference_ms, 2) if inference_ms is not None else None,
                                "track_ms": round(track_ms, 2),
                                "total_latency_ms": round(total_latency_ms, 2),
                                "median_total_latency_ms": latency_report.get("median"),
                                "p95_total_latency_ms": latency_report.get("p95"),
                            },
                            "detect_stride": detect_stride,
                        })
                        report_at = now+1
            except (OSError, RuntimeError) as error:
                if time.monotonic() < deadline:
                    camera.log("WARNING", f"Recognition pipeline interrupted: {error}")
                    retries += 1
            finally:
                stop_guard.set()
                if guard is not None:
                    guard.join(6)
                if webcam is not None:
                    webcam.close()
                if encoder is not None:
                    writer.stopped.set()
                    camera.stop_process(encoder)
                    writer.thread.join(2)
                    try:
                        encoder.stdin.close()
                    except OSError:
                        pass
                    reader.join(2)
            if not camera_ready and retries >= STARTUP_ATTEMPTS:
                raise RuntimeError("Integrated Webcam startup retries exhausted")
            if time.monotonic() < deadline:
                time.sleep(min(camera.RETRY_DELAY, deadline-time.monotonic()))
    except KeyboardInterrupt:
        camera.log("INFO", "Shutdown requested")
    finally:
        if pool is not None:
            pool.shutdown(cancel_futures=True)
        if publisher:
            publisher.close()
        if guidance is not None:
            try:
                guidance.close()
            except Exception:
                pass
        if recorder is not None:
            try:
                recorder.close()
            except Exception:
                pass
        if preview_writer is not None:
            preview_writer.stopped.set()
            preview_writer.thread.join()
            PREVIEW.unlink(missing_ok=True)
        try:
            last = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            last = {}
        last.update(status="stopped", updated=datetime.now(timezone.utc).timestamp(), retries=retries)
        write_json(report_path, last)
    return 0 if healthy else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=ROOT / "models" / "drone-yolo11n-480.onnx")
    parser.add_argument("--benchmark", type=Path, help="Controlled image or video on disk")
    parser.add_argument("--frames", type=int, default=60)
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--webcam-only", action="store_true", help="Skip drone detection and show the live webcam HUD")
    parser.add_argument("--fps", type=int, choices=(20, 24, 30), default=WORKSHOP_FPS)
    parser.add_argument("--profile-benchmark", action="store_true", help="Encode live webcam frames to a local null output")
    parser.add_argument("--seconds", type=float, default=0, help="Stop after this duration")
    args = parser.parse_args()
    if args.seconds < 0 or args.frames < 1 or (args.benchmark and args.publish):
        parser.error("Use positive limits and choose either benchmark or publishing")
    if args.profile_benchmark and (args.benchmark or args.publish or args.seconds <= 0):
        parser.error("A profile benchmark needs a positive duration and a local webcam")
    cv2.setNumThreads(8)
    model = DroneDetector(args.model) if args.benchmark or not args.webcam_only else None
    if args.benchmark:
        benchmark(model, args.benchmark, args.frames)
    else:
        from process_guard import exclusive_file

        try:
            with exclusive_file(RUNTIME / "webcam.lock", "Integrated Webcam recognition"):
                if not args.publish and camera.port_is_open():
                    raise RuntimeError(f"Port {camera.LOCAL_PORT} is active. Stop the existing publisher before starting recognition.")
                raise SystemExit(run(model, args.publish, args.seconds, args.fps, args.profile_benchmark))
        except RuntimeError as error:
            raise SystemExit(str(error)) from None
