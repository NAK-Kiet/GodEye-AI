from __future__ import annotations

"""Measure false positives on non-drone images.

Runs the exported ONNX detector over a folder of ordinary images (people, faces, animals,
rooms) and reports how often it fires. A strict drone-only model should fire rarely, and
almost never above the live static-lock threshold.
"""

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vision import DroneDetector, model_input_size  # noqa: E402

IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.bmp', '.webp'}


def main() -> None:
    parser = argparse.ArgumentParser(description='Count false positives on non-drone images.')
    parser.add_argument('--model', required=True, type=Path)
    parser.add_argument('--images', required=True, type=Path)
    parser.add_argument('--limit', type=int, default=0)
    parser.add_argument('--conf', type=float, default=0.15)
    parser.add_argument('--high', type=float, default=0.50)
    parser.add_argument('--tiles', type=int, default=0, help='0 = whole frame, 2/3 = sliced inference grid')
    parser.add_argument('--out', type=Path, default=None)
    args = parser.parse_args()

    images = sorted(p for p in args.images.rglob('*') if p.suffix.lower() in IMAGE_EXTS)
    if args.limit:
        images = images[:args.limit]
    if not images:
        raise SystemExit(f'no images under {args.images}')

    detector = DroneDetector(args.model, size=model_input_size(args.model), tiles=args.tiles)
    any_conf = any_high = total = scanned = 0
    worst: list[tuple[float, str]] = []
    for path in images:
        frame = cv2.imread(str(path))
        if frame is None:
            continue
        scanned += 1
        detections = [item for item in detector.detect(frame) if item.confidence >= args.conf]
        total += len(detections)
        if detections:
            any_conf += 1
            confidence = max(item.confidence for item in detections)
            if confidence >= args.high:
                any_high += 1
            worst.append((confidence, path.name))

    n = max(1, scanned)
    worst.sort(reverse=True)
    print(f'model   {args.model}')
    print(f'tiles   {args.tiles}')
    print(f'images  {scanned}')
    print(f'fires >= {args.conf:.2f}: {any_conf} ({100 * any_conf / n:.2f}%)')
    print(f'fires >= {args.high:.2f}: {any_high} ({100 * any_high / n:.2f}%)')
    print(f'boxes >= {args.conf:.2f}: {total} ({total / n:.3f} per image)')
    print('worst:')
    for confidence, name in worst[:10]:
        print(f'  {confidence:.3f}  {name}')

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({
            'model': str(args.model), 'tiles': args.tiles, 'images': scanned,
            'conf': args.conf, 'high': args.high,
            'images_fired': any_conf, 'images_fired_high': any_high, 'boxes': total,
            'worst': [{'confidence': c, 'image': name} for c, name in worst[:50]],
        }, indent=2), encoding='utf-8')
        print(f'saved {args.out}')


if __name__ == '__main__':
    main()
