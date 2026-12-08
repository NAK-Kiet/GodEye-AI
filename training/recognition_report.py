from __future__ import annotations

"""Offline recognition report for GODEYE AI.

Measures the shipped ONNX detector on annotated drone photos and non-drone
negative controls:

* precision, recall, and F1 at one or more confidence thresholds
* duplicate/extra boxes that overlap an already matched drone
* bounding-box accuracy (mean/median IoU and the share above 0.75)
* negative-control false positives, optionally grouped by folder/filename

This is an evaluation tool only. It does not change detector or tracker code.
"""

import argparse
import json
import os
from pathlib import Path
import statistics
import sys
import time

import cv2  # noqa: E402
import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import vision  # noqa: E402
from vision import DroneDetector, Detection, model_input_size  # noqa: E402

# The model-only pass lowers the decoder floor so every candidate can be scored at
# the requested thresholds. The live-pipeline pass restores the shipped floor.
MODEL_FLOOR = 0.001
LIVE_FLOOR = vision.DETECTION_FLOOR

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def raw_detect(detector, frame, nms_iou=0.7):
    """Model-only detections: the same letterbox and ONNX pass as the live code,
    then plain NMS. The live box-fusion/ROI heuristics are deliberately excluded so
    this report measures the exported model, matching Ultralytics validation."""
    rows = detector._infer(frame)
    if not rows:
        return []
    boxes = [box for box, _ in rows]
    scores = [score for _, score in rows]
    kept = cv2.dnn.NMSBoxes(boxes, scores, 0.0, nms_iou)
    kept = sorted((int(index) for index in np.asarray(kept).reshape(-1)),
                  key=lambda index: scores[index], reverse=True)
    return [Detection((round(boxes[index][0]), round(boxes[index][1]),
                       round(boxes[index][2]), round(boxes[index][3])),
                      "DRONE", float(scores[index])) for index in kept]


def iou(first, second):
    ax, ay, aw, ah = first
    bx, by, bw, bh = second
    overlap = max(0.0, min(ax+aw, bx+bw)-max(ax, bx))*max(0.0, min(ay+ah, by+bh)-max(ay, by))
    union = aw*ah+bw*bh-overlap
    return overlap/union if union else 0.0


def load_ground_truth(label_path, width, height):
    boxes = []
    try:
        lines = label_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return boxes
    for line in lines:
        parts = line.split()
        if len(parts) < 5:
            continue
        try:
            _, cx, cy, bw, bh = (float(value) for value in parts[:5])
        except ValueError:
            continue
        if bw <= 0 or bh <= 0:
            continue
        boxes.append(((cx-bw/2)*width, (cy-bh/2)*height, bw*width, bh*height))
    return boxes


def image_paths(folder, limit=0, stride=1):
    images = sorted(path for path in folder.rglob("*") if path.suffix.lower() in IMAGE_EXTS)
    if stride > 1:
        images = images[::stride]
    return images[:limit] if limit else images


def empty_stats(thresholds):
    return {threshold: {
        "true_positive": 0, "false_positive": 0, "false_negative": 0,
        "duplicates": 0, "images_with_duplicate": 0, "ground_truth": 0,
        "predictions": 0, "ious": [],
    } for threshold in thresholds}


def match_image(detections, ground_truth, threshold, match_iou, duplicate_iou):
    rows = [item for item in detections if item.confidence >= threshold]
    matched = set()
    duplicate_boxes = 0
    ious = []
    for detection in rows:
        best_index, best_iou = -1, 0.0
        for index, truth in enumerate(ground_truth):
            if index in matched:
                continue
            overlap = iou(detection.box, truth)
            if overlap > best_iou:
                best_index, best_iou = index, overlap
        if best_index >= 0 and best_iou >= match_iou:
            matched.add(best_index)
            ious.append(best_iou)
        elif any(index in matched and iou(detection.box, truth) >= duplicate_iou
                 for index, truth in enumerate(ground_truth)):
            # Only an extra box around an already matched drone is a duplicate. A box that
            # overlaps an unmatched truth below the match threshold is a localization miss,
            # and counting it as a duplicate would overstate duplicate suppression.
            duplicate_boxes += 1
    return rows, matched, duplicate_boxes, ious


