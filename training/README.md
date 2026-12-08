# Drone detector training

This folder adds a reproducible pipeline for evaluating and fine-tuning the one-class `drone`
detector used by GODEYE AI. It downloads the public training data behind the bundled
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

## One-command experiment

```powershell
.\training\run_experiment.ps1 -Subset 6000 -Epochs 12 -Batch 8 -Imgsz 640
```

This downloads the test archive if needed, builds a subset and fresh split, evaluates the 480 and
640 baselines on the held-out split, fine-tunes the 640 checkpoint, exports ONNX into `models/`, and
evaluates the export. Use `-SkipBaseline` or `-SkipDownload` to shorten a rerun.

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

## Held-out experiment on December 4, 2026

`test.tar` (1,886,341,120 bytes) was downloaded and extracted: 21,660 images, 21,660 labels, and
22,464 boxes. To keep the first pass short, a 6,000-image subset was re-split 4,200/900/900 and all
numbers below are on that 900-image held-out slice, not the full official test set.

The experiment started from `drone-yolo11n-fresh-640.pt` and trained for 12 epochs at 640 with
`lr0 0.003`, batch 16, on an RTX 4080 Laptop GPU. The best checkpoint was exported at both 480 and
640. Then 228 deduplicated room-scene frames from `runtime/diag*` were added as empty-label hard
negatives and the model was trained for 4 more epochs at `lr0 0.001`; the 480 hard-negative export
replaced `models/drone-yolo11n-finetuned-480.onnx`. A launcher retest still found one static
false-positive lock at the top-right of the room view, so another 150 deduplicated frames from
`runtime/diag-run6` through `runtime/diag-run9` were added as empty-label negatives and the model was
trained for 4 more epochs at `lr0 0.0008`. The final exports are used below.

| Model | Input | Precision | Recall | mAP50 | mAP50-95 |
| --- | --- | --- | --- | --- | --- |
| baseline `drone-yolo11n-480.onnx` | 480 | 0.462 | 0.206 | 0.172 | 0.067 |
| baseline `yolo11n-drone-640.onnx` | 640 | 0.376 | 0.203 | 0.169 | 0.0585 |
| fine-tuned, no negatives | 480 | 0.933 | 0.874 | 0.911 | 0.585 |
| fine-tuned, no negatives | 640 | 0.925 | 0.890 | 0.925 | 0.594 |
| fine-tuned + 228 hard negatives | 480 | 0.933 | 0.874 | 0.911 | 0.585 |
| fine-tuned + 378 hard negatives | 480 | 0.937 | 0.869 | 0.910 | 0.588 |
| fine-tuned + 378 hard negatives | 640 | 0.936 | 0.883 | 0.921 | 0.599 |

Clip detection rates for the final fine-tuned models (60 sampled frames per clip):

| Clip | Fine-tuned 480 | Fine-tuned 640 |
| --- | --- | --- |
| indoor | 86.7% | 95.0% |
| short | 100% | 100% |
| outdoor | 90.0% | 88.3% |

The final 480 and 640 exports were retested through `start.ps1` in the empty room. The 480 run
produced five short `MOTION` tracks and zero model-confirmed locks; the 640 run produced no
detections and no locks. The earlier baseline run in the same scene produced two false
model-confirmed locks. Motion-only tracks remain visible but are not locked. These live runs used no
publishing and are not an accuracy benchmark against a real drone.

`start.ps1` now prefers `models/drone-yolo11n-finetuned-640.onnx`, then
`models/drone-yolo11n-finetuned-480.onnx`, and otherwise uses the setup-downloaded 480 baseline.
Pass `-Model <path>` to select a different file. The exported
ONNX files are git-ignored and remain local because the training data license is non-commercial.

## Strict drone-only retrain with public negatives

The detector must box real drones and stay silent on people, faces, heads, animals, and everyday
objects. The earlier fine-tunes only used drone images plus empty room frames, so they still fired
on faces. `build_dataset.py` adds public **non-drone** images as empty-label negatives:

