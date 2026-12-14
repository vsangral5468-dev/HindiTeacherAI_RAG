import argparse
import gc
import json
import sys
import time
import traceback
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = ROOT.parents[1]
MODEL_DIR = WORKSPACE_ROOT / "Models" / "BodhanIndicOCR"
PDF_FILE = ROOT / "data" / "original_documents" / "Hindi_Textbook.pdf"
OUTPUT_DIR = ROOT / "data" / "processed" / "bodhan_ocr"

MANIFEST_FILE = OUTPUT_DIR / "manifest.json"
LOG_FILE = OUTPUT_DIR / "processing_log.jsonl"

DPI = 150


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, data):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )
    temp.replace(path)


def atomic_text(path, content):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(content, encoding="utf-8")
    temp.replace(path)


def write_log(event):
    event["timestamp"] = timestamp()

    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")


def load_manifest(total_pages):
    if MANIFEST_FILE.exists():
        manifest = json.loads(
            MANIFEST_FILE.read_text(encoding="utf-8")
        )

        if manifest.get("source_pdf") != str(PDF_FILE):
            raise RuntimeError("Manifest belongs to another PDF.")

        if manifest.get("dpi") != DPI:
            raise RuntimeError("Manifest DPI mismatch.")

        manifest.setdefault("pages", {})
        return manifest

    return {
        "processor_version": "2.0",
        "source_pdf": str(PDF_FILE),
        "model_dir": str(MODEL_DIR),
        "dpi": DPI,
        "total_pdf_pages": total_pages,
        "pages": {}
    }


def parse_arguments():
    parser = argparse.ArgumentParser(
        description="Bodhan OCR Batch Processor v2"
    )

    selection = parser.add_mutually_exclusive_group()

    selection.add_argument(
        "--pages",
        nargs="+",
        type=int,
        help="Specific 1-based PDF pages."
    )

    selection.add_argument(
        "--range",
        nargs=2,
        type=int,
        metavar=("START", "END"),
        help="Inclusive page range. Example: --range 1 10"
    )

    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Process only failed pages in the selected scope."
    )

    parser.add_argument(
        "--force",
        action="store_true",
        help="Reprocess completed pages in the selected scope."
    )

    parser.add_argument(
        "--plan",
        action="store_true",
        help="Show the plan without loading Bodhan."
    )

    return parser.parse_args()


