"""Exercise the annotated FFmpeg sender against a local FFmpeg RTSP receiver."""
import argparse
from pathlib import Path
import shutil
import socket
import subprocess
import time
from unittest.mock import patch

import cv2

import camera
from recognize import HEIGHT, WIDTH, start_encoder
from skywatch_config import ROOT
from vision import DroneDetector, annotate


def main(fixture):
    ffmpeg = shutil.which("ffmpeg")
    image = cv2.imread(str(fixture))
    if not ffmpeg or image is None:
        raise SystemExit("FFmpeg and a readable controlled image are required")
    cv2.setNumThreads(2)
    model = DroneDetector(ROOT / "models/drone-yolo11n-480.onnx")
    frame = cv2.resize(image, (WIDTH, HEIGHT))
    objects = model.detect(frame)
    annotated = annotate(frame.copy(), objects, 30).tobytes()
    assert annotated != frame.tobytes()
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]

    receiver = subprocess.Popen([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-nostats",
        "-progress", "pipe:1", "-rtsp_flags", "listen", "-listen_timeout", "10",
        "-rtsp_transport", "tcp", "-i", f"rtsp://127.0.0.1:{port}/{camera.STREAM_PATH}",
        "-map", "0:v:0", "-frames:v", "60", "-f", "null", "-",
    ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    sender = reader = None
    try:
        time.sleep(1)
        with patch.object(camera, "LOCAL_PORT", port):
            sender, progress, reader = start_encoder(ffmpeg, "local_test", "local_test")
        for i in range(120):
            if receiver.poll() is not None:
                break
            try:
                sender.stdin.write(annotated)
            except BrokenPipeError:
                break
            time.sleep(1/30)
        output, errors = receiver.communicate(timeout=10)
        assert receiver.returncode == 0 and "frame=60" in output, errors or output
        assert progress.first_frame_at is not None
        print(f"Local RTSP receiver decoded 60 annotated frames. Detected classes: "
              f"{', '.join(item.label for item in objects) or 'none'}")
    finally:
        camera.stop_process(sender)
        camera.stop_process(receiver)
        if sender:
            try:
                sender.stdin.close()
            except OSError:
                pass
        if reader:
            reader.join(2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    main(parser.parse_args().fixture)