def summarize(stats, images, iou_goal=0.75):
    tp = stats["true_positive"]
    fp = stats["false_positive"]
    fn = stats["false_negative"]
    precision = tp/(tp+fp) if tp+fp else 0.0
    recall = tp/(tp+fn) if tp+fn else 0.0
    f1 = 2*precision*recall/(precision+recall) if precision+recall else 0.0
    ious = stats.pop("ious")
    stats.update({
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "images": images,
        "mean_iou": round(statistics.fmean(ious), 4) if ious else 0.0,
        "median_iou": round(statistics.median(ious), 4) if ious else 0.0,
        "iou_above_075": round(sum(value >= iou_goal for value in ious)/len(ious), 4) if ious else 0.0,
        "duplicates_per_image": round(stats["duplicates"]/max(1, images), 4),
        "duplicate_image_rate": round(stats["images_with_duplicate"]/max(1, images), 4),
    })
    return stats


def evaluate_drones(detector, data, split, thresholds, match_iou, duplicate_iou,
                    limit, stride, exclude_stems=None):
    image_dir = data / "images" / split
    label_dir = data / "labels" / split
    if not image_dir.is_dir():
        raise SystemExit(f"missing image folder {image_dir}")
    images = image_paths(image_dir, limit, stride)
    if exclude_stems:
        images = [path for path in images if path.stem not in exclude_stems]
    if not images:
        raise SystemExit(f"no images under {image_dir}")
    stats = empty_stats(thresholds)
    started = time.perf_counter()
    for index, path in enumerate(images, 1):
        frame = cv2.imread(str(path))
        if frame is None:
            continue
        height, width = frame.shape[:2]
        truth = load_ground_truth(label_dir / f"{path.stem}.txt", width, height)
        detections = raw_detect(detector, frame)
        for threshold in thresholds:
            rows, matched, duplicates, ious = match_image(
                detections, truth, threshold, match_iou, duplicate_iou)
            row = stats[threshold]
            row["true_positive"] += len(matched)
            row["false_positive"] += len(rows)-len(matched)
            row["false_negative"] += len(truth)-len(matched)
            row["ground_truth"] += len(truth)
            row["predictions"] += len(rows)
            row["duplicates"] += duplicates
            row["images_with_duplicate"] += int(duplicates > 0)
            row["ious"].extend(ious)
        if index % 100 == 0 or index == len(images):
            print(f"  drones {index}/{len(images)}  {time.perf_counter()-started:.1f}s", flush=True)
    return {str(threshold): summarize(stats[threshold], len(images))
            for threshold in thresholds}


def negative_category(path, folder):
    if folder.name == "confusers":
        token = path.stem.split("-")[0]
        return token if token else "other"
    return folder.name


