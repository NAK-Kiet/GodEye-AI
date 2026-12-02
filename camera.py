"""Publish the integrated laptop webcam to Factory-AIoT.

Set SKYWATCH_RTSP_PASSWORD in the environment before running this script.
An optional SKYWATCH_RTSP_USERNAME overrides the Factory-AIoT account name.
"""

import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import quote


SERVER = "iot-rtsp.kh-drdc.com"
STREAM_PATH = "factory.io/Kaine/esp32_object_detechtion"
LOCAL_HOST = "127.0.0.1"
LOCAL_PORT = 18554
CAMERA = "Integrated Webcam"
VIDEO_SIZE = "1280x720"
VIDEO_FPS = 30
VIDEO_BITRATE = "1500k"
RETRY_DELAY = 3
TUNNEL_TIMEOUT = 15
FRAME_TIMEOUT = 30


def log(level, message):
    print(f"[{time.strftime('%H:%M:%S')}] [{level}] {message}", flush=True)


def stop_process(process):
    if process is None or process.poll() is not None:
        return
    try:
        process.terminate()
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    except ProcessLookupError:
        pass


def port_is_open(port=None):
    port = LOCAL_PORT if port is None else port
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex((LOCAL_HOST, port)) == 0


def start_tunnel(cloudflared, port=None):
    port = LOCAL_PORT if port is None else port
    if port_is_open(port):
        raise RuntimeError(f"{LOCAL_HOST}:{port} is already in use")
    command = [
        cloudflared, "access", "tcp", "--hostname", SERVER,
        "--url", f"{LOCAL_HOST}:{port}", "--loglevel", "error",
    ]
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + TUNNEL_TIMEOUT
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"Cloudflare exited with code {process.returncode}")
            if port_is_open(port) and process.poll() is None:
                log("TUNNEL", f"Listening on {LOCAL_HOST}:{port}")
                return process
            time.sleep(0.25)
        raise RuntimeError("Cloudflare listener did not start in time")
    except BaseException:
        stop_process(process)
        raise


class Publisher:
    def __init__(self, ffmpeg, username, password):
        url = (
            f"rtsp://{quote(username, safe='')}:{quote(password, safe='')}"
            f"@{LOCAL_HOST}:{LOCAL_PORT}/{STREAM_PATH}"
        )
        command = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-nostats",
            "-nostdin", "-progress", "pipe:1",
            "-f", "dshow", "-rtbufsize", "128M",
            "-framerate", str(VIDEO_FPS), "-video_size", VIDEO_SIZE,
            "-i", f"video={CAMERA}", "-map", "0:v:0", "-an", "-sn", "-dn",
            "-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency",
            "-pix_fmt", "yuv420p", "-s", VIDEO_SIZE, "-r", str(VIDEO_FPS),
            "-b:v", VIDEO_BITRATE, "-maxrate", VIDEO_BITRATE, "-bufsize", VIDEO_BITRATE,
            "-g", str(VIDEO_FPS), "-keyint_min", str(VIDEO_FPS),
            "-sc_threshold", "0", "-bf", "0", "-f", "rtsp",
            "-rtsp_transport", "tcp", url,
        ]
        child_env = os.environ.copy()
        child_env.pop("SKYWATCH_RTSP_PASSWORD", None)
        child_env.pop("FFREPORT", None)
        self.last_frame_at = time.monotonic()
        self.process = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, errors="replace", env=child_env,
        )
        self.reader = threading.Thread(target=self.read_progress, daemon=True)
        self.reader.start()

    def read_progress(self):
        previous_frame = 0
        with self.process.stdout as output:
            for line in output:
                field, _, value = line.strip().partition("=")
                if field == "frame" and value.strip().isdigit():
                    frame = int(value)
                    if frame > previous_frame:
                        self.last_frame_at = time.monotonic()
                        if previous_frame == 0:
                            log("VIDEO", "FFmpeg reported its first published frame")
                        previous_frame = frame
                elif line.startswith("["):
                    safe_line = re.sub(r"(?i)rtsp://\S+", "[RTSP URL]", line.strip())
                    log("FFMPEG", safe_line)

    def stop(self):
        stop_process(self.process)
        self.reader.join(timeout=2)


def main():
    username = os.environ.get("SKYWATCH_RTSP_USERNAME", "Kaine")
    password = os.environ.pop("SKYWATCH_RTSP_PASSWORD", "")
    if not username or not password:
        log("ERROR", "Set SKYWATCH_RTSP_PASSWORD and use a nonempty account name")
        return 1
    ffmpeg = shutil.which("ffmpeg")
    cloudflared = shutil.which("cloudflared")
    if not ffmpeg or not cloudflared:
        log("ERROR", "FFmpeg and cloudflared must be available on PATH")
        return 1

    log("CAMERA", f"{CAMERA}, {VIDEO_SIZE}, {VIDEO_FPS} FPS")
    tunnel = None
    publisher = None
    try:
        while True:
            try:
                if tunnel is None:
                    tunnel = start_tunnel(cloudflared)
                publisher = Publisher(ffmpeg, username, password)
                log("VIDEO", "Started FFmpeg, awaiting published frames")
                while True:
                    if tunnel.poll() is not None:
                        raise RuntimeError(f"Cloudflare exited with code {tunnel.returncode}")
                    if publisher.process.poll() is not None:
                        raise RuntimeError(f"FFmpeg exited with code {publisher.process.returncode}")
                    if time.monotonic() - publisher.last_frame_at >= FRAME_TIMEOUT:
                        raise RuntimeError("FFmpeg stopped reporting new frames")
                    time.sleep(0.5)
            except (OSError, RuntimeError) as error:
                log("WARNING", str(error))
            finally:
                if publisher is not None:
                    publisher.stop()
                    publisher = None
                if tunnel is not None and tunnel.poll() is not None:
                    tunnel = None
            log("INFO", f"Retrying in {RETRY_DELAY} seconds")
            time.sleep(RETRY_DELAY)
    except KeyboardInterrupt:
        log("INFO", "Shutdown requested")
    finally:
        stop_process(tunnel)
    return 0


if __name__ == "__main__":
    sys.exit(main())