```powershell
# Optional public negatives: COCO 2017 val (5,000 real-world images with people, faces, animals)
curl.exe -fL -C - -o training\negatives\val2017.zip http://images.cocodataset.org/zips/val2017.zip
Expand-Archive training\negatives\val2017.zip -DestinationPath training\negatives

# 80/10/10 re-split of the local 21,660-image drone set
# (or point --source at training\data once the official train/val split is downloaded)
.\.venv\Scripts\python.exe training\build_dataset.py --source training\data_split_full `
    --out training\data_curated --train-cap 30000 --val-cap 3000 `
    --negatives training\negatives\val2017 runtime\diag runtime\diag-run6 `
    --neg-train 3000 --neg-val 600

# Train, export 480/640, and evaluate on the official test set
.\training\retrain_full.ps1
```

Negatives are ordinary images with empty label files, so the one-class model learns to output
nothing for them. Mixing 3,000 public negatives with ~17,000 drone images and the room frames
targets both the face/head false positives and the static-background locks. The COCO images are
public and used only as training negatives; check their source licenses before redistribution.

### Hard-negative mining for zoom and tile false positives

`training/mine_negatives.py` runs the deployed OpenCV/ONNX detector over any image folder with the
same sliced 2×2 inference used live, and saves every region that still fires as an empty-label
image — both the full scene and a magnified crop around the false box. Those crops are the exact
kind of view that tiled inference and motion-gated zoom create, so retraining on them teaches the
model to reject zoomed people, hands, and background objects.

```powershell
# Mine false positives with the current export, then retrain a larger model on everything
.\.venv\Scripts\python.exe training\mine_negatives.py `
    --model models\drone-yolo11n-finetuned-640.onnx `
    --images training\negatives\val2017 runtime\diag `
    --out training\hard_negatives --imgsz 640 --tiles 2 --conf 0.30 --max 4000

.\training\retrain_max.ps1 -Source training/data_split_full -Rebuild `
    -NegTrain 6000 -NegVal 800 -Epochs 40 -Base yolo11s.pt -Name drone-full-s
```

`retrain_max.ps1` mines fresh hard negatives (unless `-SkipMine`), rebuilds a curated set with the
mined crops first in line, trains a larger YOLO11s model, exports 480/640 ONNX, and evaluates the
held-out split. The mined folder is local-only and ignored by Git.

### Strict retrain results — December 5, 2026

The 21,660 local images were re-split 80/10/10 (17,328 / 2,166 / 2,166) and trained for 30 epochs at
640 for about 49 minutes on an RTX 4080 Laptop.

| Model | Split | Precision | Recall | mAP50 | mAP50-95 |
| --- | --- | --- | --- | --- | --- |
| new 480 | held-out 2,166 | 0.958 | 0.905 | 0.940 | 0.654 |
| new 640 | held-out 2,166 | 0.949 | 0.921 | 0.948 | 0.663 |
| previous 480 | held-out 2,166 | 0.930 | 0.888 | 0.931 | 0.611 |
| previous 640 | held-out 2,166 | 0.931 | 0.864 | 0.918 | 0.602 |

Non-drone suppression was measured with `training/false_positive_check.py` on 1,500 COCO photos
(people, faces, animals, rooms, streets) — the same pool used as negatives:

| Export | Images with any box ≥ 0.15 | Images with a box ≥ 0.50 | Boxes per image |
| --- | ---: | ---: | ---: |
| previous 480 | 58.87% | 27.00% | 0.706 |
| previous 640 | 64.73% | 28.87% | 0.833 |
| new 480 | 3.07% | 0.93% | 0.035 |
| new 640 | 2.00% | 0.47% | 0.023 |

```powershell
# Re-measure false positives on any image folder with the current exports
.\.venv\Scripts\python.exe training\false_positive_check.py `
    --model models\drone-yolo11n-finetuned-640.onnx --images training\negatives\val2017 `
    --limit 1500 --conf 0.15 --high 0.50 --out training\runs\false-positive-640.json
