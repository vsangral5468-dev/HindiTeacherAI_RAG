"""Manual multi-page Bodhan OCR diagnostic.

Run directly with Python. Pytest collection does not load the model or touch files.
"""

import json
import os
import sys
import time
from pathlib import Path

import fitz

__test__ = False

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL_DIR = PROJECT_ROOT.parents[1] / "Models" / "BodhanIndicOCR"
MODEL_DIR = Path(os.environ.get("BODHAN_OCR_MODEL_DIR", str(DEFAULT_MODEL_DIR)))
PDF_FILE = PROJECT_ROOT / "data" / "original_documents" / "Hindi_Textbook.pdf"
OUTPUT_DIR = PROJECT_ROOT / "data" / "ocr_test" / "bodhan_multipage_150dpi"
PAGE_NUMBERS = [1, 20, 50, 100, 150, 180]
DPI = 150


def main() -> None:
    if not PDF_FILE.is_file():
        raise FileNotFoundError(f"Input PDF not found: {PDF_FILE}")
    if not MODEL_DIR.is_dir():
        raise FileNotFoundError(
            f"Bodhan model directory not found: {MODEL_DIR}. "
            "Set BODHAN_OCR_MODEL_DIR to the actual model directory."
        )

    sys.path.insert(0, str(MODEL_DIR))
    from indic_ocr import IndicOCR

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(PDF_FILE)
    try:
        print("PDF pages:", len(doc))
        print("Loading Bodhan IndicOCR on CPU...")
        parser = IndicOCR.from_pretrained(str(MODEL_DIR), device="cpu")
        matrix = fitz.Matrix(DPI / 72, DPI / 72)

        for page_number in PAGE_NUMBERS:
            if page_number > len(doc):
                print(f"SKIPPED: PDF does not contain page {page_number}")
                continue

            print("\\n" + "=" * 65)
            print(f"PAGE {page_number} | {DPI} DPI")
            page = doc[page_number - 1]
            image_path = OUTPUT_DIR / f"page_{page_number:03d}_{DPI}dpi.png"
            page.get_pixmap(matrix=matrix, alpha=False).save(str(image_path))

            start = time.perf_counter()
            try:
                result = parser.parse(str(image_path))
                elapsed = time.perf_counter() - start
                markdown = result.get("markdown", "")
                blocks = result.get("blocks", [])
                prefix = f"page_{page_number:03d}_{DPI}dpi"
                (OUTPUT_DIR / f"{prefix}.md").write_text(markdown, encoding="utf-8")
                (OUTPUT_DIR / f"{prefix}.json").write_text(
                    json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                print(f"Time: {elapsed:.2f} seconds")
                print(f"Blocks: {len(blocks)}")
                print(f"Characters: {len(markdown)}")
                print("Preview:")
                print(markdown[:700])
            except Exception as exc:
                print(f"FAILED: {type(exc).__name__}: {exc}")
    finally:
        doc.close()

    print("\\nMULTI-PAGE BODHAN TEST FINISHED")
    print("Output:", OUTPUT_DIR)


if __name__ == "__main__":
    main()
