import argparse
import gc
import json
import sys
import tempfile
import time
import traceback
from pathlib import Path

import pymupdf

ROOT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
MODEL_DIR = Path(r"E:\AI_Workspace\Models\BodhanIndicOCR")
PDF_FILE = ROOT / "data" / "original_documents" / "Hindi_Textbook.pdf"
OUTPUT_DIR = ROOT / "data" / "processed" / "bodhan_ocr"
MANIFEST_FILE = OUTPUT_DIR / "manifest.json"

DPI = 150


def save_json_atomic(path, data):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )
    temp.replace(path)


def save_text_atomic(path, text):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(text, encoding="utf-8")
    temp.replace(path)


def load_manifest(total_pages):
    if MANIFEST_FILE.exists():
        manifest = json.loads(MANIFEST_FILE.read_text(encoding="utf-8"))

        if manifest.get("source_pdf") != str(PDF_FILE):
            raise RuntimeError("Manifest belongs to a different PDF.")

        if manifest.get("dpi") != DPI:
            raise RuntimeError("Manifest DPI differs from current DPI.")

        return manifest

    return {
        "source_pdf": str(PDF_FILE),
        "model_dir": str(MODEL_DIR),
        "dpi": DPI,
        "total_pdf_pages": total_pages,
        "pages": {}
    }


def main():
    arg_parser = argparse.ArgumentParser(
        description="Resumable Bodhan IndicOCR PDF batch processor"
    )
    arg_parser.add_argument(
        "--pages",
        nargs="+",
        type=int,
        help="Specific 1-based PDF pages to process. Default: all pages."
    )
    arg_parser.add_argument(
        "--plan",
        action="store_true",
        help="Show processing plan without loading the OCR model."
    )
    args = arg_parser.parse_args()

    if not PDF_FILE.is_file():
        raise FileNotFoundError(PDF_FILE)

    if not MODEL_DIR.is_dir():
        raise FileNotFoundError(MODEL_DIR)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    doc = pymupdf.open(PDF_FILE)

    try:
        total_pages = len(doc)
        manifest = load_manifest(total_pages)

        requested = args.pages or list(range(1, total_pages + 1))

        if len(set(requested)) != len(requested):
            raise ValueError("Duplicate page numbers were supplied.")

        invalid = [p for p in requested if p < 1 or p > total_pages]
        if invalid:
            raise ValueError(f"Invalid PDF page numbers: {invalid}")

        pending = []

        for page_number in requested:
            prefix = f"page_{page_number:04d}"
            md_file = OUTPUT_DIR / f"{prefix}.md"
            json_file = OUTPUT_DIR / f"{prefix}.json"

            record = manifest["pages"].get(str(page_number), {})

            if (
                record.get("status") == "completed"
                and md_file.is_file()
                and json_file.is_file()
            ):
                continue

            pending.append(page_number)

        print("=" * 65)
        print("BODHAN OCR BATCH PROCESSOR")
        print(f"PDF pages: {total_pages}")
        print(f"DPI: {DPI}")
        print(f"Requested pages: {len(requested)}")
        print(f"Already completed: {len(requested) - len(pending)}")
        print(f"Pending pages: {len(pending)}")
        print(f"Output: {OUTPUT_DIR}")
        print("=" * 65)

        if args.plan:
            print("\nPROCESSING PLAN")
            print("Pages:", pending if pending else "No pending pages")
            print("No OCR model was loaded.")
            return

        if not pending:
            print("\nAll requested pages are already completed.")
            return

        sys.path.insert(0, str(MODEL_DIR))
        from indic_ocr import IndicOCR

        print("\nLoading Bodhan IndicOCR on CPU...")
        parser = IndicOCR.from_pretrained(
            str(MODEL_DIR),
            device="cpu"
        )

        matrix = pymupdf.Matrix(DPI / 72, DPI / 72)

        for index, page_number in enumerate(pending, start=1):
            print("\n" + "=" * 65)
            print(f"PAGE {page_number}/{total_pages}")
            print(f"Batch progress: {index}/{len(pending)}")

            prefix = f"page_{page_number:04d}"
            md_file = OUTPUT_DIR / f"{prefix}.md"
            json_file = OUTPUT_DIR / f"{prefix}.json"

            start = time.perf_counter()

            try:
                page = doc[page_number - 1]
                pix = page.get_pixmap(matrix=matrix, alpha=False)

                with tempfile.TemporaryDirectory(prefix="bodhan_ocr_") as temp_dir:
                    image_file = Path(temp_dir) / f"{prefix}.png"
                    pix.save(str(image_file))

                    result = parser.parse(str(image_file))

                elapsed = round(time.perf_counter() - start, 2)
                markdown = result.get("markdown", "")
                blocks = result.get("blocks", [])

                save_text_atomic(md_file, markdown)
                save_json_atomic(json_file, result)

                manifest["pages"][str(page_number)] = {
                    "status": "completed",
                    "processing_seconds": elapsed,
                    "block_count": len(blocks),
                    "character_count": len(markdown),
                    "markdown_file": md_file.name,
                    "json_file": json_file.name,
                    "error": None
                }

                save_json_atomic(MANIFEST_FILE, manifest)

                print(f"SUCCESS: {elapsed} seconds")
                print(f"Blocks: {len(blocks)}")
                print(f"Characters: {len(markdown)}")

            except Exception as exc:
                elapsed = round(time.perf_counter() - start, 2)

                manifest["pages"][str(page_number)] = {
                    "status": "failed",
                    "processing_seconds": elapsed,
                    "error": f"{type(exc).__name__}: {exc}"
                }

                save_json_atomic(MANIFEST_FILE, manifest)

                print(f"FAILED: {type(exc).__name__}: {exc}")
                traceback.print_exc()

            finally:
                gc.collect()

        completed = sum(
            1 for record in manifest["pages"].values()
            if record.get("status") == "completed"
        )
        failed = sum(
            1 for record in manifest["pages"].values()
            if record.get("status") == "failed"
        )

        print("\n" + "=" * 65)
        print("BATCH SESSION FINISHED")
        print(f"Completed pages recorded: {completed}")
        print(f"Failed pages recorded: {failed}")
        print(f"Manifest: {MANIFEST_FILE}")
        print("=" * 65)

    finally:
        doc.close()


if __name__ == "__main__":
    main()
