# Drone detector training

This folder adds a reproducible pipeline for evaluating and fine-tuning the one-class `drone`
detector used by SkyWatch. It downloads the public training data behind the bundled
`pnt2110/anti_done` model, validates it, evaluates a model on a test split, and exports a new
ONNX file for the live pipeline.

## Dataset license

The merged `data_train` set contains a CC BY-NC 4.0 source and is **non-commercial**. Attribution
is required. Review `training/data_download/license_ledger.json` before using the data or any model
trained from it. The dataset is not committed to this repository.

## Setup

```powershell
.\setup.ps1
.\.venv\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu124
.\.venv\Scripts\python.exe -m pip install -r training\requirements-train.txt
```

The CUDA wheel is only required for training. Evaluation and export also work on a CPU wheel.

## Download

```powershell
# Metadata, the 640 ONNX model, and the 640 starting weights
.\training\download_data.ps1 -Splits test -Models 640 -Weights

# Full merged dataset (about 17 GB compressed)
.\training\download_data.ps1 -Splits train,val,test -Extract

# Original source archives only
.\training\download_data.ps1 -Splits @() -SourceArchives
```

Downloads are resumable and land in `training/data_download/`; extraction goes to
`training/data/`. Both folders are git-ignored.

## Prepare

```powershell
# Validate labels and write data/data.yaml
.\.venv\Scripts\python.exe training\prepare_data.py

# Or build a quick subset for a short experiment
.\.venv\Scripts\python.exe training\prepare_data.py --subset 4000
```

`split_dataset.py` merges one or more YOLO roots and creates a fresh train/val/test split, which is
useful when adding extra labelled data:

```powershell
.\.venv\Scripts\python.exe training\split_dataset.py --roots training\data extra\my-drones
```

## Baseline results

`benchmark_clips.py` was run on the three drone clips from the model repository (`b10dbcf…` indoor,
`28c72e…` short, `125cc…` outdoor), 60 sampled frames each. These clips come from the same upstream
project and may overlap its training data, so treat this as a sanity check rather than a
generalization score.

| Clip | 480 detection rate | 480 mean conf | 640 detection rate | 640 mean conf |
| --- | --- | --- | --- | --- |
| indoor | 78.3% | 0.462 | 73.3% | 0.572 |
| short | 86.7% | 0.492 | 36.7% | 0.509 |
| outdoor | 16.7% | 0.408 | 10.0% | 0.535 |

The 640 export was more confident when it fired but detected fewer frames, so the live default
stayed on the 480 model. Re-evaluate on `test.tar` before changing the default.

## Evaluate

```powershell
.\.venv\Scripts\python.exe training\evaluate.py --model training\data_download\yolo11n-drone-480.onnx --data training\data\data.yaml
.\.venv\Scripts\python.exe training\evaluate.py --model training\data_download\yolo11n-drone-640.onnx --data training\data\data.yaml
```

Metrics are written to `training/runs/<model>-<split>.json`.

## Train and export

```powershell
.\.venv\Scripts\python.exe training\train.py --model training\data_download\drone-yolo11n-fresh-640.pt --data training\data\data.yaml --imgsz 640 --epochs 30 --batch 8 --export --copy-to-models
```

The exported file is copied to `models/drone-yolo11n-finetuned-640.onnx`. Point the live pipeline at
it with `recognize.py --model models\drone-yolo11n-finetuned-640.onnx` after matching the detector
input size.

## Why accuracy can still be low on a webcam

The public data is mostly aerial and anti-UAV footage. A drone seen by a fixed indoor webcam is a
domain shift, and no amount of the same aerial data fully fixes it. For a reliable indoor detector,
record labelled clips of the actual drone and camera, add them under a new YOLO root, and include
that root in `split_dataset.py` before fine-tuning.

## Hardware notes

These commands were exercised with an RTX 4080 Laptop GPU (12 GB), Python 3.12, and
`torch 2.6.0+cu124`. Use `--batch 8` at `--imgsz 640` on 12 GB; increase on larger cards.
