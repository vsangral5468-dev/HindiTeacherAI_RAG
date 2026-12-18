"""Manual Tesseract Hindi OCR diagnostic.

Run directly with Python. Configure Tesseract through TESSERACT_CMD and,
optionally, TESSERACT_TESSDATA_DIR environment variables.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pymupdf

__test__ = False

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PDF = PROJECT_ROOT / "data" / "original_documents" / "Hindi_Textbook.pdf"
OUT = PROJECT_ROOT / "data" / "processed" / "ocr_test"
PAGE_NUMBERS = [2, 20]


def main() -> None:
    if not PDF.is_file():
        raise FileNotFoundError(f"Input PDF not found: {PDF}")

    tesseract_value = os.environ.get("TESSERACT_CMD") or shutil.which("tesseract")
    if not tesseract_value:
        raise FileNotFoundError(
            "Tesseract executable was not found. Install Tesseract or set TESSERACT_CMD."
        )
    tesseract = Path(tesseract_value)
    if not tesseract.is_file():
        raise FileNotFoundError(f"Tesseract executable not found: {tesseract}")

    tessdata_value = os.environ.get("TESSERACT_TESSDATA_DIR")
    tessdata = Path(tessdata_value) if tessdata_value else None
    if tessdata is not None and not tessdata.is_dir():
        raise FileNotFoundError(f"Tesseract tessdata directory not found: {tessdata}")

    OUT.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(PDF) as doc:
        for page_no in PAGE_NUMBERS:
            if page_no > len(doc):
                print(f"Skipping missing PDF page {page_no}")
                continue

            print(f"\\nProcessing page {page_no}...")
            page = doc[page_no - 1]
            image = OUT / f"page_{page_no}.png"
            text_file = OUT / f"page_{page_no}_ocr.txt"
            page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False).save(str(image))

            command = [
                str(tesseract), str(image), "stdout",
                "-l", "hin+eng", "--psm", "3",
            ]
            if tessdata is not None:
                command.extend(["--tessdata-dir", str(tessdata)])

            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if result.returncode != 0:
                print("OCR ERROR:", result.stderr)
                continue

            text_file.write_text(result.stdout, encoding="utf-8")
            print("Characters:", len(result.stdout))
            print("Saved:", text_file)
            print("\\nOCR PREVIEW:")
            print(result.stdout[:1500])

    print("\\nOCR TEST FINISHED")


if __name__ == "__main__":
    main()
