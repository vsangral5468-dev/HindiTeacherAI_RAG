from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from common import OUTPUT_ROOT, PROJECT_ROOT, atomic_write_json, load_registered_documents, safe_document_folder_name, sha256_file, utc_now

ALGORITHM_VERSION = "visual-region-analysis-v1.0"
DOCUMENTS = {
    "all": ["DOC_CHEMISTRY_001", "DOC_ENGLISH_001"],
    "chemistry": ["DOC_CHEMISTRY_001"],
    "english": ["DOC_ENGLISH_001"],
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify visual-region analysis outputs and source provenance.")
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
    checks: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    roles: dict[str, int] = {}

    for document_id in document_ids:
        document = documents[document_id]
        source_hash = sha256_file(document["pdf_path"])
        doc_root = OUTPUT_ROOT / safe_document_folder_name(document_id) / "visual_region_analysis_v1"
        manifest_path = doc_root / "analysis_manifest.json"
        region_manifest_path = OUTPUT_ROOT / safe_document_folder_name(document_id) / "visual_regions_v1" / "manifest.json"
        if source_hash != document["sha256"]:
            failures.append({"document_id": document_id, "error": "Source PDF no longer matches registry hash"})
            continue
        if not manifest_path.is_file() or not region_manifest_path.is_file():
            failures.append({"document_id": document_id, "error": "Analysis or source region manifest missing"})
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            source_manifest = json.loads(region_manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            failures.append({"document_id": document_id, "error": f"Cannot parse manifest: {exc}"})
            continue
        if manifest.get("schema_version") != ALGORITHM_VERSION or manifest.get("source_pdf_sha256") != source_hash:
            failures.append({"document_id": document_id, "error": "Analysis manifest schema or source hash mismatch"})
            continue
        if source_manifest.get("source_pdf_sha256") != source_hash:
            failures.append({"document_id": document_id, "error": "Source visual-region manifest hash mismatch"})
            continue

        for page_key, page_record in manifest.get("pages", {}).items():
            page_number = int(page_key)
            check = {"document_id": document_id, "pdf_page_number": page_number, "passed": False, "regions_checked": 0}
            try:
                if page_record.get("status") != "completed":
                    raise RuntimeError("Analysis page status is not completed")
                src_page_record = source_manifest.get("pages", {}).get(str(page_number))
                if not src_page_record or src_page_record.get("status") != "completed":
                    raise RuntimeError("Source visual-region page is missing or incomplete")
                src_page_path = PROJECT_ROOT / src_page_record["page_manifest_path"]
                if not src_page_path.is_file():
                    raise FileNotFoundError("Source page-region manifest is missing")
                src_page = json.loads(src_page_path.read_text(encoding="utf-8"))
                page_analysis_path = PROJECT_ROOT / page_record["page_analysis_path"]
                if not page_analysis_path.is_file():
                    raise FileNotFoundError("Page analysis JSON is missing")
                if sha256_file(page_analysis_path) != page_record.get("page_analysis_sha256"):
                    raise RuntimeError("Page analysis SHA-256 mismatch")
                page_analysis = json.loads(page_analysis_path.read_text(encoding="utf-8"))
                if page_analysis.get("source_pdf_sha256") != source_hash or int(page_analysis.get("pdf_page_number", -1)) != page_number:
                    raise RuntimeError("Page analysis provenance mismatch")
                if page_analysis.get("source_page_regions_manifest_sha256") != sha256_file(src_page_path):
                    raise RuntimeError("Source page-region manifest hash mismatch")
                expected_regions = {str(r.get("region_id")): r for r in src_page.get("regions", [])}
                observed_regions = page_analysis.get("regions", [])
                if len(observed_regions) != len(expected_regions) or len(observed_regions) != int(page_record.get("analyzed_region_count", -1)):
                    raise RuntimeError("Analysis region count does not match source regions")
                for item in observed_regions:
                    region_id = str(item.get("region_id"))
                    source_region = expected_regions.get(region_id)
                    if source_region is None:
                        raise RuntimeError(f"Unknown region ID in analysis: {region_id}")
                    if source_region.get("crop_sha256") != item.get("crop_sha256"):
                        raise RuntimeError(f"Crop SHA mismatch for region {region_id}")
                    crop_path = PROJECT_ROOT / source_region["crop_path"]
                    if not crop_path.is_file() or sha256_file(crop_path) != item.get("crop_sha256"):
                        raise RuntimeError(f"Source crop missing or hash mismatch for region {region_id}")
                    analysis_path = PROJECT_ROOT / item["analysis_path"]
                    if not analysis_path.is_file() or sha256_file(analysis_path) != item.get("analysis_sha256"):
                        raise RuntimeError(f"Region analysis file missing or hash mismatch for {region_id}")
                    analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
                    if analysis.get("schema_version") != ALGORITHM_VERSION:
                        raise RuntimeError(f"Region analysis schema mismatch for {region_id}")
                    if analysis.get("source_pdf_sha256") != source_hash or analysis.get("crop_sha256") != item.get("crop_sha256"):
                        raise RuntimeError(f"Region provenance mismatch for {region_id}")
                    if analysis.get("region_id") != region_id or int(analysis.get("pdf_page_number", -1)) != page_number:
                        raise RuntimeError(f"Region identity mismatch for {region_id}")
                    if analysis.get("text_association", {}).get("ocr_performed") is not False:
                        raise RuntimeError("This batch must not claim OCR was performed")
                    if analysis.get("heuristic_classification", {}).get("classification_is_heuristic") is not True:
                        raise RuntimeError("Classification must be explicitly marked heuristic")
                    role = analysis.get("heuristic_classification", {}).get("candidate_visual_role", "unknown")
                    roles[role] = roles.get(role, 0) + 1
                    check["regions_checked"] += 1
                check["passed"] = True
            except Exception as exc:
                check["error"] = f"{type(exc).__name__}: {exc}"
                failures.append(check.copy())
            checks.append(check)

    report = {
        "schema_version": "visual-region-analysis-verification-v1.0",
        "verified_at": utc_now(),
        "documents": document_ids,
        "pages_checked": len(checks),
        "pages_passed": sum(1 for c in checks if c.get("passed")),
        "regions_checked": sum(c.get("regions_checked", 0) for c in checks),
        "candidate_role_counts": roles,
        "failures": failures,
        "registry_modified": False,
        "original_pdfs_modified": False,
        "renders_modified": False,
        "visual_region_v1_modified": False,
        "v1_outputs_modified": False,
        "qdrant_modified": False,
        "ocr_performed": False,
        "vlm_performed": False,
        "status": "passed" if checks and not failures else "failed",
    }
    out_dir = OUTPUT_ROOT / "region_analysis_verification"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"region_analysis_verification_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    atomic_write_json(out_path, report)
    print("=" * 76)
    print("VISUAL REGION ANALYSIS INTEGRITY VERIFICATION")
    print(f"Pages checked:  {report['pages_checked']}")
    print(f"Pages passed:   {report['pages_passed']}")
    print(f"Regions checked:{report['regions_checked']:>5}")
    print(f"Failures:       {len(failures)}")
    print(f"Role hints:     {roles}")
    print(f"Status:         {report['status'].upper()}")
    print(f"Report:         {out_path}")
    print("Registry / PDFs / renders / V1 / Qdrant: UNCHANGED")
    print("OCR / VLM: NOT RUN")
    print("=" * 76)
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
