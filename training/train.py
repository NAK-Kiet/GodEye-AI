from __future__ import annotations

import argparse
import hashlib
import shutil
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest().upper()


def main() -> None:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description='Fine-tune a one-class drone detector and export ONNX.')
    parser.add_argument('--model', type=Path, default=here / 'data_download' / 'drone-yolo11n-fresh-640.pt')
    parser.add_argument('--data', type=Path, default=here / 'data' / 'data.yaml')
    parser.add_argument('--imgsz', type=int, default=640)
    parser.add_argument('--epochs', type=int, default=30)
    parser.add_argument('--batch', type=int, default=8)
    parser.add_argument('--device', default='0')
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--patience', type=int, default=10)
    parser.add_argument('--lr0', type=float, default=0.01)
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--project', type=Path, default=here / 'runs')
    parser.add_argument('--name', default='drone-finetune')
    parser.add_argument('--export', action='store_true')
    parser.add_argument('--copy-to-models', action='store_true')
    args = parser.parse_args()

    from ultralytics import YOLO

    model = YOLO(str(args.model))
    model.train(
        data=str(args.data),
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        device=args.device,
        workers=args.workers,
        patience=args.patience,
        lr0=args.lr0,
        seed=args.seed,
        project=str(args.project),
        name=args.name,
        exist_ok=True,
    )

    trainer = model.trainer
    best = Path(trainer.best)
    print(f'best weights: {best}')

    if args.export and best.exists():
        exported = Path(YOLO(str(best)).export(format='onnx', imgsz=args.imgsz, opset=12, simplify=True))
        print(f'exported: {exported}')
        if args.copy_to_models:
            dest = Path(__file__).resolve().parent.parent / 'models' / f'drone-yolo11n-finetuned-{args.imgsz}.onnx'
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(exported, dest)
            print(f'copied to {dest}')
            print(f'SHA256 {sha256(dest)}')


if __name__ == '__main__':
    main()
