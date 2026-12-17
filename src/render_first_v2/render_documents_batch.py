from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from common import (
    OUTPUT_ROOT,
    PROJECT_ROOT,
    atomic_write_json,
    load_pymupdf,
    load_registered_documents,
    relative_to_project,
    sha256_file,
    utc_now,
)
from run_pilot import CHEMISTRY_ID, ENGLISH_ID, inspect_page, render_one_page

DOCUMENTS = {
    "chemistry": CHEMISTRY_ID,
    "english": ENGLISH_ID,
}
DEFAULT_DPI = 300


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Render every page of the registered English and Chemistry PDFs "
            "using the Render-First V2 pipeline. Existing verified pages are resumed."
        )
    )
    parser.add_argument("--dpi", type=int, default=DEFAULT_DPI)
    parser.add_argument(
        "--document",
        choices=("all", "chemistry", "english"),
        default="all",
        help="Legacy alias for the original Chemistry/English selection.",
    )
    parser.add_argument(
        "--document-id",
        action="append",
        default=None,
        help="Registered stable document ID from htdoc.documents; repeat to process multiple IDs.",
    )
    parser.add_argument(
        "--start-page", type=int, default=1,
        help="First 1-based PDF page to process for each selected document.",
    )
    parser.add_argument(
        "--end-page", type=int, default=None,
        help="Optional last 1-based PDF page to process for each selected document.",
    )
    parser.add_argument(
        "--force", action="store_true",
        help="Re-render even pages whose existing V2 image and metadata are valid.",
    )
    parser.add_argument(
        "--plan-only", action="store_true",
        help="Validate sources and profile page counts without writing rendered outputs.",
    )
    return parser.parse_args()


def build_document_ids(selection: str, explicit_ids: list[str] | None = None) -> list[str]:
    if explicit_ids:
        ids = list(dict.fromkeys(str(value).strip() for value in explicit_ids))
        if any(not value for value in ids):
            raise ValueError("--document-id values must be non-empty.")
        if selection != "all":
            raise ValueError("Use either --document-id or the legacy --document selector, not both.")
        return ids
    if selection == "all":
        return [CHEMISTRY_ID, ENGLISH_ID]
    return [DOCUMENTS[selection]]


