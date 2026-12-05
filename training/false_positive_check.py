from __future__ import annotations

"""Measure false positives on non-drone images.

Runs the exported ONNX detector over a folder of ordinary images (people, faces, animals,
rooms) and reports how often it fires. A strict drone-only model should fire rarely, and
almost never above the live static-lock threshold.
"""

import argparse
import re
from pathlib import Path

IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.bmp', '.webp'}


def input_size(model: Path) -> int:
    match = re.search(r'(\d{3})', model.stem)
    return int(match.group(1)) if match else 640


def main() -> None:
    parser = argparse.ArgumentParser(description='Count false positives on non-drone images.')
    parser.add_argument('--model', required=True, type=Path)
    parser.add_argument('--images', required=True, type=Path)
    parser.add_argument('--limit', type=int, default=0)
    parser.add_argument('--conf', type=float, default=0.15)
    parser.add_argument('--high', type=float, default=0.50)
    parser.add_argument('--batch', type=int, default=16)
    parser.add_argument('--device', default='0')
    parser.add_argument('--out', type=Path, default=None)
    args = parser.parse_args()

    from ultralytics import YOLO

    images = sorted(p for p in args.images.rglob('*') if p.suffix.lower() in IMAGE_EXTS)
    if args.limit:
        images = images[:args.limit]
    if not images:
        raise SystemExit(f'no images under {args.images}')

    model = YOLO(str(args.model))
    any_conf = any_high = total = 0
    worst: list[tuple[float, str]] = []
    for result in model.predict(
            source=[str(p) for p in images], imgsz=input_size(args.model), conf=args.conf,
            device=args.device, batch=args.batch, verbose=False, stream=True):
        boxes = result.boxes
        count = 0 if boxes is None else len(boxes)
        total += count
        if count:
            any_conf += 1
            confidences = boxes.conf.tolist()
            if max(confidences) >= args.high:
                any_high += 1
            worst.append((max(confidences), Path(result.path).name))

    n = len(images)
    worst.sort(reverse=True)
    print(f'model   {args.model}')
    print(f'images  {n}')
    print(f'fires >= {args.conf:.2f}: {any_conf} ({100 * any_conf / n:.2f}%)')
    print(f'fires >= {args.high:.2f}: {any_high} ({100 * any_high / n:.2f}%)')
    print(f'boxes >= {args.conf:.2f}: {total} ({total / n:.3f} per image)')
    print('worst:')
    for confidence, name in worst[:10]:
        print(f'  {confidence:.3f}  {name}')

    if args.out:
        import json
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({
            'model': str(args.model), 'images': n, 'conf': args.conf, 'high': args.high,
            'images_fired': any_conf, 'images_fired_high': any_high, 'boxes': total,
            'worst': [{'confidence': c, 'image': name} for c, name in worst[:50]],
        }, indent=2), encoding='utf-8')
        print(f'saved {args.out}')


if __name__ == '__main__':
    main()