```

## Publish a release

`pack_release.py` packages the curated dataset and splits it into under-2 GB parts for GitHub
release assets (GitHub caps each asset at 2 GB):

```powershell
.\.venv\Scripts\python.exe training\pack_release.py
gh release create drone-detector-v1 dist\* models\drone-yolo11n-finetuned-*.onnx training\runs\*.json
```

Recombine the dataset parts with `copy /b partaa + partab dataset.zip` on Windows before extracting.

The December 5, 2026 build is published as [release `drone-detector-v1`](https://github.com/NAK-Kiet/GodEye-AI/releases/tag/drone-detector-v1):
the 480/640 ONNX models, metrics, and all 24 dataset parts (2,429,003,473 bytes, SHA-256
`107a8fa3f39895c7d7ab1cdd8ac8b469748df5f2becbfaf0e47206cd2cf2f135`). Use the
`drone-dataset-v1.zip.part*` glob with `copy /b` or `cat` to rebuild the zip, then verify against
`SHA256SUMS.txt`.

## Evaluate

```powershell
.\.venv\Scripts\python.exe training\evaluate.py --model training\data_download\yolo11n-drone-480.onnx --data training\data\data.yaml
.\.venv\Scripts\python.exe training\evaluate.py --model training\data_download\yolo11n-drone-640.onnx --data training\data\data.yaml
```

Metrics are written to `training/runs/<model>-<split>.json`.

### Recognition report (precision, recall, duplicates, IoU, false positives)

`recognition_report.py` measures the exported ONNX file with the same letterbox pass as the live
code, then plain NMS. It reports precision, recall, duplicate boxes, mean/median IoU, and
negative-control false fires, including the live pipeline's box fusion at the shipped gate.

The held-out split is an image-level random split, so it contains near-duplicate frames from the
training footage. Audit it first and hold out the overlapping stems, otherwise precision and recall
are mildly optimistic. The December 8 audit (`runtime/leakage-audit.py`) found 613 of 2,166 test
images at 64-bit dHash distance ≤ 6 from train/val and excluded them. Negative controls must also
come from images the model never trained on; model-mined hard negatives are selection-biased and
should be reported separately.

```powershell
.\.venv\Scripts\python.exe training\recognition_report.py `
    --model models\drone-yolo11n-finetuned-640.onnx `
    --exclude-stems runtime\leakage\exclude-test-stems.txt `
    --negatives runtime\clean-negatives `
    --pipeline --out training\runs\recognition-report-640-clean.json
```

`--exclude-stems` takes one image stem per line. Use `--limit` / `--negative-limit` and `--stride`
for a quick subset. With `--pipeline` the same negatives are also scored through
`DroneDetector.detect`, so the difference shows the cost of the live fusion/ROI heuristics.

## Train and export

```powershell
.\.venv\Scripts\python.exe training\train.py --model training\data_download\drone-yolo11n-fresh-640.pt --data training\data\data.yaml --imgsz 640 --epochs 30 --batch 8 --export --copy-to-models
```

The exported file is copied to `models/drone-yolo11n-finetuned-640.onnx`. Point the live pipeline at
it with `.\start.ps1 -Model models\drone-yolo11n-finetuned-640.onnx`, or call
`recognize.py --model models\drone-yolo11n-finetuned-640.onnx` directly. The detector reads the
480/640 input size from the filename, so keep that suffix.

## Why accuracy can still be low on a webcam

The public data is mostly aerial and anti-UAV footage. A drone seen by a fixed indoor webcam is a
domain shift, and no amount of the same aerial data fully fixes it. For a reliable indoor detector,
record labelled clips of the actual drone and camera, add them under a new YOLO root, and include
that root in `split_dataset.py` before fine-tuning.

## Hardware notes

These commands were exercised with an RTX 4080 Laptop GPU (12 GB), Python 3.12, and
`torch 2.6.0+cu124`. Use `--batch 8` at `--imgsz 640` on 12 GB; increase on larger cards.