def main() -> int:
    args = parse_args()
    if not 150 <= args.dpi <= 600:
        raise ValueError("DPI must be between 150 and 600.")
    if args.start_page < 1:
        raise ValueError("--start-page must be at least 1.")
    if args.end_page is not None and args.end_page < args.start_page:
        raise ValueError("--end-page must be greater than or equal to --start-page.")

    document_ids = build_document_ids(args.document, args.document_id)
    documents = load_registered_documents(document_ids)
    pymupdf = load_pymupdf()

    print("=" * 78)
    print("HINDITEACHERAI_RAG — RENDER-FIRST V2 FULL DOCUMENT BATCH")
    print(f"Project:    {PROJECT_ROOT}")
    print(f"Output:     {OUTPUT_ROOT}")
    print(f"Documents:  {', '.join(document_ids)}")
    print(f"DPI:        {args.dpi}")
    print(f"Mode:       {'PLAN ONLY' if args.plan_only else ('FORCE' if args.force else 'RESUME')}")
    print("=" * 78)

    preflight: dict[str, dict[str, Any]] = {}
    pdf_handles: dict[str, Any] = {}
    try:
        # Full preflight runs before any output is written.
        for document_id in document_ids:
            document = documents[document_id]
            source_pdf: Path = document["pdf_path"]
            if not source_pdf.is_file():
                raise FileNotFoundError(source_pdf)

            actual_hash = sha256_file(source_pdf)
            if actual_hash != document["sha256"]:
                raise RuntimeError(
                    f"Source PDF hash does not match registry for {document['filename']}. "
                    "No batch output has been started."
                )

            pdf = pymupdf.open(source_pdf)
            actual_page_count = len(pdf)
            if actual_page_count != int(document["page_count"]):
                pdf.close()
                raise RuntimeError(
                    f"Page count mismatch for {document['filename']}: "
                    f"registry={document['page_count']} actual={actual_page_count}"
                )

            last_page = args.end_page or actual_page_count
            if args.start_page > actual_page_count:
                pdf.close()
                raise ValueError(
                    f"Start page {args.start_page} is outside {document['filename']} "
                    f"({actual_page_count} pages)."
                )
            if last_page > actual_page_count:
                pdf.close()
                raise ValueError(
                    f"End page {last_page} is outside {document['filename']} "
                    f"({actual_page_count} pages)."
                )

            pdf_handles[document_id] = pdf
            preflight[document_id] = {
                "filename": document["filename"],
                "source_pdf": relative_to_project(source_pdf),
                "source_pdf_sha256": actual_hash,
                "registered_page_count": int(document["page_count"]),
                "selected_start_page": args.start_page,
                "selected_end_page": last_page,
                "selected_page_count": last_page - args.start_page + 1,
            }
            print(
                f"PREFLIGHT OK | {document_id} | {document['filename']} | "
                f"pages={len(pdf)} | selected={args.start_page}-{last_page}"
            )

        total_pages = sum(item["selected_page_count"] for item in preflight.values())
        print(f"\nTOTAL PAGES IN THIS BATCH: {total_pages}")

        if args.plan_only:
            print("PLAN ONLY: no page images, manifests or reports were written.")
            return 0

        report: dict[str, Any] = {
            "schema_version": "render-first-v2-full-document-batch-1.0",
            "run_started_at": utc_now(),
            "project_root": str(PROJECT_ROOT),
            "output_root": relative_to_project(OUTPUT_ROOT),
            "dpi": args.dpi,
            "mode": "force" if args.force else "resume",
            "preflight": preflight,
            "page_results": [],
            "failures": [],
            "database_modified": False,
            "source_pdfs_modified": False,
            "v1_outputs_modified": False,
        }

        for document_id in document_ids:
            document = documents[document_id]
            pdf = pdf_handles[document_id]
            start_page = preflight[document_id]["selected_start_page"]
            end_page = preflight[document_id]["selected_end_page"]

            print(f"\n--- PROCESSING {document_id}: pages {start_page}-{end_page} ---")
            for page_number in range(start_page, end_page + 1):
                try:
                    page = pdf[page_number - 1]
                    profile = inspect_page(page)
                    reason = "Full-document render-first batch; original PDF page is visual ground truth."
                    result = render_one_page(
                        pymupdf=pymupdf,
                        document=document,
                        page_number=page_number,
                        reason=reason,
                        profile=profile,
                        dpi=args.dpi,
                        force=args.force,
                    )
                    report["page_results"].append({
                        "document_id": document_id,
                        "pdf_page_number": page_number,
                        **result,
                    })
                except Exception as exc:
                    failure = {
                        "document_id": document_id,
                        "pdf_page_number": page_number,
                        "error_type": type(exc).__name__,
                        "error": str(exc),
                    }
                    report["failures"].append(failure)
                    print(
                        f"FAILED {document_id} page {page_number}: "
                        f"{type(exc).__name__}: {exc}",
                        file=sys.stderr,
                    )

        report["run_finished_at"] = utc_now()
        report["pages_requested"] = total_pages
        report["pages_recorded"] = len(report["page_results"])
        report["pages_newly_rendered"] = sum(
            1 for row in report["page_results"] if not row.get("resumed", False)
        )
        report["pages_resumed"] = sum(
            1 for row in report["page_results"] if row.get("resumed", False)
        )
        report["status"] = "completed" if not report["failures"] else "partial"

        report_dir = OUTPUT_ROOT / "batch_runs"
        report_dir.mkdir(parents=True, exist_ok=True)
        report_path = report_dir / f"document_batch_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        atomic_write_json(report_path, report)

        print("\n" + "=" * 78)
        print(f"BATCH STATUS:       {report['status'].upper()}")
        print(f"Pages requested:    {report['pages_requested']}")
        print(f"Pages recorded:     {report['pages_recorded']}")
        print(f"Newly rendered:     {report['pages_newly_rendered']}")
        print(f"Resumed/verified:   {report['pages_resumed']}")
        print(f"Failures:           {len(report['failures'])}")
        print(f"Batch report:       {report_path}")
        print("Registry database:  UNCHANGED")
        print("Original PDFs:      UNCHANGED")
        print("V1 extraction:      UNCHANGED")
        print("=" * 78)
        return 0 if report["status"] == "completed" else 2

    finally:
        for pdf in pdf_handles.values():
            try:
                pdf.close()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
