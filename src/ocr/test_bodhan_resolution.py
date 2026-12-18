"""Manual Bodhan OCR resolution comparison.

Run directly with Python. Importing this module during pytest collection is safe:
no model is loaded and no files or output directories are created.
"""

import json
import os
import sys
import time
from pathlib import Path

from PIL import Image

__test__ = False

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL_DIR = PROJECT_ROOT.parents[1] / "Models" / "BodhanIndicOCR"
MODEL_DIR = Path(os.environ.get("BODHAN_OCR_MODEL_DIR", str(DEFAULT_MODEL_DIR)))
INPUT_DIR = PROJECT_ROOT / "data" / "ocr_test"
OUTPUT_DIR = INPUT_DIR / "bodhan_resolution_comparison"
IMAGES = [
    INPUT_DIR / "page_020_150dpi.png",
    INPUT_DIR / "page_020.png",
]


def main() -> None:
    if not MODEL_DIR.is_dir():
        raise FileNotFoundError(
            f"Bodhan model directory not found: {MODEL_DIR}. "
            "Set BODHAN_OCR_MODEL_DIR to the actual model directory."
        )
    missing = [str(image) for image in IMAGES if not image.is_file()]
    if missing:
        raise FileNotFoundError("Missing OCR input image(s): " + ", ".join(missing))

    sys.path.insert(0, str(MODEL_DIR))
    from indic_ocr import IndicOCR

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    print("Loading Bodhan IndicOCR on CPU...")
    parser = IndicOCR.from_pretrained(str(MODEL_DIR), device="cpu")

    for image_path in IMAGES:
        with Image.open(image_path) as image:
            width, height = image.size

        print("\\n" + "=" * 60)
        print(f"Processing: {image_path.name}")
        print(f"Resolution: {width} x {height}")
        start = time.perf_counter()
        result = parser.parse(str(image_path))
        elapsed = time.perf_counter() - start

        markdown = result.get("markdown", "")
        prefix = image_path.stem
        markdown_file = OUTPUT_DIR / f"{prefix}.md"
        json_file = OUTPUT_DIR / f"{prefix}.json"
        markdown_file.write_text(markdown, encoding="utf-8")
        json_file.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

        print(f"Time: {elapsed:.2f} seconds")
        print(f"Blocks: {len(result.get('blocks', []))}")
        print(f"Markdown: {markdown_file}")
        print(f"JSON: {json_file}")
        print("\\nOCR PREVIEW:")
        print(markdown[:2000])

    print("\\nBODHAN RESOLUTION TEST COMPLETED")


if __name__ == "__main__":
    main()
