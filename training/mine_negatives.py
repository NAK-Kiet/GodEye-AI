from __future__ import annotations

"""Mine hard negatives with the current detector.

Runs a model over ordinary image folders and copies every image that still fires a box into
an output folder with an empty label file. Retraining on those images teaches the one-class
drone model to reject exactly the scenes it currently gets wrong.
"""

import argparse
import shutil
from pathlib import Path

IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.bmp', '.webp'}


def main() -> None:
    parser = argparse.ArgumentParser(description='Collect detector false positives as hard negatives.')
    parser.add_argument('--model', required=True)
    parser.add_argument('--images', nargs='+', required=True, help='Image files or folders.')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--imgsz', type=int, default=640)
    parser.add_argument('--conf', type=float, default=.25, help='Keep images with any box at or above this.')
    parser.add_argument('--limit', type=int, default=0, help='Maximum images to scan (0 = all).')
    parser.add_argument('--max', type=int, default=3000, help='Maximum negatives to save.')
    parser.add_argument('--batch', type=int, default=16)
    parser.add_argument('--device', default='0')
    args = parser.parse_args()

    pool: list[Path] = []
    for entry in args.images:
        path = Path(entry)
        if path.is_file():
            pool.append(path)
        elif path.is_dir():
            pool.extend(sorted(p for p in path.rglob('*') if p.suffix.lower() in IMAGE_EXTS))
    if args.limit:
        pool = pool[:args.limit]
    if not pool:
        raise SystemExit('no images to scan')
    args.out.mkdir(parents=True, exist_ok=True)

    from ultralytics import YOLO

    model = YOLO(args.model)
    saved = scanned = 0
    for result in model.predict(
            source=[str(p) for p in pool], imgsz=args.imgsz, conf=args.conf, device=args.device,
            batch=args.batch, verbose=False, stream=True):
        scanned += 1
        boxes = result.boxes
        if boxes is None or not len(boxes):
            continue
        source = Path(result.path)
        target = args.out / f'mined-{saved:05d}-{source.stem[:24]}{source.suffix.lower()}'
        shutil.copy2(source, target)
        (args.out / f'{target.stem}.txt').write_text('', encoding='utf-8')
        saved += 1
        if saved >= args.max:
            break
    print(f'scanned={scanned} hard_negatives={saved} out={args.out}')


if __name__ == '__main__':
    main()