def evaluate_negatives(detector, folders, thresholds, limit, stride, pipeline=False):
    detect = (lambda frame: detector.detect(frame)) if pipeline else (
        lambda frame: raw_detect(detector, frame))
    stats = {threshold: {"images": 0, "images_fired": 0, "boxes": 0, "categories": {}}
             for threshold in thresholds}
    started = time.perf_counter()
    total = 0
    for folder in folders:
        images = image_paths(folder, limit, stride)
        for index, path in enumerate(images, 1):
            frame = cv2.imread(str(path))
            if frame is None:
                continue
            total += 1
            detections = detect(frame)
            category = negative_category(path, folder)
            for threshold in thresholds:
                rows = [item for item in detections if item.confidence >= threshold]
                row = stats[threshold]
                row["images"] += 1
                row["images_fired"] += int(bool(rows))
                row["boxes"] += len(rows)
                bucket = row["categories"].setdefault(category, {"images": 0, "images_fired": 0, "boxes": 0})
                bucket["images"] += 1
                bucket["images_fired"] += int(bool(rows))
                bucket["boxes"] += len(rows)
            if index % 250 == 0:
                print(f"  negatives {folder.name} {index}/{len(images)}  "
                      f"{time.perf_counter()-started:.1f}s", flush=True)
    for threshold, row in stats.items():
        row["images_fired_rate"] = round(row["images_fired"]/max(1, row["images"]), 4)
        row["boxes_per_image"] = round(row["boxes"]/max(1, row["images"]), 4)
        for bucket in row["categories"].values():
            bucket["images_fired_rate"] = round(bucket["images_fired"]/max(1, bucket["images"]), 4)
            bucket["boxes_per_image"] = round(bucket["boxes"]/max(1, bucket["images"]), 4)
    print(f"  negatives total {total}  {time.perf_counter()-started:.1f}s", flush=True)
    return {str(threshold): stats[threshold] for threshold in thresholds}


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline GODEYE AI recognition report.")
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--data", type=Path,
                        default=Path(__file__).resolve().parent / "data_curated_full")
    parser.add_argument("--split", default="test")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--stride", type=int, default=1)
    parser.add_argument("--conf-thresholds", default="0.10,0.25,0.50")
    parser.add_argument("--match-iou", type=float, default=0.50)
    parser.add_argument("--duplicate-iou", type=float, default=0.30)
    parser.add_argument("--exclude-stems", type=Path, default=None,
                        help="Text file of image stems to skip in the drone split "
                             "(for a leakage-free test pass).")
    parser.add_argument("--negatives", nargs="*", type=Path, default=[])
    parser.add_argument("--negative-limit", type=int, default=0)
    parser.add_argument("--negative-stride", type=int, default=1)
    parser.add_argument("--pipeline", action="store_true",
                        help="Also report negative controls through the live DroneDetector "
                             "pipeline (fusion, ROI, NMS) at the shipped default gate.")
    parser.add_argument("--tiles", type=int, default=0)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    thresholds = sorted({float(value) for value in args.conf_thresholds.split(",") if value})
    exclude_stems = set()
    if args.exclude_stems:
        if not args.exclude_stems.is_file():
            raise SystemExit(f"exclude list not found: {args.exclude_stems}")
        exclude_stems = {line.strip() for line in
                         args.exclude_stems.read_text(encoding="utf-8").splitlines()
                         if line.strip()}
    detector = DroneDetector(args.model, size=model_input_size(args.model), tiles=args.tiles)
    report = {
        "model": str(args.model),
        "input_size": model_input_size(args.model),
        "tiles": args.tiles,
        "data": str(args.data),
        "split": args.split,
        "match_iou": args.match_iou,
        "duplicate_iou": args.duplicate_iou,
        "thresholds": thresholds,
        "excluded_test_stems": len(exclude_stems),
        "exclude_stems": str(args.exclude_stems) if args.exclude_stems else None,
    }
    print(f"model {args.model}  input {model_input_size(args.model)}")
    vision.DETECTION_FLOOR = MODEL_FLOOR
    report["model_floor"] = MODEL_FLOOR
    report["drones"] = evaluate_drones(
        detector, args.data, args.split, thresholds, args.match_iou,
        args.duplicate_iou, args.limit, max(1, args.stride), exclude_stems)
    if args.negatives:
        report["negatives"] = evaluate_negatives(
            detector, args.negatives, thresholds, args.negative_limit,
            max(1, args.negative_stride))
        if args.pipeline:
            # Run the live detector-level path with its shipped floor, fusion, NMS and
            # confidence gate. No motion ROIs exist for a still image, so the
            # motion-gated ROI zoom does not run in this static control pass.
            vision.DETECTION_FLOOR = LIVE_FLOOR
            report["pipeline_floor"] = LIVE_FLOOR
            report["pipeline_roi"] = "motion-gated; no ROIs supplied for static controls"
            report["pipeline_negatives"] = evaluate_negatives(
                detector, args.negatives, [max(threshold, 0.12) for threshold in thresholds],
                args.negative_limit, max(1, args.negative_stride), pipeline=True)

    print("\nDrone split (model-only inference, plain NMS)")
    print(" conf   precision  recall     f1    meanIoU  IoU>=.75  dup/img  dup-rate")
    for threshold, row in report["drones"].items():
        print(f" {float(threshold):.2f}   {row['precision']:.4f}    {row['recall']:.4f}  "
              f"{row['f1']:.4f}   {row['mean_iou']:.4f}   {row['iou_above_075']:.4f}   "
              f"{row['duplicates_per_image']:.4f}   {row['duplicate_image_rate']:.4f}")
    if "negatives" in report:
        print("\nNegative controls (model-only inference, plain NMS)")
        print(" conf   images  fired   rate     boxes/img")
        for threshold, row in report["negatives"].items():
            print(f" {float(threshold):.2f}   {row['images']:6d}  {row['images_fired']:5d}  "
                  f"{row['images_fired_rate']:.4f}   {row['boxes_per_image']:.4f}")
    if "pipeline_negatives" in report:
        print("\nNegative controls (live pipeline: fusion + NMS + shipped gate)")
        print(" conf   images  fired   rate     boxes/img")
        for threshold, row in report["pipeline_negatives"].items():
            print(f" {float(threshold):.2f}   {row['images']:6d}  {row['images_fired']:5d}  "
                  f"{row['images_fired_rate']:.4f}   {row['boxes_per_image']:.4f}")

    out = args.out or (Path(__file__).resolve().parent / "runs" /
                       f"recognition-report-{args.model.stem}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nsaved {out}")


if __name__ == "__main__":
    main()
