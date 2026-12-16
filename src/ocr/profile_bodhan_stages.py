from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from PIL import Image


def parse_args() -> argparse.Namespace:
    project_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(
        description="Profile Bodhan IndicOCR layout detection and text recognition."
    )
    parser.add_argument(
        "image",
        nargs="?",
        default=os.environ.get("BODHAN_PROFILE_IMAGE"),
        help="Image to profile (or set BODHAN_PROFILE_IMAGE).",
    )
    parser.add_argument(
        "--model-dir",
        default=os.environ.get("BODHAN_MODEL_DIR"),
        help="Local Bodhan model directory (or set BODHAN_MODEL_DIR).",
    )
    parser.add_argument(
        "--output-dir",
        default=str(project_root / "data" / "processed" / "ocr_profile"),
        help="Directory for the JSON report.",
    )
    args = parser.parse_args()
    if not args.image:
        parser.error("Provide an image path or set BODHAN_PROFILE_IMAGE.")
    if not args.model_dir:
        parser.error("Provide --model-dir or set BODHAN_MODEL_DIR.")
    return args


def main() -> None:
    args = parse_args()
    image_path = Path(args.image).expanduser().resolve()
    model_dir = Path(args.model_dir).expanduser().resolve()
    output_dir = Path(args.output_dir).expanduser().resolve()

    if not image_path.is_file():
        raise FileNotFoundError(f"Image not found: {image_path}")
    if not model_dir.is_dir():
        raise FileNotFoundError(f"Bodhan model directory not found: {model_dir}")

    # Validate the image before importing/loading the OCR model.
    with Image.open(image_path) as image:
        image.verify()
    with Image.open(image_path) as image:
        image_width, image_height = image.size

    sys.path.insert(0, str(model_dir))
    from indic_ocr import IndicOCR

    output_dir.mkdir(parents=True, exist_ok=True)
    parser = None
    report = {
        "image_path": str(image_path),
        "model_dir": str(model_dir),
        "device": "cpu",
        "image_width": image_width,
        "image_height": image_height,
    }

    try:
        print("========= BODHAN STAGE PROFILER ==========")
        start = time.perf_counter()
        parser = IndicOCR.from_pretrained(path=model_dir, device="cpu")
        report["parser_construction_seconds"] = round(time.perf_counter() - start, 2)
        print(f"Parser construction: {report['parser_construction_seconds']} seconds")

        print("\n[1/2] Running layout detection...")
        start = time.perf_counter()
        layout = parser.layout.detect(str(image_path))
        report["layout_seconds"] = round(time.perf_counter() - start, 2)
        report["layout_blocks"] = len(layout.blocks)
        print(f"Layout time: {report['layout_seconds']} seconds")
        print(f"Detected blocks: {report['layout_blocks']}")

        print("\n[2/2] Running text recognition...")
        start = time.perf_counter()
        result = parser.recognizer.run(str(image_path), layout)
        report["recognition_seconds"] = round(time.perf_counter() - start, 2)
        report["recognized_blocks"] = len(result.blocks)
        report["characters"] = len(result.markdown)
        print(f"Recognition time: {report['recognition_seconds']} seconds")
        print(f"Recognized blocks: {report['recognized_blocks']}")
        print(f"Characters: {report['characters']}")

        report["total_seconds"] = round(
            report["parser_construction_seconds"]
            + report["layout_seconds"]
            + report["recognition_seconds"],
            2,
        )
        report["status"] = "PASS"
        output_file = output_dir / "bodhan_stage_profile.json"
        output_file.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\nTotal measured time: {report['total_seconds']} seconds")
        print(f"Report saved: {output_file}")
    finally:
        if parser is not None:
            close = getattr(parser, "close", None)
            if not callable(close):
                raise RuntimeError(
                    "Bodhan IndicOCR instance does not expose public close(); "
                    "check the installed Bodhan package version."
                )
            close()
        print("\nProfiler finished.")


if __name__ == "__main__":
    main()
