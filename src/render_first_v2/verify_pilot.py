from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from common import (
    OUTPUT_ROOT,
    PROJECT_ROOT,
    atomic_write_json,
    load_registered_documents,
    relative_to_project,
    sha256_file,
    utc_now,
)


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    if not OUTPUT_ROOT.is_dir():
        print(f"No V2 output directory found: {OUTPUT_ROOT}")
        return 2

    # Resolve stable database IDs from manifests. Folder names are sanitized
    # for Windows and are not necessarily equal to the stable document key.
    manifest_by_id = {}
    for doc_root in sorted(path for path in OUTPUT_ROOT.iterdir() if path.is_dir()):
        manifest_path = doc_root / "manifest.json"
        if not manifest_path.is_file():
            continue
        try:
            manifest = read_json(manifest_path)
        except Exception as exc:
            print(f"Skipping unreadable manifest {manifest_path}: {exc}")
            continue
        document_id = str(manifest.get("document_id") or "").strip()
        if document_id:
            manifest_by_id[document_id] = (doc_root, manifest)

    if not manifest_by_id:
        print("No document render manifests found.")
        return 2

    document_ids = sorted(manifest_by_id)
    documents = load_registered_documents(document_ids)
    checks = []
    failures = []

    for document_id in document_ids:
        doc_root, manifest = manifest_by_id[document_id]
        document = documents[document_id]
        actual_source_hash = sha256_file(document["pdf_path"])
        if actual_source_hash != document["sha256"]:
            failures.append({"document_id": document_id, "error": "Source PDF hash no longer matches registry"})
            continue
        if manifest.get("source_pdf_sha256") != actual_source_hash:
            failures.append({"document_id": document_id, "error": "Manifest source hash mismatch"})
            continue

        pages = manifest.get("pages", {})
        for page_key, record in pages.items():
            page_number = int(page_key)
            if record.get("status") != "completed":
                failures.append({
                    "document_id": document_id,
                    "pdf_page_number": page_number,
                    "error": f"Manifest status is {record.get('status')!r}",
                })
                continue

            image_path = PROJECT_ROOT / record.get("image_path", "")
            metadata_path = PROJECT_ROOT / record.get("metadata_path", "")
            if not image_path.is_file() or not metadata_path.is_file():
                failures.append({
                    "document_id": document_id,
                    "pdf_page_number": page_number,
                    "error": "Rendered image or page metadata file is missing",
                })
                continue

            try:
                metadata = read_json(metadata_path)
                image_hash = sha256_file(image_path)
                render = metadata["render"]
                rect = metadata["page_rect_points"]
                expected_width = round((rect[2] - rect[0]) * render["dpi"] / 72.0)
                expected_height = round((rect[3] - rect[1]) * render["dpi"] / 72.0)
                width = int(render["image_width_px"])
                height = int(render["image_height_px"])

                page_checks = {
                    "document_id": document_id,
                    "pdf_page_number": page_number,
                    "image_path": relative_to_project(image_path),
                    "metadata_path": relative_to_project(metadata_path),
                    "image_sha256_matches": image_hash == render["image_sha256"] == record["image_sha256"],
                    "source_hash_matches": metadata["source_pdf_sha256"] == actual_source_hash,
                    "dpi_matches_manifest": render["dpi"] == manifest["dpi"],
                    "RGB_without_alpha": render["colorspace"] == "RGB" and render["alpha"] is False,
                    "page_number_matches": metadata["pdf_page_number"] == page_number,
                    "full_page_dimensions_match": abs(width - expected_width) <= 2 and abs(height - expected_height) <= 2,
                    "embedded_images_extracted": metadata["visual_components"].get("embedded_images_extracted"),
                    "native_text_duplicated": metadata["native_text"].get("full_text_duplicated_here"),
                }
                passed = (
                    page_checks["image_sha256_matches"]
                    and page_checks["source_hash_matches"]
                    and page_checks["dpi_matches_manifest"]
                    and page_checks["RGB_without_alpha"]
                    and page_checks["page_number_matches"]
                    and page_checks["full_page_dimensions_match"]
                    and page_checks["embedded_images_extracted"] is False
                    and page_checks["native_text_duplicated"] is False
                )
                page_checks["passed"] = passed
                checks.append(page_checks)
                if not passed:
                    failures.append({
                        "document_id": document_id,
                        "pdf_page_number": page_number,
                        "error": "One or more page integrity checks failed",
                        "checks": page_checks,
                    })
            except Exception as exc:
                failures.append({
                    "document_id": document_id,
                    "pdf_page_number": page_number,
                    "error": f"Unable to verify page output: {type(exc).__name__}: {exc}",
                })

    report = {
        "schema_version": "render-first-v2-verification-1.1",
        "verified_at": utc_now(),
        "output_root": relative_to_project(OUTPUT_ROOT),
        "pages_checked": len(checks),
        "passed_pages": sum(1 for item in checks if item["passed"]),
        "failed_checks": failures,
        "page_checks": checks,
        "database_modified": False,
        "source_pdfs_modified": False,
        "v1_outputs_modified": False,
        "status": "passed" if not failures and checks else "failed",
    }
    report_dir = OUTPUT_ROOT / "verification"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"verification_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    atomic_write_json(report_path, report)

    print("=" * 70)
    print("RENDER-FIRST V2 PILOT VERIFICATION")
    print(f"Pages checked: {report['pages_checked']}")
    print(f"Pages passed:  {report['passed_pages']}")
    print(f"Failures:      {len(failures)}")
    print(f"Status:        {report['status'].upper()}")
    print(f"Report:        {report_path}")
    print("Database:      UNCHANGED")
    print("Original PDFs: UNCHANGED")
    print("V1 data:       UNCHANGED")
    print("=" * 70)
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
