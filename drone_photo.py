"""Rank drone-related descriptions for local still images using CLIP."""

import argparse
import json
from pathlib import Path
import time

import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps
from tokenizers import Tokenizer


MODEL_ROOT = Path(__file__).resolve().parent / "models" / "clip-photo"
MODEL_ID = "Xenova/clip-vit-base-patch32 (quantized)"
DESCRIPTIONS = {
    "FPV drone": "a photo of an FPV racing or freestyle quadcopter drone",
    "camera drone": "a photo of a consumer camera quadcopter drone",
    "airplane or helicopter": "a photo of an airplane or a helicopter",
    "other object or scene": "a photo of an ordinary object or scene without a drone",
}
EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
MEAN = np.asarray((0.48145466, 0.4578275, 0.40821073), dtype=np.float32)
STD = np.asarray((0.26862954, 0.26130258, 0.27577711), dtype=np.float32)


class PhotoRecognizer:
    def __init__(self, directory):
        model = directory / "model_quantized.onnx"
        tokenizer = directory / "tokenizer.json"
        if not model.is_file() or not tokenizer.is_file():
            raise FileNotFoundError("Run .\\setup-photo.ps1 to install the local CLIP assets.")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.session = ort.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])
        self.inputs = {item.name for item in self.session.get_inputs()}
        encoder = Tokenizer.from_file(str(tokenizer))
        encoder.enable_truncation(max_length=77)
        pad_id = encoder.token_to_id("<|endoftext|>")
        if pad_id is None:
            raise ValueError("The local tokenizer is missing the CLIP end token.")
        encoder.enable_padding(pad_id=pad_id, pad_token="<|endoftext|>")
        tokens = encoder.encode_batch(list(DESCRIPTIONS.values()))
        self.text = {
            "input_ids": np.asarray([item.ids for item in tokens], dtype=np.int64),
            "attention_mask": np.asarray([item.attention_mask for item in tokens], dtype=np.int64),
        }

    def recognize(self, path):
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
            image = ImageOps.fit(image, (224, 224), Image.Resampling.BICUBIC)
            pixels = np.asarray(image, dtype=np.float32) / 255
        inputs = self.text | {"pixel_values": ((pixels - MEAN) / STD).transpose(2, 0, 1)[None]}
        started = time.perf_counter()
        logits = self.session.run(["logits_per_image"], {key: inputs[key] for key in self.inputs})[0][0]
        elapsed = (time.perf_counter() - started) * 1000
        weights = np.exp(logits - logits.max())
        probabilities = weights / weights.sum()
        drone_score = float(probabilities[:2].sum())
        ranked = sorted(zip(DESCRIPTIONS, probabilities), key=lambda item: item[1], reverse=True)
        return {
            "file": str(path), "prediction": ranked[0][0], "inference_ms": round(elapsed, 2),
            "drone_relative_score": round(drone_score, 6),
            "relative_scores": {label: round(float(score), 6) for label, score in ranked},
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("photos", type=Path, nargs="+", help="Image files or folders of images")
    parser.add_argument("--json", type=Path, help="Write the batch results as JSON")
    args = parser.parse_args()
    paths = []
    for item in args.photos:
        if item.is_dir():
            paths.extend(sorted(p for p in item.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS))
        else:
            paths.append(item)
    paths = list(dict.fromkeys(p.resolve() for p in paths))
    if not paths:
        parser.error("No supported photos found.")
    try:
        recognizer = PhotoRecognizer(MODEL_ROOT)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")

    results = []
    for path in paths:
        try:
            result = recognizer.recognize(path)
            score = result["relative_scores"][result["prediction"]]
            print(f"{path.name} | {result['prediction']} ({score:.1%}) | "
                  f"drone candidates {result['drone_relative_score']:.1%} | {result['inference_ms']:.1f} ms")
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            result = {"file": str(path), "error": str(error)}
            print(f"{path.name} | {error}")
        results.append(result)
    if args.json:
        report = {"model": MODEL_ID, "score_type": "relative to candidate descriptions", "photos": results}
        args.json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return int(any("error" in item for item in results))


if __name__ == "__main__":
    raise SystemExit(main())
