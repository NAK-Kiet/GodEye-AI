from __future__ import annotations

import argparse
import os
import random
import shutil
from pathlib import Path

IMAGE_SUFFIXES = {'.jpg', '.jpeg', '.png', '.bmp', '.webp'}


def collect(root: Path) -> list[tuple[Path, Path | None]]:
    images_root = root / 'images'
    pairs = []
    if not images_root.exists():
        return pairs
    for image in sorted(images_root.rglob('*')):
        if image.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        relative = image.relative_to(images_root)
        label = root / 'labels' / relative.with_suffix('.txt')
        pairs.append((image, label if label.exists() else None))
    return pairs


def link_or_copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        return
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def main() -> None:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description='Combine YOLO dataset roots and create a fresh split.')
    parser.add_argument('--roots', nargs='+', type=Path, default=[here / 'data'])
    parser.add_argument('--out', type=Path, default=here / 'data_split')
    parser.add_argument('--val', type=float, default=0.15)
    parser.add_argument('--test', type=float, default=0.15)
    parser.add_argument('--seed', type=int, default=0)
    args = parser.parse_args()

    pairs: list[tuple[Path, Path | None]] = []
    for root in args.roots:
        found = collect(root)
        print(f'{root}: {len(found)} labelled images')
        pairs.extend(found)

    if not pairs:
        raise SystemExit('no images found')

    random.Random(args.seed).shuffle(pairs)
    total = len(pairs)
    test_count = int(total * args.test)
    val_count = int(total * args.val)
    bounds = {
        'test': pairs[:test_count],
        'val': pairs[test_count:test_count + val_count],
        'train': pairs[test_count + val_count:],
    }

    for split, items in bounds.items():
        for index, (image, label) in enumerate(items):
            target = args.out / 'images' / split / f'{split}-{index:06d}{image.suffix.lower()}'
            link_or_copy(image, target)
            if label is not None:
                link_or_copy(label, args.out / 'labels' / split / f'{split}-{index:06d}.txt')
        print(f'{split}: {len(items)} images')

    lines = [f'path: {args.out.resolve().as_posix()}', 'train: images/train', 'val: images/val',
             'test: images/test', 'names:', '  0: drone']
    (args.out / 'data.yaml').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'wrote {args.out / "data.yaml"}')


if __name__ == '__main__':
    main()
