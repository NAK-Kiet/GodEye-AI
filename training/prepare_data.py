from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
from pathlib import Path

IMAGE_SUFFIXES = {'.jpg', '.jpeg', '.png', '.bmp', '.webp'}
SPLITS = ('train', 'val', 'test')
ARCHIVES = ('train.tar', 'val.tar', 'test.tar')


def extract(archive: Path, dest: Path) -> None:
    marker = dest / f'.{archive.name}.extracted'
    if marker.exists():
        print(f'skip extract {archive.name}')
        return
    dest.mkdir(parents=True, exist_ok=True)
    print(f'extract {archive.name}')
    tar = 'tar.exe' if os.name == 'nt' else 'tar'
    subprocess.run([tar, '-xf', str(archive), '-C', str(dest)], check=True)
    marker.write_text('ok', encoding='utf-8')


def images_in(directory: Path) -> list[Path]:
    if not directory.exists():
        return []
    return sorted(p for p in directory.rglob('*') if p.suffix.lower() in IMAGE_SUFFIXES)


def validate(root: Path) -> dict:
    report = {}
    for split in SPLITS:
        images = images_in(root / 'images' / split)
        label_dir = root / 'labels' / split
        labels = sorted(label_dir.rglob('*.txt')) if label_dir.exists() else []
        invalid, empty, boxes = [], 0, 0
        for label in labels:
            text = label.read_text(encoding='utf-8', errors='replace').strip()
            if not text:
                empty += 1
                continue
            broken = False
            for line in text.splitlines():
                parts = line.split()
                if len(parts) < 5:
                    invalid.append((str(label), f'{len(parts)} fields'))
                    broken = True
                    break
                try:
                    cls = int(float(parts[0]))
                    values = [float(v) for v in parts[1:5]]
                except ValueError:
                    invalid.append((str(label), 'non-numeric'))
                    broken = True
                    break
                if cls != 0 or any(v < 0 or v > 1 for v in values):
                    invalid.append((str(label), line[:60]))
                    broken = True
                    break
                boxes += 1
            if broken:
                continue
        report[split] = {
            'images': len(images),
            'labels': len(labels),
            'boxes': boxes,
            'empty_labels': empty,
            'invalid': len(invalid),
            'invalid_examples': invalid[:5],
            'images_without_label': max(0, len(images) - len(labels)),
        }
    return report


def link_or_copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        return
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def build_subset(root: Path, out: Path, limit: int, seed: int) -> None:
    rng = random.Random(seed)
    for split in SPLITS:
        images = images_in(root / 'images' / split)
        if limit and len(images) > limit:
            images = rng.sample(images, limit)
        for image in images:
            relative = image.relative_to(root / 'images')
            link_or_copy(image, out / 'images' / relative)
            label = root / 'labels' / relative.with_suffix('.txt')
            if label.exists():
                link_or_copy(label, out / 'labels' / relative.with_suffix('.txt'))
        print(f'{split}: {len(images)} images')


def write_yaml(root: Path, target: Path) -> None:
    lines = [f'path: {root.resolve().as_posix()}']
    lines += [f'{split}: images/{split}' for split in SPLITS]
    lines += ['names:', '  0: drone']
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'wrote {target}')


def main() -> None:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description='Extract, validate, and configure the drone dataset.')
    parser.add_argument('--download-dir', type=Path, default=here / 'data_download')
    parser.add_argument('--data-dir', type=Path, default=here / 'data')
    parser.add_argument('--no-extract', action='store_true')
    parser.add_argument('--subset', type=int, default=0, help='sample this many images per split')
    parser.add_argument('--subset-dir', type=Path, default=here / 'data_subset')
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--report', type=Path, default=here / 'dataset_report.json')
    args = parser.parse_args()

    if not args.no_extract:
        for name in ARCHIVES:
            archive = args.download_dir / name
            if archive.exists():
                extract(archive, args.data_dir)

    report = validate(args.data_dir)
    print(json.dumps(report, indent=2))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding='utf-8')
    write_yaml(args.data_dir, args.data_dir / 'data.yaml')

    if args.subset:
        build_subset(args.data_dir, args.subset_dir, args.subset, args.seed)
        write_yaml(args.subset_dir, args.subset_dir / 'data.yaml')


if __name__ == '__main__':
    main()
