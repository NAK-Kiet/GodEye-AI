from __future__ import annotations

"""Mine hard negatives with the deployed drone detector.

Runs the same OpenCV/ONNX detector used live over ordinary image folders and saves every
region that still fires a box as an empty-label image. Two kinds of negatives are produced:

* the full source image, so the model learns the scene is not a drone; and
* a cropped, magnified patch around the false box, which matches the zoomed view produced
  by tiled inference and motion-gated ROI zoom.

Retraining on these images teaches the one-class model to reject exactly the scenes and
zoom crops it currently gets wrong.
"""

import argparse
import hashlib
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vision import DroneDetector, grow_box, model_input_size  # noqa: E402

IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.bmp', '.webp'}


def average_hash(image: np.ndarray) -> int:
    small = cv2.resize(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (8, 8))
    bits = (small > small.mean()).reshape(-1)
    return int.from_bytes(np.packbits(bits, bitorder='little').tobytes(), 'little')


def save_negative(image: np.ndarray, out: Path, index: int, seen: set[int], tag: str) -> bool:
    digest = average_hash(image)
    if digest in seen:
        return False
    seen.add(digest)
    target = out / f'mined-{index:05d}-{tag}-{hashlib.sha1(digest.to_bytes(8, "little")).hexdigest()[:10]}.jpg'
    cv2.imwrite(str(target), image, [cv2.IMWRITE_JPEG_QUALITY, 92])
    target.with_suffix('.txt').write_text('', encoding='utf-8')
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description='Collect detector false positives as hard negatives.')
    parser.add_argument('--model', required=True)
    parser.add_argument('--images', nargs='+', required=True, help='Image files or folders.')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--imgsz', type=int, default=0, help='0 = infer from the model filename.')
    parser.add_argument('--tiles', type=int, default=2, help='Sliced inference grid (2 = 2x2).')
    parser.add_argument('--conf', type=float, default=.25, help='Keep images with any box at or above this.')
    parser.add_argument('--limit', type=int, default=0, help='Maximum images to scan (0 = all).')
    parser.add_argument('--max', type=int, default=4000, help='Maximum negatives to save.')
    parser.add_argument('--max-crops', type=int, default=2, help='Crops saved per firing image.')
    parser.add_argument('--margin', type=float, default=1.0, help='Crop margin as a fraction of box size.')
    parser.add_argument('--min-crop', type=int, default=96, help='Minimum crop side in pixels.')
    parser.add_argument('--no-full', action='store_true', help='Save only zoom crops, not full images.')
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

    size = args.imgsz or model_input_size(args.model)
    detector = DroneDetector(args.model, size=size, tiles=args.tiles)
    seen: set[int] = set()
    saved = scanned = 0
    for path in pool:
        frame = cv2.imread(str(path))
        if frame is None:
            continue
        scanned += 1
        detections = [item for item in detector.detect(frame) if item.confidence >= args.conf]
        if not detections:
            continue
        if not args.no_full and save_negative(frame, args.out, saved, seen, 'full'):
            saved += 1
        for detection in sorted(detections, key=lambda item: item.confidence, reverse=True)[:args.max_crops]:
            height, width = frame.shape[:2]
            crop = grow_box(detection.box, 1+2*args.margin, width, height)
            x, y, box_width, box_height = (int(round(value)) for value in crop)
            if box_width < args.min_crop or box_height < args.min_crop:
                continue
            if save_negative(frame[y:y+box_height, x:x+box_width], args.out, saved, seen, 'crop'):
                saved += 1
        if saved >= args.max:
            break
    print(f'scanned={scanned} hard_negatives={saved} tiles={args.tiles} out={args.out}')


if __name__ == '__main__':
    main()
