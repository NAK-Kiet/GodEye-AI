from __future__ import annotations

"""Build a curated YOLO dataset from the merged drone splits plus public negatives.

Positives (drone images) are hard-linked from one or more YOLO roots so they cost no extra
disk space. Negatives are ordinary images with an empty label file, so the one-class model
sees people, faces, animals and everyday scenes as "not a drone".
"""

import argparse
import hashlib
import os
import random
import shutil
from pathlib import Path

IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.bmp', '.webp'}


def link_or_copy(src: Path, dst: Path, force_copy: bool) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        return
    if not force_copy:
        try:
            os.link(src, dst)
            return
        except OSError:
            pass
    shutil.copy2(src, dst)


def collect_pairs(images_dir: Path, labels_dir: Path) -> list[tuple[Path, Path]]:
    pairs: list[tuple[Path, Path]] = []
    if not images_dir.is_dir():
        return pairs
    for image in sorted(images_dir.iterdir()):
        if image.suffix.lower() not in IMAGE_EXTS:
            continue
        label = labels_dir / f'{image.stem}.txt'
        if label.is_file():
            pairs.append((image, label))
    return pairs


def collect_images(directories: list[str]) -> list[Path]:
    images: list[Path] = []
    for directory in directories:
        root = Path(directory)
        if root.is_file():
            images.append(root)
            continue
        if not root.is_dir():
            continue
        for path in sorted(root.rglob('*')):
            if path.suffix.lower() in IMAGE_EXTS:
                images.append(path)
    return images


def main() -> None:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description='Build a curated one-class drone dataset.')
    parser.add_argument('--source', type=Path, default=here / 'data')
    parser.add_argument('--out', type=Path, default=here / 'data_curated')
    parser.add_argument('--train-cap', type=int, default=40000)
    parser.add_argument('--val-cap', type=int, default=5000)
    parser.add_argument('--test-cap', type=int, default=0, help='0 keeps every test image.')
    parser.add_argument('--negatives', nargs='*', default=[])
    parser.add_argument('--priority-negatives', nargs='*', default=[],
                        help='Hard negatives that are always included first (e.g. mined false positives).')
    parser.add_argument('--extra-negatives', nargs='*', default=[],
                        help='Confuser negatives (birds, aircraft, kites) always kept in both splits.')
    parser.add_argument('--neg-train', type=int, default=3000)
    parser.add_argument('--neg-val', type=int, default=600)
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--copy', action='store_true', help='Copy instead of hard-linking.')
    args = parser.parse_args()

    rng = random.Random(args.seed)
    source = args.source.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)

    def stage(split: str, cap: int) -> int:
        pairs = collect_pairs(source / 'images' / split, source / 'labels' / split)
        if not pairs:
            print(f'{split}: no labelled images found')
            return 0
        if cap and len(pairs) > cap:
            pairs = rng.sample(pairs, cap)
        for image, label in pairs:
            link_or_copy(image, out / 'images' / split / image.name, args.copy)
            link_or_copy(label, out / 'labels' / split / f'{image.stem}.txt', args.copy)
        print(f'{split}: {len(pairs)} drone images')
        return len(pairs)

    counts = {split: stage(split, cap) for split, cap in (
        ('train', args.train_cap), ('val', args.val_cap), ('test', args.test_cap))}
    for split in ('train', 'val', 'test'):
        (out / 'images' / split).mkdir(parents=True, exist_ok=True)
        (out / 'labels' / split).mkdir(parents=True, exist_ok=True)

    priority = collect_images(args.priority_negatives)
    rng.shuffle(priority)
    extra = collect_images(args.extra_negatives)
    rng.shuffle(extra)
    split_at = int(len(extra)*.9)
    extras = {'train': extra[:split_at], 'val': extra[split_at:]}
    extra_paths = {image.resolve() for image in extra}
    priority = [image for image in priority if image.resolve() not in extra_paths]
    priority_paths = {image.resolve() for image in priority}
    negatives = [image for image in collect_images(args.negatives)
                 if image.resolve() not in priority_paths
                 and image.resolve() not in extra_paths]
    rng.shuffle(negatives)
    added = {'train': 0, 'val': 0}
    used_negatives = 0
    for split, want in (('train', args.neg_train), ('val', args.neg_val)):
        if not want:
            continue
        selected_extra = extras[split][:want]
        remaining = max(0, want-len(selected_extra))
        if split == 'train':
            selected = priority[:remaining]
            selected += negatives[used_negatives:used_negatives+max(0, remaining-len(selected))]
            used_negatives += max(0, remaining-len(priority))
        else:
            selected = negatives[used_negatives:used_negatives+remaining]
            used_negatives += len(selected)
        for index, image in enumerate(selected_extra):
            digest = hashlib.sha1(str(image).encode('utf-8')).hexdigest()[:12]
            name = f'extra-{split}-{index:05d}-{digest}{image.suffix.lower()}'
            link_or_copy(image, out / 'images' / split / name, args.copy)
            (out / 'labels' / split / f'{Path(name).stem}.txt').write_text('', encoding='utf-8')
            added[split] += 1
        for index, image in enumerate(selected):
            digest = hashlib.sha1(str(image).encode('utf-8')).hexdigest()[:12]
            name = f'neg-{split}-{index:05d}-{digest}{image.suffix.lower()}'
            link_or_copy(image, out / 'images' / split / name, args.copy)
            (out / 'labels' / split / f'{Path(name).stem}.txt').write_text('', encoding='utf-8')
            added[split] += 1
        print(f'{split}: {added[split]} negative images '
              f'({len(selected_extra)} confusers, {len(selected)} sampled)')

    yaml = (
        f'path: {out.as_posix()}\n'
        'train: images/train\n'
        'val: images/val\n'
        'test: images/test\n'
        'names:\n'
        '  0: drone\n'
    )
    (out / 'data.yaml').write_text(yaml, encoding='utf-8')
    print(f'wrote {out / "data.yaml"}')
    print(f'train={counts["train"] + added["train"]} val={counts["val"] + added["val"]} '
          f'test={counts["test"]}')


if __name__ == '__main__':
    main()
