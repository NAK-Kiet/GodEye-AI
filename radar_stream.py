"""Publish a labeled simulation as a separate Factory-AIoT Live Camera source."""
import argparse
from functools import cache
import math
import os
import re
import shutil
import time

import cv2
import numpy as np

import camera
from recognize import AnnotatedPublisher
from skywatch_config import RUNTIME
from stream_tools import write_json

RADAR_PORT = 18555
RADAR_STATUS = RUNTIME / "radar-stream.json"
WIDTH, HEIGHT, FPS = 640, 480, 15
CENTER, RADIUS = (320, 260), 170
MARKERS = ((38, 35), (72, 122), (143, 251))


@cache
def radar_background():
    frame = np.full((HEIGHT, WIDTH, 3), (28, 17, 9), dtype=np.uint8)
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(frame, "SIMULATED RADAR", (22, 34), font, .8, (116, 199, 247), 2, cv2.LINE_AA)
    cv2.putText(frame, "Synthetic demonstration", (23, 58), font, .5, (206, 192, 171), 1, cv2.LINE_AA)
    for ring in range(1, 5):
        cv2.circle(frame, CENTER, round(RADIUS * ring / 4), (106, 89, 53), 1, cv2.LINE_AA)
    for heading in range(0, 360, 45):
        cv2.line(frame, CENTER, polar(RADIUS, heading), (106, 89, 53), 1, cv2.LINE_AA)
        x, y = polar(RADIUS + 16, heading)
        cv2.putText(frame, str(heading), (x-9, y+4), font, .4, (206, 192, 171), 1, cv2.LINE_AA)
    return frame


def radar_frame(elapsed):
    frame = radar_background().copy()
    angle = elapsed % 5.4 * (360 / 5.4)
    for segment in range(22, 0, -1):
        brightness = (23 - segment) / 22
        color = (round(28+100*brightness), round(17+150*brightness), round(9+48*brightness))
        start = angle - 90 - segment * 2
        cv2.ellipse(frame, CENTER, (RADIUS, RADIUS), 0, start, start+2, color, -1, cv2.LINE_AA)
    for distance, heading in MARKERS:
        cv2.circle(frame, polar(RADIUS * distance / 200, heading), 4, (116, 199, 247), -1, cv2.LINE_AA)
    return frame


def polar(radius, heading):
    angle = math.radians(heading - 90)
    return round(CENTER[0] + radius * math.cos(angle)), round(CENTER[1] + radius * math.sin(angle))


def validate_path(path):
    if (not re.fullmatch(r"factory\.io/[^/\s]+/[A-Za-z0-9_-]+", path)
            or path.casefold() == camera.STREAM_PATH.casefold()
            or path.rsplit("/", 1)[1].casefold() == "esp32_ultrasonic"):
        raise ValueError("Use the separate Factory-AIoT Live Camera topic created for SIMULATED RADAR")
    return path


def publish(path):
    ffmpeg, cloudflared = shutil.which("ffmpeg"), shutil.which("cloudflared")
    username = os.environ.get("SKYWATCH_RTSP_USERNAME", "Kaine")
    password = os.environ.pop("SKYWATCH_RTSP_PASSWORD", "")
    if not all((ffmpeg, cloudflared, username, password)):
        raise SystemExit("Radar RTSP requires FFmpeg, cloudflared, and an authorized publishing credential")
    sender = AnnotatedPublisher(ffmpeg, cloudflared, username, password, FPS,
                                port=RADAR_PORT, path=path, size=f"{WIDTH}x{HEIGHT}")
    started = time.monotonic()
    frame_slot = 0
    report_at = 0
    try:
        while True:
            time.sleep(max(0, started + frame_slot / FPS - time.monotonic()))
            now = time.monotonic()
            state = sender.state
            if state.writer:
                state.writer.submit(radar_frame(now - started))
            if now >= report_at:
                progress = state.progress
                write_json(RADAR_STATUS, {
                    "updated": time.time(),
                    "path": path,
                    "publishing": bool(progress and progress.first_frame_at is not None),
                    "error": state.error,
                    "last_disconnect": state.last_disconnect,
                    "reconnects": state.reconnects,
                    "encoder": progress.fields if progress else {},
                    "encoder_pid": state.encoder_pid,
                    "tunnel_pid": state.tunnel_pid,
                    "queue_drops": state.writer.dropped if state.writer else 0,
                })
                report_at = now + 1
            # Stay on the 15 FPS clock and skip missed slots after a stall.
            frame_slot = max(frame_slot + 1, math.floor((now - started) * FPS) + 1)
    except KeyboardInterrupt:
        pass
    finally:
        sender.close()
        RADAR_STATUS.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path")
    try:
        publish(validate_path(parser.parse_args().path))
    except ValueError as error:
        parser.error(str(error))
