from __future__ import annotations

import argparse
import json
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
    safe_document_folder_name,
    utc_now,
)

ALGORITHM_VERSION = "visual-regions-v1.0"
CHEMISTRY_ID = "DOC_CHEMISTRY_001"
ENGLISH_ID = "DOC_ENGLISH_001"
DOCUMENTS = {"all": [CHEMISTRY_ID, ENGLISH_ID], "chemistry": [CHEMISTRY_ID], "english": [ENGLISH_ID]}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify Render-First V2 visual-region crops and provenance.")
    parser.add_argument("--document", choices=("all", "chemistry", "english"), default="all",
                        help="Legacy alias for the original Chemistry/English selection.")
    parser.add_argument("--document-id", action="append", default=None,
                        help="Registered stable document ID from htdoc.documents; repeat for multiple IDs.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.document_id:
        if args.document != "all":
            raise ValueError("Use either --document-id or the legacy --document selector, not both.")
        document_ids = list(dict.fromkeys(value.strip() for value in args.document_id))
        if any(not value for value in document_ids):
            raise ValueError("--document-id values must be non-empty.")
    else:
        document_ids = DOCUMENTS[args.document]
    documents = load_registered_documents(document_ids)
    pymupdf = load_pymupdf()
    checks: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []

    for document_id in document_ids:
        document = documents[document_id]
        doc_root = OUTPUT_ROOT / safe_document_folder_name(document_id) / "visual_regions_v1"
        manifest_path = doc_root / "manifest.json"
        if not manifest_path.is_file():
            failures.append({"document_id": document_id, "error": "Visual-region manifest is missing"})
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            failures.append({"document_id": document_id, "error": f"Manifest cannot be read: {exc}"})
            continue
        if manifest.get("schema_version") != ALGORITHM_VERSION:
            failures.append({"document_id": document_id, "error": "Algorithm version mismatch"})
            continue
        source_hash = sha256_file(document["pdf_path"])
        if source_hash != document["sha256"] or manifest.get("source_pdf_sha256") != source_hash:
            failures.append({"document_id": document_id, "error": "Source PDF hash mismatch"})
            continue
        pages = manifest.get("pages", {})
        if not pages:
            failures.append({"document_id": document_id, "error": "No page records in visual-region manifest"})
            continue

        for page_key, page_record in pages.items():
            page_number = int(page_key)
            page_check = {
                "document_id": document_id,
                "pdf_page_number": page_number,
                "page_manifest_status": page_record.get("status"),
                "region_records_checked": 0,
                "passed": False,
            }
            try:
                if page_record.get("status") != "completed":
                    raise RuntimeError("Page manifest status is not completed")
                page_manifest_path = PROJECT_ROOT / page_record["page_manifest_path"]
                if not page_manifest_path.is_file():
                    raise FileNotFoundError(f"Page-region manifest missing: {page_manifest_path}")
                page_detail = json.loads(page_manifest_path.read_text(encoding="utf-8"))
                if int(page_detail.get("pdf_page_number", -1)) != page_number:
                    raise RuntimeError("PDF page number mismatch in page-region manifest")
                if page_detail.get("source_pdf_sha256") != source_hash:
                    raise RuntimeError("Page-region manifest source hash mismatch")

                full_image = PROJECT_ROOT / page_detail["full_page_image_path"]
                full_meta_path = PROJECT_ROOT / page_detail["full_page_metadata_path"]
                if not full_image.is_file() or not full_meta_path.is_file():
                    raise FileNotFoundError("Full-page render or its metadata is missing")
                full_meta = json.loads(full_meta_path.read_text(encoding="utf-8"))
                full_hash = sha256_file(full_image)
                if full_hash != page_detail.get("full_page_image_sha256"):
                    raise RuntimeError("Full-page render hash mismatch")
                if full_hash != full_meta.get("render", {}).get("image_sha256"):
                    raise RuntimeError("Full-page metadata image hash mismatch")
                if full_meta.get("source_pdf_sha256") != source_hash:
                    raise RuntimeError("Full-page metadata source hash mismatch")
                if full_meta.get("pdf_page_number") != page_number:
                    raise RuntimeError("Full-page metadata page number mismatch")
                if int(full_meta.get("render", {}).get("dpi", 0)) != int(manifest.get("dpi", 0)):
                    raise RuntimeError("Full-page render DPI differs from region manifest")

                regions = page_detail.get("regions", [])
                if len(regions) != int(page_record.get("region_count", -1)):
                    raise RuntimeError("Region count differs between manifests")
                page_rect = full_meta.get("page_rect_points", [])
                for region in regions:
                    crop_path = PROJECT_ROOT / region["crop_path"]
                    region_meta_path = PROJECT_ROOT / region["metadata_path"]
                    if not crop_path.is_file() or not region_meta_path.is_file():
                        raise FileNotFoundError(f"Region crop or metadata missing: {region.get('region_id')}")
                    region_meta = json.loads(region_meta_path.read_text(encoding="utf-8"))
                    crop_hash = sha256_file(crop_path)
                    if crop_hash != region.get("crop_sha256") or crop_hash != region_meta.get("crop_sha256"):
                        raise RuntimeError(f"Crop hash mismatch: {region.get('region_id')}")
                    if region_meta.get("algorithm_version") != ALGORITHM_VERSION:
                        raise RuntimeError("Region metadata algorithm version mismatch")
                    if region_meta.get("document_id") != document_id:
                        raise RuntimeError("Region metadata document ID mismatch")
                    if int(region_meta.get("pdf_page_number", -1)) != page_number:
                        raise RuntimeError("Region metadata page number mismatch")
                    if region_meta.get("source_pdf_sha256") != source_hash:
                        raise RuntimeError("Region metadata source PDF hash mismatch")
                    if region_meta.get("full_page_image_sha256") != full_hash:
                        raise RuntimeError("Region metadata full-page image hash mismatch")
                    bbox = region_meta.get("bbox_crop_points", [])
                    if len(page_rect) != 4 or len(bbox) != 4:
                        raise RuntimeError("Page or crop bounding box is malformed")
                    if not (page_rect[0] <= bbox[0] < bbox[2] <= page_rect[2] and page_rect[1] <= bbox[1] < bbox[3] <= page_rect[3]):
                        raise RuntimeError("Crop bounding box is outside original PDF page bounds")
                    pix = pymupdf.Pixmap(str(crop_path))
                    if pix.width != int(region_meta.get("crop_width_px", -1)) or pix.height != int(region_meta.get("crop_height_px", -1)):
                        raise RuntimeError("Crop pixel dimensions do not match region metadata")
                    if pix.n != 3 or pix.alpha:
                        raise RuntimeError("Crop is not opaque RGB")
                    if int(region_meta.get("dpi", 0)) != int(manifest.get("dpi", 0)):
                        raise RuntimeError("Crop DPI differs from visual-region manifest")
                    page_check["region_records_checked"] += 1

                page_check["full_page_image_hash_matches"] = True
                page_check["region_count_matches"] = True
                page_check["passed"] = True
            except Exception as exc:
                page_check["error"] = f"{type(exc).__name__}: {exc}"
                failures.append(page_check.copy())
            checks.append(page_check)

    report = {
        "schema_version": "visual-regions-verification-1.0",
        "verified_at": utc_now(),
        "documents": document_ids,
        "pages_checked": len(checks),
        "pages_passed": sum(1 for row in checks if row.get("passed")),
        "regions_checked": sum(row.get("region_records_checked", 0) for row in checks),
        "failures": failures,
        "database_modified": False,
        "original_pdfs_modified": False,
        "full_page_renders_modified": False,
        "v1_outputs_modified": False,
        "qdrant_modified": False,
        "status": "passed" if checks and not failures else "failed",
    }
    report_dir = OUTPUT_ROOT / "region_verification"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"visual_regions_verification_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    atomic_write_json(report_path, report)

    print("=" * 72)
    print("VISUAL REGION INTEGRITY VERIFICATION")
    print(f"Pages checked:  {report['pages_checked']}")
    print(f"Pages passed:   {report['pages_passed']}")
    print(f"Regions checked:{report['regions_checked']:>5}")
    print(f"Failures:       {len(failures)}")
    print(f"Status:         {report['status'].upper()}")
    print(f"Report:         {report_path}")
    print("Registry:       UNCHANGED")
    print("Original PDFs:  UNCHANGED")
    print("Full renders:   UNCHANGED")
    print("V1 / Qdrant:    UNCHANGED")
    print("=" * 72)
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
