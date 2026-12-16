from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from common import OUTPUT_ROOT, PROJECT_ROOT, atomic_write_json, load_registered_documents, relative_to_project, sha256_file, utc_now

ENGINE_VERSION = "bodhan-region-ocr-v1.0"
CHEMISTRY_ID = "DOC_CHEMISTRY_001"
ENGLISH_ID = "DOC_ENGLISH_001"
DOCUMENTS = {"all": [CHEMISTRY_ID, ENGLISH_ID], "chemistry": [CHEMISTRY_ID], "english": [ENGLISH_ID]}
PILOT_PAGES = {CHEMISTRY_ID: [12, 4], ENGLISH_ID: [21]}


def load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise TypeError(f"Expected JSON object: {path}")
    return data


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify Bodhan OCR outputs for render-first visual regions.")
    parser.add_argument("--document", choices=("all", "chemistry", "english"), default="all")
    parser.add_argument("--pilot", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    document_ids = DOCUMENTS[args.document]
    documents = load_registered_documents(document_ids)
    checked = 0
    passed = 0
    failures: list[dict[str, str]] = []
    counts: Counter[str] = Counter()

    for doc_id in document_ids:
        document = documents[doc_id]
        out_root = OUTPUT_ROOT / doc_id / "visual_region_ocr_v1"
        manifest_path = out_root / "ocr_manifest.json"
        if not manifest_path.is_file():
            failures.append({"document_id": doc_id, "path": relative_to_project(manifest_path), "error": "OCR manifest missing"})
            continue
        try:
            manifest = load_json(manifest_path)
            if manifest.get("schema_version") != ENGINE_VERSION:
                raise RuntimeError("OCR manifest schema mismatch")
            if manifest.get("source_pdf_sha256") != document["sha256"]:
                raise RuntimeError("OCR manifest source PDF hash mismatch")
            if not document["pdf_path"].is_file() or sha256_file(document["pdf_path"]) != document["sha256"]:
                raise RuntimeError("Registered source PDF missing or hash mismatch")
        except Exception as exc:
            failures.append({"document_id": doc_id, "path": relative_to_project(manifest_path), "error": f"{type(exc).__name__}: {exc}"})
            continue

        page_numbers = PILOT_PAGES[doc_id] if args.pilot else sorted({int(k.split(":", 1)[0]) for k in manifest.get("regions", {}) if ":" in k})
        if args.pilot and not any(key.split(":", 1)[0] in {str(p) for p in page_numbers} for key in manifest.get("regions", {})):
            failures.append({"document_id": doc_id, "path": relative_to_project(manifest_path), "error": "No pilot OCR records found"})
            continue

        for key, item in manifest.get("regions", {}).items():
            try:
                page_part, region_id = key.split(":", 1)
                page_number = int(page_part)
            except Exception:
                failures.append({"document_id": doc_id, "path": relative_to_project(manifest_path), "error": f"Malformed manifest key: {key}"})
                continue
            if page_number not in page_numbers:
                continue
            if item.get("status") != "completed":
                failures.append({"document_id": doc_id, "path": relative_to_project(manifest_path), "error": f"Region {key} status is {item.get('status')}"})
                continue
            checked += 1
            try:
                json_path = PROJECT_ROOT / item["ocr_json_path"]
                md_path = PROJECT_ROOT / item["markdown_path"]
                crop_path = PROJECT_ROOT / item["crop_path"]
                analysis_path = PROJECT_ROOT / item["analysis_path"]
                for path in (json_path, md_path, crop_path, analysis_path):
                    if not path.is_file():
                        raise FileNotFoundError(path)
                if sha256_file(json_path) != item["ocr_json_sha256"]:
                    raise RuntimeError("OCR JSON SHA-256 mismatch")
                if sha256_file(md_path) != item["markdown_sha256"]:
                    raise RuntimeError("OCR Markdown SHA-256 mismatch")
                if sha256_file(crop_path) != item["crop_sha256"]:
                    raise RuntimeError("Source crop SHA-256 mismatch")
                if sha256_file(analysis_path) != item["analysis_sha256"]:
                    raise RuntimeError("Source region-analysis SHA-256 mismatch")
                record = load_json(json_path)
                if record.get("engine_version") != ENGINE_VERSION or record.get("status") != "completed":
                    raise RuntimeError("OCR record version/status mismatch")
                if record.get("source_pdf_sha256") != document["sha256"]:
                    raise RuntimeError("OCR record source PDF hash mismatch")
                if record.get("crop_sha256") != item["crop_sha256"]:
                    raise RuntimeError("OCR record crop hash mismatch")
                if record.get("region_id") != region_id or int(record.get("pdf_page_number", -1)) != page_number:
                    raise RuntimeError("OCR record identity mismatch")
                markdown = md_path.read_text(encoding="utf-8")
                if len(markdown) != int(record.get("recognized_character_count", -1)):
                    raise RuntimeError("OCR Markdown character count mismatch")
                counts["has_text" if markdown.strip() else "empty_text"] += 1
                counts[str(record.get("candidate_visual_role", "unknown"))] += 1
                passed += 1
            except Exception as exc:
                failures.append({"document_id": doc_id, "path": relative_to_project(json_path) if 'json_path' in locals() else key, "error": f"{type(exc).__name__}: {exc}"})

    report = {
        "schema_version": "visual-region-ocr-verification-v1.0",
        "created_at": utc_now(),
        "documents": document_ids,
        "pilot_only": args.pilot,
        "regions_checked": checked,
        "regions_passed": passed,
        "regions_failed": len(failures),
        "text_and_empty_counts": dict(counts),
        "failures": failures,
        "registry_modified": False,
        "original_pdfs_modified": False,
        "render_and_crop_data_modified": False,
        "region_analysis_modified": False,
        "v1_modified": False,
        "qdrant_modified": False,
        "status": "PASSED" if not failures and checked == passed else "FAILED",
    }
    verify_root = OUTPUT_ROOT / "visual_region_ocr_verification"
    verify_root.mkdir(parents=True, exist_ok=True)
    report_path = verify_root / f"visual_region_ocr_verification_{'pilot' if args.pilot else 'full'}_{utc_now().replace(':', '').replace('-', '').replace('.', '')}.json"
    atomic_write_json(report_path, report)

    print("=" * 78)
    print("VISUAL REGION OCR INTEGRITY VERIFICATION")
    print(f"Regions checked: {checked}")
    print(f"Regions passed:  {passed}")
    print(f"Failures:        {len(failures)}")
    print(f"Text / empty:    {counts.get('has_text', 0)} / {counts.get('empty_text', 0)}")
    print(f"Role counts:     {dict((k, v) for k, v in counts.items() if k not in ('has_text', 'empty_text'))}")
    print(f"Status:          {report['status']}")
    print(f"Report:          {report_path}")
    print("Registry / original PDFs / renders / region crops / analysis / V1 / Qdrant: UNCHANGED")
    print("=" * 78)
    return 0 if report["status"] == "PASSED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
