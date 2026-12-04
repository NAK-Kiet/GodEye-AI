from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description='Validate a drone detector and save metrics as JSON.')
    parser.add_argument('--model', required=True, type=Path)
    parser.add_argument('--data', required=True, type=Path)
    parser.add_argument('--split', default='test')
    parser.add_argument('--imgsz', type=int, default=0)
    parser.add_argument('--batch', type=int, default=8)
    parser.add_argument('--device', default='0')
    parser.add_argument('--conf', type=float, default=0.001)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--out', type=Path, default=None)
    args = parser.parse_args()

    from ultralytics import YOLO

    options = {
        'data': str(args.data),
        'split': args.split,
        'batch': args.batch,
        'device': args.device,
        'conf': args.conf,
        'workers': args.workers,
        'plots': False,
        'verbose': True,
    }
    imgsz = args.imgsz
    if not imgsz:
        match = re.search(r'(\d{3})', args.model.stem)
        if match:
            imgsz = int(match.group(1))
    if imgsz:
        options['imgsz'] = imgsz

    metrics = YOLO(str(args.model)).val(**options)
    values = {key: float(value) for key, value in metrics.results_dict.items()}
    result = {
        'model': str(args.model),
        'data': str(args.data),
        'split': args.split,
        'metrics': values,
    }
    out = args.out or Path(__file__).resolve().parent / 'runs' / f'{args.model.stem}-{args.split}.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2), encoding='utf-8')
    for key, value in values.items():
        print(f'{key}: {value:.4f}')
    print(f'saved {out}')


if __name__ == '__main__':
    main()
