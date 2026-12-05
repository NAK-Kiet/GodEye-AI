
"""
SkyWatch AI - Factory-AIoT Camera Streaming
Python 3.12+
Dependencies: FFmpeg and cloudflared

Start: py -3.12 camera.py
Stop:  Ctrl+C
"""

import os
import platform
import shutil
import socket
import subprocess
import sys
import time
from urllib.parse import quote


# ==================================================
# USER SETTINGS
# ==================================================

USERNAME = os.environ.get("SKYWATCH_RTSP_USERNAME", "Kaine")
PASSWORD = os.environ.get("SKYWATCH_RTSP_PASSWORD", "")

SERVER = "iot-rtsp.kh-drdc.com"
STREAM_PATH = "factory.io/Kaine/esp32_object_detechtion"

LOCAL_PORT = 18554

# Camera settings
# SOURCE: "webcam" or "test"
SOURCE = "webcam"

# Leave empty for automatic camera selection
CAMERA = "Integrated Webcam"

# Video settings
VIDEO_SIZE = "1280x720"
VIDEO_FPS = 30
VIDEO_BITRATE = "1500k"

# Reconnection settings
RETRY_DELAY = 3
TUNNEL_TIMEOUT = 15


# ==================================================
# SYSTEM FUNCTIONS
# ==================================================

def log(level, message):
    timestamp = time.strftime("%H:%M:%S")
    print(f"[{timestamp}] [{level}] {message}", flush=True)


def check_dependencies():
    missing = []

    for tool in ("ffmpeg", "cloudflared"):
        if shutil.which(tool) is None:
            missing.append(tool)
        else:
            log("OK", f"{tool} is available")

    if missing:
        log("ERROR", "Missing required tools")

        if "ffmpeg" in missing:
            print("winget install -e --id Gyan.FFmpeg")

        if "cloudflared" in missing:
            print("winget install -e --id Cloudflare.cloudflared")

        print("Restart PowerShell after installation.")
        sys.exit(1)


def stop_process(process):
    if process is None:
        return

    if process.poll() is not None:
        return

    try:
        process.terminate()
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    except OSError:
        pass


def port_is_open():
    try:
        with socket.create_connection(
            ("127.0.0.1", LOCAL_PORT),
            timeout=1
        ):
            return True
    except OSError:
        return False


# ==================================================
# CAMERA CONFIGURATION
# ==================================================

def find_windows_camera():
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-list_devices", "true",
            "-f", "dshow",
            "-i", "dummy"
        ],
        capture_output=True,
        text=True,
        errors="replace"
    )

    for line in result.stderr.splitlines():
        if "(video)" in line and '"' in line:
            return line.split('"')[1]

    raise RuntimeError("No Windows webcam detected.")



def camera_input():

    if SOURCE == "test":
        log("CAMERA", "Using synthetic test pattern")

        return [
            "-re",
            "-f", "lavfi",
            "-i",
            f"testsrc=size={VIDEO_SIZE}:rate={VIDEO_FPS}"
        ]

    if SOURCE != "webcam":
        raise RuntimeError("SOURCE must be webcam or test")

    system = platform.system()

    if system == "Windows":
        camera_name = CAMERA or find_windows_camera()

        log("CAMERA", f"Selected: {camera_name}")

        return [
            "-f", "dshow",
            "-rtbufsize", "128M",
            "-framerate", str(VIDEO_FPS),
            "-video_size", VIDEO_SIZE,
            "-i", f"video={camera_name}"
        ]

    if system == "Darwin":
        return [
            "-f", "avfoundation",
            "-framerate", str(VIDEO_FPS),
            "-video_size", VIDEO_SIZE,
            "-i", f"{CAMERA or '0'}:none"
        ]

    if system == "Linux":
        return [
            "-f", "v4l2",
            "-framerate", str(VIDEO_FPS),
            "-video_size", VIDEO_SIZE,
            "-i", CAMERA or "/dev/video0"
        ]

    raise RuntimeError(f"Unsupported OS: {system}")


# ==================================================
# CLOUDFLARE TCP TUNNEL
# ==================================================

