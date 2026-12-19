"""Size-stratified recall for the shipped detector on the leakage-filtered split.

This is an evaluation-only complement to ``recognition_report.py``. It asks a
different question: whether misses concentrate on small objects. It reuses the
same model-only inference, confidence threshold, greedy IoU matching, duplicate
rule, and leakage exclusion list as the December 9 clean report. No detector,
tracker, lock-on, or live-targeting code is modified.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import statistics
import sys

import cv2  # noqa: E402
import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import vision  # noqa: E402
from recognition_report import (  # noqa: E402
    IMAGE_EXTS, MODEL_FLOOR, iou, load_ground_truth, match_image, raw_detect,
)
from vision import DroneDetector, model_input_size  # noqa: E402

BINS = [
    ("under_8px", 0, 8),
    ("8_to_16px", 8, 16),
    ("16_to_32px", 16, 32),
    ("32_to_64px", 32, 64),
    ("64_to_128px", 64, 128),
    ("128px_and_up", 128, math.inf),
]


def size_bin(width: float, height: float) -> str:
    smaller = min(width, height)
    for name, low, high in BINS:
        if low <= smaller < high:
            return name
    return BINS[-1][0]


def range_label(low: float, high: float) -> str:
    return f"{low:g}-{high:g}px" if math.isfinite(high) else f"{low:g}px+"


def main() -> None:
    parser = argparse.ArgumentParser(description="Size-stratified detector recall")
    parser.add_argument("--model", type=Path,
                        default=ROOT / "models" / "drone-yolo11n-finetuned-640.onnx")
    parser.add_argument("--data", type=Path, default=ROOT / "training" / "data_split_full")
    parser.add_argument("--split", default="test")
    parser.add_argument("--threshold", type=float, default=0.25)
    parser.add_argument("--match-iou", type=float, default=0.50)
    parser.add_argument("--duplicate-iou", type=float, default=0.30)
    parser.add_argument("--exclude-stems", type=Path,
                        default=ROOT / "runtime" / "leakage" / "exclude-test-stems.txt")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--out", type=Path,
                        default=ROOT / "runtime" / "size-stratified-2026-12-18.json")
    args = parser.parse_args()

    excluded = set()
    if args.exclude_stems.exists():
        excluded = {line.strip() for line in args.exclude_stems.read_text(encoding="utf-8").splitlines()
                    if line.strip()}
    images = sorted(path for path in (args.data / "images" / args.split).rglob("*")
                    if path.suffix.lower() in IMAGE_EXTS and path.stem not in excluded)
    if args.limit:
        images = images[:args.limit]

    detector = DroneDetector(args.model, size=model_input_size(args.model))
    bins = {name: {"ground_truth": 0, "matched": 0, "ious": [], "false_positives": 0}
            for name, _, _ in BINS}
    missed_examples = []
    false_positive_examples = []
    images_with_gt = 0

    original_floor = vision.DETECTION_FLOOR
    vision.DETECTION_FLOOR = MODEL_FLOOR
    try:
        for index, image_path in enumerate(images, 1):
            frame = cv2.imread(str(image_path))
            if frame is None:
                continue
            height, width = frame.shape[:2]
            truth = load_ground_truth(
                args.data / "labels" / args.split / f"{image_path.stem}.txt", width, height)
            if truth:
                images_with_gt += 1
            detections = raw_detect(detector, frame)
            rows, matched, _, _ = match_image(
                detections, truth, args.threshold, args.match_iou, args.duplicate_iou)
            for truth_index, box in enumerate(truth):
                name = size_bin(box[2], box[3])
                bins[name]["ground_truth"] += 1
                if truth_index in matched:
                    best_iou = max((iou(item.box, box) for item in rows), default=0.0)
                    bins[name]["matched"] += 1
                    bins[name]["ious"].append(best_iou)
                elif len(missed_examples) < 8:
                    missed_examples.append({
                        "image": str(image_path.relative_to(ROOT)),
                        "box_px": [round(value, 1) for value in box],
                        "size_bin": name,
                    })
            for item in rows:
                if not any(iou(item.box, box) >= args.match_iou for box in truth):
                    name = size_bin(item.box[2], item.box[3])
                    bins[name]["false_positives"] += 1
                    if len(false_positive_examples) < 8:
                        false_positive_examples.append({
                            "image": str(image_path.relative_to(ROOT)),
                            "box_px": [round(value, 1) for value in item.box],
                            "confidence": round(item.confidence, 4),
                            "size_bin": name,
                        })
            if index % 100 == 0:
                print(f"processed {index}/{len(images)} images", flush=True)
    finally:
        vision.DETECTION_FLOOR = original_floor

    report = {
        "model": str(args.model),
        "input_size": model_input_size(args.model),
        "model_floor": MODEL_FLOOR,
        "data": str(args.data),
        "split": args.split,
        "threshold": args.threshold,
        "match_iou": args.match_iou,
        "duplicate_iou": args.duplicate_iou,
        "excluded_test_stems": len(excluded),
        "images": len(images),
        "images_with_ground_truth": images_with_gt,
        "bins": {},
        "missed_examples": missed_examples,
        "false_positive_examples": false_positive_examples,
    }
    for name, low, high in BINS:
        row = bins[name]
        ious = row.pop("ious")
        row.update({
            "range_px": range_label(low, high),
            "recall": round(row["matched"] / row["ground_truth"], 4)
            if row["ground_truth"] else None,
            "mean_iou": round(statistics.fmean(ious), 4) if ious else None,
            "median_iou": round(statistics.median(ious), 4) if ious else None,
        })
        report["bins"][name] = row

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    main()