def main():
    args = parse_arguments()

    if not PDF_FILE.is_file():
        raise FileNotFoundError(PDF_FILE)

    if not MODEL_DIR.is_dir():
        raise FileNotFoundError(MODEL_DIR)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    doc = pymupdf.open(PDF_FILE)

    try:
        total_pages = len(doc)
        manifest = load_manifest(total_pages)

        if args.pages:
            requested = args.pages
        elif args.range:
            start_page, end_page = args.range

            if start_page > end_page:
                raise ValueError("Range start must not exceed range end.")

            requested = list(range(start_page, end_page + 1))
        else:
            requested = list(range(1, total_pages + 1))

        if len(set(requested)) != len(requested):
            raise ValueError("Duplicate page numbers supplied.")

        invalid = [p for p in requested if p < 1 or p > total_pages]

        if invalid:
            raise ValueError(f"Invalid page numbers: {invalid}")

        pending = []

        for page_number in requested:
            record = manifest["pages"].get(str(page_number), {})
            status = record.get("status")

            if args.retry_failed:
                if status == "failed":
                    pending.append(page_number)
            elif args.force:
                pending.append(page_number)
            elif status != "completed":
                pending.append(page_number)

        print("=" * 65)
        print("BODHAN OCR BATCH PROCESSOR v2")
        print(f"PDF pages: {total_pages}")
        print(f"DPI: {DPI}")
        print(f"Requested pages: {len(requested)}")
        print(f"Already completed/skipped: {len(requested) - len(pending)}")
        print(f"Pending pages: {len(pending)}")
        print(f"Output: {OUTPUT_DIR}")
        print(f"Log: {LOG_FILE}")
        print("=" * 65)

        if args.plan:
            print("\nPROCESSING PLAN")
            print("Pages:", pending if pending else "No pending pages")
            print("No OCR model was loaded.")
            return

        if not pending:
            print("\nNo pages selected for processing.")
            return

        sys.path.insert(0, str(MODEL_DIR))
        from indic_ocr import IndicOCR

        print("\nLoading Bodhan IndicOCR on CPU...")

        model_start = time.perf_counter()

        parser = IndicOCR.from_pretrained(
            str(MODEL_DIR),
            device="cpu"
        )

        model_load_seconds = round(
            time.perf_counter() - model_start, 2
        )

        print(f"Model load time: {model_load_seconds} seconds")

        write_log({
            "event": "batch_started",
            "processor_version": "2.0",
            "requested_pages": requested,
            "pending_pages": pending,
            "dpi": DPI,
            "model_load_seconds": model_load_seconds
        })

        matrix = pymupdf.Matrix(DPI / 72, DPI / 72)

        for index, page_number in enumerate(pending, start=1):
            prefix = f"page_{page_number:04d}"
            md_file = OUTPUT_DIR / f"{prefix}.md"
            json_file = OUTPUT_DIR / f"{prefix}.json"

            print("\n" + "=" * 65)
            print(f"PAGE {page_number}/{total_pages}")
            print(f"Batch progress: {index}/{len(pending)}")

            record = {
                "status": "processing",
                "started_at": timestamp(),
                "dpi": DPI
            }

            manifest["pages"][str(page_number)] = record
            atomic_json(MANIFEST_FILE, manifest)

            page_start = time.perf_counter()
            render_seconds = None
            ocr_seconds = None

            try:
                page = doc[page_number - 1]

                render_start = time.perf_counter()
                pix = page.get_pixmap(matrix=matrix, alpha=False)
                render_seconds = round(
                    time.perf_counter() - render_start, 2
                )

                with tempfile.TemporaryDirectory(
                    prefix="bodhan_ocr_"
                ) as temp_dir:

                    image_file = Path(temp_dir) / f"{prefix}.png"
                    pix.save(str(image_file))

                    ocr_start = time.perf_counter()
                    result = parser.parse(str(image_file))
                    ocr_seconds = round(
                        time.perf_counter() - ocr_start, 2
                    )

                markdown = result.get("markdown", "")
                blocks = result.get("blocks", [])

                atomic_text(md_file, markdown)
                atomic_json(json_file, result)

                total_seconds = round(
                    time.perf_counter() - page_start, 2
                )

                record.update({
                    "status": "completed",
                    "completed_at": timestamp(),
                    "render_seconds": render_seconds,
                    "ocr_pipeline_seconds": ocr_seconds,
                    "total_seconds": total_seconds,
                    "block_count": len(blocks),
                    "character_count": len(markdown),
                    "markdown_file": md_file.name,
                    "json_file": json_file.name,
                    "error": None
                })

                print(f"Render: {render_seconds} seconds")
                print(f"OCR pipeline: {ocr_seconds} seconds")
                print(f"Total: {total_seconds} seconds")
                print(f"Blocks: {len(blocks)}")
                print(f"Characters: {len(markdown)}")
                print("SUCCESS")

                write_log({
                    "event": "page_completed",
                    "page": page_number,
                    "render_seconds": render_seconds,
                    "ocr_pipeline_seconds": ocr_seconds,
                    "total_seconds": total_seconds,
                    "blocks": len(blocks),
                    "characters": len(markdown)
                })

            except Exception as exc:
                total_seconds = round(
                    time.perf_counter() - page_start, 2
                )

                error = f"{type(exc).__name__}: {exc}"

                record.update({
                    "status": "failed",
                    "failed_at": timestamp(),
                    "render_seconds": render_seconds,
                    "ocr_pipeline_seconds": ocr_seconds,
                    "total_seconds": total_seconds,
                    "error": error,
                    "traceback": traceback.format_exc()
                })

                print("FAILED:", error)
                traceback.print_exc()

                write_log({
                    "event": "page_failed",
                    "page": page_number,
                    "total_seconds": total_seconds,
                    "error": error
                })

            finally:
                manifest["pages"][str(page_number)] = record
                atomic_json(MANIFEST_FILE, manifest)
                gc.collect()

        completed = sum(
            1 for p in manifest["pages"].values()
            if p.get("status") == "completed"
        )

        failed = sum(
            1 for p in manifest["pages"].values()
            if p.get("status") == "failed"
        )

        print("\n" + "=" * 65)
        print("BATCH SESSION FINISHED")
        print("Completed pages in manifest:", completed)
        print("Failed pages in manifest:", failed)
        print("Manifest:", MANIFEST_FILE)
        print("Log:", LOG_FILE)
        print("=" * 65)

        write_log({
            "event": "batch_finished",
            "completed_pages_in_manifest": completed,
            "failed_pages_in_manifest": failed
        })

    finally:
        doc.close()


if __name__ == "__main__":
    main()