def start_tunnel():

    if port_is_open():
        raise RuntimeError(
            f"Local port {LOCAL_PORT} is already in use."
        )

    log("TUNNEL", f"Connecting to {SERVER}")

    command = [
        "cloudflared",
        "access", "tcp",
        "--hostname", SERVER,
        "--url", f"localhost:{LOCAL_PORT}",
        "--loglevel", "error"
    ]

    process = subprocess.Popen(command)

    try:
        deadline = time.monotonic() + TUNNEL_TIMEOUT

        while time.monotonic() < deadline:

            if process.poll() is not None:
                raise RuntimeError("Cloudflare tunnel exited")

            if port_is_open():
                log("TUNNEL", "Local TCP tunnel is ready")
                return process

            time.sleep(0.5)

        raise RuntimeError("Tunnel startup timed out")

    except BaseException:
        stop_process(process)
        raise


# ==================================================
# FFMPEG VIDEO STREAMING
# ==================================================

def start_video():

    username = quote(USERNAME, safe="")
    password = quote(PASSWORD, safe="")

    rtsp_url = (
        f"rtsp://{username}:{password}"
        f"@localhost:{LOCAL_PORT}/{STREAM_PATH}"
    )

    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel", "info",
        "-stats",
        "-nostdin",

        *camera_input(),

        "-map", "0:v:0",
        "-an",
        "-sn",
        "-dn",

        "-c:v", "libx264",
        "-preset", "veryfast",
        "-tune", "zerolatency",

        "-pix_fmt", "yuv420p",
        "-s", VIDEO_SIZE,
        "-r", str(VIDEO_FPS),

        "-b:v", VIDEO_BITRATE,
        "-maxrate", VIDEO_BITRATE,
        "-bufsize", VIDEO_BITRATE,

        "-g", str(VIDEO_FPS),
        "-keyint_min", str(VIDEO_FPS),
        "-sc_threshold", "0",
        "-bf", "0",

        "-f", "rtsp",
        "-rtsp_transport", "tcp",

        rtsp_url
    ]

    log("VIDEO", "Starting FFmpeg publisher")
    log("VIDEO", f"Resolution: {VIDEO_SIZE}")
    log("VIDEO", f"Frame rate: {VIDEO_FPS} FPS")
    log("VIDEO", f"Bitrate: {VIDEO_BITRATE}")
    log("VIDEO", f"Stream path: {STREAM_PATH}")

    # Do not print the command because it contains credentials.
    return subprocess.Popen(command)


# ==================================================
# MAIN PROGRAM
# ==================================================

def main():

    print("=" * 55)
    print(" SKYWATCH AI - Factory-AIoT Camera Streaming")
    print("=" * 55)

    if not PASSWORD or PASSWORD == "YOUR_MQTT_PASSWORD":
        log("ERROR", "Set SKYWATCH_RTSP_PASSWORD")
        return 1

    check_dependencies()

    tunnel = None
    video = None

    try:
        while True:

            try:
                if tunnel is None or tunnel.poll() is not None:

                    stop_process(video)
                    video = None

                    stop_process(tunnel)
                    tunnel = None

                    tunnel = start_tunnel()

                if video is None or video.poll() is not None:

                    video = start_video()

                    log("INFO", "Video publisher started")
                    log("INFO", "Open Factory-AIoT to verify video")

                # Monitor both processes continuously
                while (
                    tunnel.poll() is None
                    and video.poll() is None
                ):
                    time.sleep(0.5)

                if tunnel.poll() is not None:
                    log("WARNING", "Tunnel disconnected")

                    stop_process(video)
                    video = None
                    tunnel = None

                elif video.poll() is not None:
                    log(
                        "WARNING",
                        f"FFmpeg exited with code {video.returncode}"
                    )

                    video = None

            except (RuntimeError, OSError) as error:
                log("ERROR", str(error))

                stop_process(video)
                stop_process(tunnel)

                video = None
                tunnel = None

            log("INFO", f"Retrying in {RETRY_DELAY} seconds")
            time.sleep(RETRY_DELAY)

    except KeyboardInterrupt:
        log("INFO", "Shutdown requested")

    finally:
        log("INFO", "Stopping video publisher")
        stop_process(video)

        log("INFO", "Closing Cloudflare tunnel")
        stop_process(tunnel)

        log("OK", "SkyWatch AI stopped")

    return 0


if __name__ == "__main__":
    sys.exit(main())
