from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vision import DroneDetector, model_input_size  # noqa: E402


def input_size(path: Path) -> int:
    return model_input_size(path)


def sample_frames(clip: Path, count: int) -> list[np.ndarray]:
    capture = cv2.VideoCapture(str(clip))
    total = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    frames = []
    if total <= 0:
        while len(frames) < count:
            ok, frame = capture.read()
            if not ok:
                break
            frames.append(frame)
        capture.release()
        return frames
    indices = np.linspace(0, total - 1, min(count, total)).astype(int)
    for index in indices:
        capture.set(cv2.CAP_PROP_POS_FRAMES, int(index))
        ok, frame = capture.read()
        if ok:
            frames.append(frame)
    capture.release()
    return frames


def run(model_path: Path, clips: list[Path], per_clip: int, tiles: int = 0) -> dict:
    detector = DroneDetector(model_path, size=input_size(model_path), tiles=tiles)
    result = {'model': str(model_path), 'tiles': tiles, 'clips': {}}
    for clip in clips:
        frames = sample_frames(clip, per_clip)
        durations = []
        confidences = []
        counts = []
        hits = 0
        for frame in frames:
            started = time.perf_counter()
            detections = detector.detect(frame)
            durations.append(time.perf_counter() - started)
            counts.append(len(detections))
            if detections:
                hits += 1
                confidences.append(max(d.confidence for d in detections))
        result['clips'][clip.name] = {
            'frames': len(frames),
            'frames_with_detection': hits,
            'detection_rate': round(hits / len(frames), 4) if frames else 0.0,
            'mean_confidence_when_detected': round(float(np.mean(confidences)), 4) if confidences else None,
            'mean_detections_per_frame': round(float(np.mean(counts)), 3) if counts else None,
            'mean_inference_ms': round(1000 * float(np.mean(durations)), 2) if durations else None,
            'input_size': input_size(model_path),
            'tiles': tiles,
        }
        print(f'{model_path.name} tiles={tiles} {clip.name}: {hits}/{len(frames)} frames')
    return result


def main() -> None:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description='Compare detector ONNX files on drone video clips.')
    parser.add_argument('--models', nargs='+', type=Path, required=True)
    parser.add_argument('--clips', nargs='+', type=Path, default=sorted((here / 'clips').glob('*.mp4')))
    parser.add_argument('--frames', type=int, default=60, help='frames sampled per clip')
    parser.add_argument('--tiles', type=int, default=0, help='0 = whole frame, 2/3 = sliced inference grid')
    parser.add_argument('--out', type=Path, default=here / 'runs' / 'clip_benchmark.json')
    args = parser.parse_args()

    clips = [clip for clip in args.clips if clip.exists()]
    if not clips:
        raise SystemExit('no clips found')

    results = [run(model, clips, args.frames, args.tiles) for model in args.models]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2), encoding='utf-8')
    print(f'saved {args.out}')


if __name__ == '__main__':
    main()
