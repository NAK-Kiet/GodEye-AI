from __future__ import annotations

"""Collect COCO confuser images (birds, aircraft, kites, frisbees) as empty-label negatives.

The drone detector's most damaging false positives are not random scenes: they are small
flying or thrown objects that share a silhouette with a quadcopter. Feeding those classes to
the trainer as explicit negatives ("this is an image with no drone") teaches the model the
difference directly. Full images and padded crops of the object are both written, because
crops imitate the close-up view produced by the ROI zoom stage.

Only COCO val2017 images are used, matching the images already downloaded for the false
positive benchmark, so this step costs no extra image bandwidth.
"""

import argparse
import io
import json
import zipfile
from pathlib import Path

import cv2

CATEGORIES = {'bird': 16, 'airplane': 5, 'kite': 38, 'frisbee': 34}


def read_instances(annotations: Path, archive: zipfile.ZipFile | None) -> dict:
    if annotations.is_dir():
        candidates = sorted(annotations.glob('instances_val2017.json'))
        if not candidates:
            raise SystemExit(f'instances_val2017.json not found in {annotations}')
        return json.loads(candidates[0].read_text(encoding='utf-8'))
    if archive is None:
        raise SystemExit(f'Annotation zip not found: {annotations}')
    with archive.open('annotations/instances_val2017.json') as handle:
        return json.load(io.TextIOWrapper(handle, encoding='utf-8'))


def crop(frame, box, padding=.45):
    height, width = frame.shape[:2]
    x, y, box_width, box_height = box
    pad_x, pad_y = box_width*padding, box_height*padding
    left = int(max(0, x-pad_x))
    top = int(max(0, y-pad_y))
    right = int(min(width, x+box_width+pad_x))
    bottom = int(min(height, y+box_height+pad_y))
    if right-left < 16 or bottom-top < 16:
        return None
    return frame[top:bottom, left:right]


def main() -> None:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description='Collect COCO confuser negatives.')
    parser.add_argument('--annotations', type=Path,
                        default=here / 'negatives' / 'annotations_trainval2017.zip')
    parser.add_argument('--images', type=Path, default=here / 'negatives' / 'val2017')
    parser.add_argument('--out', type=Path, default=here / 'confusers')
    parser.add_argument('--per-category', type=int, default=350,
                        help='Maximum full images copied per confuser class.')
    parser.add_argument('--crops-per-category', type=int, default=450,
                        help='Maximum annotated crops written per confuser class.')
    parser.add_argument('--min-area', type=float, default=24**2,
                        help='Skip boxes smaller than this many pixels.')
    parser.add_argument('--limit-per-image', type=int, default=3,
                        help='Crops taken from a single image per category.')
    args = parser.parse_args()

    images_dir = args.images.resolve()
    if not images_dir.is_dir():
        raise SystemExit(f'COCO images directory not found: {images_dir}')
    archive = None
    if args.annotations.suffix.lower() == '.zip':
        if not args.annotations.is_file():
            raise SystemExit(f'Annotation zip not found: {args.annotations}')
        archive = zipfile.ZipFile(args.annotations)
    data = read_instances(args.annotations, archive)
    files = {item['id']: item['file_name'] for item in data['images']}
    wanted = {value: name for name, value in CATEGORIES.items()}
    per_image: dict[tuple[str, int], int] = {}
    full_images: dict[str, list[Path]] = {name: [] for name in CATEGORIES}
    crops: dict[str, list[tuple[int, tuple]]] = {name: [] for name in CATEGORIES}
    for annotation in data['annotations']:
        name = wanted.get(annotation['category_id'])
        if name is None or annotation.get('iscrowd'):
            continue
        image_id = annotation['image_id']
        key = (name, image_id)
        count = per_image.get(key, 0)
        if count >= args.limit_per_image:
            continue
        x, y, width, height = annotation['bbox']
        if width*height < args.min_area or width < 4 or height < 4:
            continue
        per_image[key] = count+1
        file_name = files.get(image_id)
        if file_name is None:
            continue
        source = images_dir / file_name
        if not source.is_file():
            continue
        if len(full_images[name]) < args.per_category and source not in full_images[name]:
            full_images[name].append(source)
        if len(crops[name]) < args.crops_per_category:
            crops[name].append((image_id, (x, y, width, height)))

    args.out.mkdir(parents=True, exist_ok=True)
    copied = 0
    written = 0
    for name, sources in full_images.items():
        for index, source in enumerate(sources):
            target = args.out / f'{name}-scene-{index:04d}-{source.stem}{source.suffix.lower()}'
            if not target.exists():
                target.write_bytes(source.read_bytes())
                copied += 1
    for name, entries in crops.items():
        cache: dict[int, object] = {}
        for index, (image_id, box) in enumerate(entries):
            if image_id not in cache:
                file_name = files[image_id]
                frame = cv2.imread(str(images_dir / file_name))
                cache[image_id] = frame
            frame = cache[image_id]
            if frame is None:
                continue
            patch = crop(frame, box)
            if patch is None:
                continue
            target = args.out / f'{name}-crop-{index:04d}-{image_id}.jpg'
            if not target.exists():
                cv2.imwrite(str(target), patch, [cv2.IMWRITE_JPEG_QUALITY, 92])
                written += 1
    print(f'confusers: {copied} scenes, {written} crops in {args.out}')
    for name in CATEGORIES:
        print(f'  {name}: {len(full_images[name])} scenes, {len(crops[name])} crops')
    if archive is not None:
        archive.close()


if __name__ == '__main__':
    main()
