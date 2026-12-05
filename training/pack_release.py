from __future__ import annotations

"""Package the curated training set into a release archive and split it for GitHub.

GitHub release assets are capped at 2 GB each, so the archive is split into parts that
can be uploaded and recombined with `cat part* > dataset.zip` (or `copy /b` on Windows).
"""

import argparse
import shutil
import zipfile
from pathlib import Path

PART_BYTES = 1_800_000_000  # stay under GitHub's 2 GB per-asset limit


def build_zip(source: Path, archive: Path) -> None:
    images = sorted(p for p in source.rglob('*') if p.is_file())
    print(f'zipping {len(images)} files from {source}', flush=True)
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
        for index, path in enumerate(images, 1):
            zf.write(path, source.name / path.relative_to(source))
            if index % 2000 == 0:
                print(f'  {index}/{len(images)}', flush=True)
    print(f'wrote {archive} ({archive.stat().st_size / 1e9:.2f} GB)', flush=True)


def split_file(archive: Path, out_dir: Path) -> list[Path]:
    parts: list[Path] = []
    with archive.open('rb') as src:
        index = 0
        while True:
            chunk = src.read(PART_BYTES)
            if not chunk:
                break
            suffix = chr(ord('a') + index) if index < 26 else str(index)
            part = out_dir / f'{archive.name}.part{suffix}'
            part.write_bytes(chunk)
            parts.append(part)
            print(f'wrote {part} ({part.stat().st_size / 1e9:.2f} GB)', flush=True)
            index += 1
    return parts


def main() -> None:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description='Package the curated dataset for a GitHub release.')
    default_source = here / 'data_curated_full'
    if not default_source.is_dir():
        default_source = here / 'data_curated'
    parser.add_argument('--source', type=Path, default=default_source)
    parser.add_argument('--out', type=Path, default=here.parent / 'dist')
    parser.add_argument('--name', default='drone-dataset-v2.zip')
    parser.add_argument('--keep-zip', action='store_true')
    args = parser.parse_args()

    archive = args.out / args.name
    build_zip(args.source.resolve(), archive)
    parts = split_file(archive, args.out)
    if not args.keep_zip:
        archive.unlink(missing_ok=True)
    print('parts:')
    for part in parts:
        print(f'  {part}')


if __name__ == '__main__':
    main()
