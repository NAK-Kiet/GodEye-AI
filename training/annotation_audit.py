"""Audit local YOLO annotations for integrity, geometry, and split duplication.

This tool reads dataset files that are intentionally not committed. It reports
structural problems that can distort an offline accuracy claim: missing pairs,
malformed rows, out-of-range or degenerate boxes, very small boxes, extreme
aspect ratios, duplicate ground-truth boxes, and exact image duplicates across
splits. It does not train, fine-tune, or change any detector.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import statistics
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def box_iou(first, second):
    """IoU for normalized (x_center, y_center, width, height) boxes."""
    ax1, ay1 = first[0] - first[2] / 2, first[1] - first[3] / 2
    ax2, ay2 = first[0] + first[2] / 2, first[1] + first[3] / 2
    bx1, by1 = second[0] - second[2] / 2, second[1] - second[3] / 2
    bx2, by2 = second[0] + second[2] / 2, second[1] + second[3] / 2
    width = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    height = max(0.0, min(ay2, by2) - max(ay1, by1))
    intersection = width * height
    union = first[2] * first[3] + second[2] * second[3] - intersection
    return intersection / union if union > 0 else 0.0


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_labels(path):
    rows = []
    malformed = []
    for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) != 5:
            malformed.append({"line": number, "reason": "field count", "text": line[:120]})
            continue
        try:
            label = int(parts[0])
            values = [float(value) for value in parts[1:]]
        except ValueError:
            malformed.append({"line": number, "reason": "non-numeric", "text": line[:120]})
            continue
        if not all(math.isfinite(value) for value in values):
            malformed.append({"line": number, "reason": "non-finite", "text": line[:120]})
            continue
        rows.append({"label": label, "box": values, "line": number})
    return rows, malformed


def audit_split(data, split):
    image_dir = data / "images" / split
    label_dir = data / "labels" / split
    if not image_dir.is_dir() or not label_dir.is_dir():
        raise ValueError(f"Missing image or label directory for split {split}")
    paths = sorted(path for path in image_dir.iterdir()
                   if path.is_file() and path.suffix.lower() in IMAGE_EXTS)
    images = {path.stem: path for path in paths}
    labels = {path.stem: path for path in label_dir.glob("*.txt")}
    stats = {
        "images": len(images),
        "duplicate_image_stems": len(paths) - len(images),
        "labels": len(labels),
        "missing_label": 0,
        "missing_image": 0,
        "unreadable_images": 0,
        "empty_labels": 0,
        "ground_truth_boxes": 0,
        "malformed_rows": 0,
        "bad_class": 0,
        "out_of_range": 0,
        "outside_image": 0,
        "subpixel": 0,
        "tiny_8px": 0,
        "tiny_16px": 0,
        "tiny_32px": 0,
        "extreme_aspect": 0,
        "near_full_frame": 0,
        "duplicate_gt_boxes": 0,
        "images_with_duplicate_gt": 0,
        "class_counts": Counter(),
        "widths_px": [],
        "heights_px": [],
        "areas_frac": [],
        "malformed_examples": [],
        "duplicate_examples": [],
        "unreadable_examples": [],
    }
    stats["missing_label"] = len(images.keys() - labels.keys())
    stats["missing_image"] = len(labels.keys() - images.keys())
    for stem in sorted(images.keys() & labels.keys()):
        image_path, label_path = images[stem], labels[stem]
        try:
            with Image.open(image_path) as image:
                width, height = image.size
                image.load()
        except (OSError, ValueError) as error:
            stats["unreadable_images"] += 1
            if len(stats["unreadable_examples"]) < 8:
                stats["unreadable_examples"].append({"stem": stem, "error": type(error).__name__})
            continue
        rows, malformed = read_labels(label_path)
        stats["malformed_rows"] += len(malformed)
        if malformed and len(stats["malformed_examples"]) < 8:
            stats["malformed_examples"].extend({"stem": stem, **item} for item in malformed[:2])
        if not rows:
            stats["empty_labels"] += 1
        valid = []
        for row in rows:
            stats["ground_truth_boxes"] += 1
            label = row["label"]
            stats["class_counts"][str(label)] += 1
            if label != 0:
                stats["bad_class"] += 1
            x, y, box_width, box_height = row["box"]
            if not (0 < box_width <= 1 and 0 < box_height <= 1
                    and 0 <= x <= 1 and 0 <= y <= 1):
                stats["out_of_range"] += 1
                continue
            # Allow for rounding of six-decimal YOLO coordinates.
            if (x - box_width / 2 < -1e-6 or x + box_width / 2 > 1 + 1e-6
                    or y - box_height / 2 < -1e-6 or y + box_height / 2 > 1 + 1e-6):
                stats["outside_image"] += 1
            pixel_width, pixel_height = box_width * width, box_height * height
            if pixel_width < 1 or pixel_height < 1:
                stats["subpixel"] += 1
                continue
            stats["widths_px"].append(pixel_width)
            stats["heights_px"].append(pixel_height)
            stats["areas_frac"].append(box_width * box_height)
            smaller = min(pixel_width, pixel_height)
            if smaller < 8:
                stats["tiny_8px"] += 1
            if smaller < 16:
                stats["tiny_16px"] += 1
            if smaller < 32:
                stats["tiny_32px"] += 1
            if max(pixel_width, pixel_height) / smaller > 8:
                stats["extreme_aspect"] += 1
            if box_width * box_height >= 0.9:
                stats["near_full_frame"] += 1
            valid.append(row["box"])
        duplicates = 0
        for index, first in enumerate(valid):
            for second in valid[index + 1:]:
                if box_iou(first, second) >= 0.95:
                    duplicates += 1
                    if len(stats["duplicate_examples"]) < 8:
                        stats["duplicate_examples"].append({"stem": stem, "iou": round(box_iou(first, second), 4)})
        stats["duplicate_gt_boxes"] += duplicates
        stats["images_with_duplicate_gt"] += int(duplicates > 0)
    for key in ("widths_px", "heights_px", "areas_frac"):
        values = sorted(stats.pop(key))
        stats[f"{key}_p05"] = round(values[max(0, math.ceil(len(values) * .05) - 1)], 4) if values else None
        stats[f"{key}_median"] = round(statistics.median(values), 4) if values else None
        stats[f"{key}_p95"] = round(values[max(0, math.ceil(len(values) * .95) - 1)], 4) if values else None
    stats["class_counts"] = dict(sorted(stats["class_counts"].items()))
    return stats


def main():
    parser = argparse.ArgumentParser(description="Audit local YOLO annotations")
    parser.add_argument("--data", type=Path, default=ROOT / "training" / "data_split_full")
    parser.add_argument("--splits", default="train,val,test")
    parser.add_argument("--out", type=Path, default=ROOT / "runtime" / "annotation-audit.json")
    parser.add_argument("--no-hash", action="store_true", help="Skip exact image-duplicate hashing")
    args = parser.parse_args()
    splits = [item.strip() for item in args.splits.split(",") if item.strip()]
    report = {"data": str(args.data), "splits": {}}
    hashes = defaultdict(list)
    for split in splits:
        print(f"auditing {split} ...", flush=True)
        stats = audit_split(args.data, split)
        if not args.no_hash:
            image_dir = args.data / "images" / split
            for path in sorted(image_dir.glob("*")) if image_dir.is_dir() else []:
                if path.is_file() and path.suffix.lower() in IMAGE_EXTS:
                    hashes[file_hash(path)].append(f"{split}/{path.name}")
        report["splits"][split] = stats
    if not args.no_hash:
        groups = [sorted(items) for items in hashes.values() if len(items) > 1]
        cross_split = [group for group in groups if len({item.split("/", 1)[0] for item in group}) > 1]
        report["exact_duplicates"] = {
            "duplicate_groups": len(groups),
            "duplicate_images": sum(len(group) for group in groups),
            "cross_split_groups": len(cross_split),
            "cross_split_images": sum(len(group) for group in cross_split),
            "examples": cross_split[:8],
        }
    exclusion = ROOT / "runtime" / "leakage" / "exclude-test-stems.txt"
    if exclusion.exists():
        excluded = {line.strip() for line in exclusion.read_text(encoding="utf-8").splitlines() if line.strip()}
        test_stems = {path.stem for path in (args.data / "images" / "test").glob("*")}
        report["leakage_exclusion"] = {
            "file": str(exclusion),
            "stems": len(excluded),
            "present_in_test": len(excluded & test_stems),
            "absent_from_test": len(excluded - test_stems),
        }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, default=int) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, default=int), flush=True)


if __name__ == "__main__":
    main()
