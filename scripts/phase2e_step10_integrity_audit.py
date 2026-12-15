from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError("Input report root must be a JSON object")
    return value


def audit(report: dict[str, Any]) -> dict[str, Any]:
    findings: list[dict[str, str]] = []

    def finding(code: str, severity: str, detail: str) -> None:
        findings.append({"code": code, "severity": severity, "detail": detail})

    manifest = report.get("manifest") or {}
    postgres = report.get("postgres_records") or {}
    source = report.get("source") or {}
    document = manifest.get("document") or {}
    mapped_document = postgres.get("document") or {}
    pages = manifest.get("pages") or []
    mapped_pages = postgres.get("pages") or []
    mapped_evidence = postgres.get("evidence") or []

    # Source immutability and execution boundaries.
    if source.get("unchanged") is True and source.get("sha256") == source.get("sha256_after"):
        finding("SOURCE_IMMUTABLE", "PASS", "Source SHA-256 is unchanged.")
    else:
        finding("SOURCE_IMMUTABLE", "FAIL", "Source hash is missing, changed, or not confirmed unchanged.")

    persistence = report.get("persistence") or manifest.get("persistence") or {}
    if persistence.get("postgresql_written") is False and persistence.get("qdrant_written") is False:
        finding("NO_DATABASE_WRITES", "PASS", "PostgreSQL and Qdrant writes are both explicitly false.")
    else:
        finding("NO_DATABASE_WRITES", "FAIL", "Dry-run report does not explicitly confirm both database write flags are false.")

    # Counts and page continuity.
    expected_page_count = int(report.get("page_count") or manifest.get("summary", {}).get("page_count") or 0)
    if len(pages) == expected_page_count and len(mapped_pages) == expected_page_count:
        finding("PAGE_COUNT_MAPPING", "PASS", f"{expected_page_count} source pages map to {len(mapped_pages)} PostgreSQL page records.")
    else:
        finding("PAGE_COUNT_MAPPING", "FAIL", f"Expected {expected_page_count} pages; manifest={len(pages)}, mapped={len(mapped_pages)}.")

    page_numbers = [p.get("page_number") for p in pages]
    if page_numbers == list(range(1, expected_page_count + 1)):
        finding("PAGE_SEQUENCE", "PASS", "Manifest page numbers are contiguous and one-based.")
    else:
        finding("PAGE_SEQUENCE", "FAIL", f"Unexpected page sequence: {page_numbers!r}")

    # Evidence identities, text hashes, page links, and bbox retention.
    original_evidence = []
    original_by_id = {}
    for page in pages:
        for item in page.get("evidence") or []:
            original_evidence.append(item)
            if item.get("evidence_id"):
                original_by_id[item["evidence_id"]] = item
    for item in manifest.get("unpaged_evidence") or []:
        original_evidence.append(item)
        if item.get("evidence_id"):
            original_by_id[item["evidence_id"]] = item

    mapped_ids = [x.get("evidence_id") for x in mapped_evidence]
    original_ids = [x.get("evidence_id") for x in original_evidence]
    if len(set(original_ids)) == len(original_ids) and len(set(mapped_ids)) == len(mapped_ids):
        finding("EVIDENCE_ID_UNIQUENESS", "PASS", "Evidence IDs are unique in source manifest and mapped records.")
    else:
        finding("EVIDENCE_ID_UNIQUENESS", "FAIL", "Duplicate or missing evidence IDs detected.")

    if len(mapped_evidence) == len(original_evidence):
        finding("EVIDENCE_COUNT_MAPPING", "PASS", f"{len(original_evidence)} evidence units map to {len(mapped_evidence)} records.")
    else:
        finding("EVIDENCE_COUNT_MAPPING", "FAIL", f"Manifest has {len(original_evidence)} evidence units; mapped records={len(mapped_evidence)}.")

    text_hash_failures = []
    missing_text_hash = 0
    for item in original_evidence:
        text = item.get("text")
        expected = item.get("text_sha256")
        if not isinstance(text, str) or not expected:
            missing_text_hash += 1
        elif sha256_text(text) != expected:
            text_hash_failures.append(item.get("evidence_id"))
    if text_hash_failures:
        finding("OCR_TEXT_HASH", "FAIL", f"Text hash mismatch for {len(text_hash_failures)} evidence units.")
    elif missing_text_hash:
        finding("OCR_TEXT_HASH", "REVIEW", f"{missing_text_hash} evidence units lack text or text SHA-256.")
    else:
        finding("OCR_TEXT_HASH", "PASS", "Every evidence text matches its recorded SHA-256.")

    page_link_failures = []
    bbox_present = 0
    bbox_not_promoted = 0
    bbox_missing = 0
    for item in mapped_evidence:
        eid = item.get("evidence_id")
        original = original_by_id.get(eid, {})
        original_page = (original.get("locator") or {}).get("page_number")
        if item.get("page_number") != original_page:
            page_link_failures.append(eid)
        original_bbox = ((original.get("locator") or {}).get("extra") or {}).get("bbox")
        if item.get("bbox") is not None:
            bbox_present += 1
        elif original_bbox is not None:
            bbox_not_promoted += 1
        else:
            bbox_missing += 1
    if page_link_failures:
        finding("EVIDENCE_PAGE_LINKS", "FAIL", f"{len(page_link_failures)} mapped evidence records disagree with source page locators.")
    else:
        finding("EVIDENCE_PAGE_LINKS", "PASS", "Mapped evidence page numbers match original locators.")

    if bbox_not_promoted:
        finding("BBOX_NOT_PROMOTED", "REVIEW", f"{bbox_not_promoted} records retain bbox only in provenance.locator.extra; mapped bbox column is null.")
    elif bbox_missing:
        finding("BBOX_MISSING", "REVIEW", f"{bbox_missing} records have no bbox in source or mapped record.")
    else:
        finding("BBOX_MAPPING", "PASS", f"Bounding boxes are present in mapped records ({bbox_present}).")

    # Confidence is preserved as unverified evidence; low values are flagged, never discarded.
    confidences = [x.get("confidence") for x in mapped_evidence if isinstance(x.get("confidence"), (int, float))]
    low_confidence = sum(1 for x in confidences if x < 0.70)
    if confidences:
        finding("OCR_CONFIDENCE_PROFILE", "REVIEW" if low_confidence else "PASS",
                f"{low_confidence}/{len(confidences)} evidence records have confidence below 0.70; retain and review them, do not silently delete.")
    else:
        finding("OCR_CONFIDENCE_PROFILE", "REVIEW", "No numeric OCR confidence values were mapped.")

    statuses = Counter(x.get("verification_status") for x in mapped_evidence)
    if mapped_evidence and set(statuses) == {"unverified"}:
        finding("EVIDENCE_VERIFICATION_STATE", "PASS", f"All {len(mapped_evidence)} OCR records remain unverified, as required.")
    else:
        finding("EVIDENCE_VERIFICATION_STATE", "REVIEW", f"Verification status distribution: {dict(statuses)}")

    # Metadata completeness: report candidates only; never auto-promote OCR strings to authoritative metadata.
    metadata = document.get("metadata") or {}
    combined_text = "\n".join(str(x.get("text") or "") for x in original_evidence)
    candidates = {
        "circular_or_order_number": sorted(set(re.findall(
            r"(?i)\\b(?:Circular|Government\\s+Order|Order|Notification)\\s+No\\.?\\s*[^\\n,;]{2,80}", combined_text
        ))),
        "date_candidates": sorted(set(re.findall(
            r"\\b(?:\\d{1,2}[./-]\\d{1,2}[./-]\\d{2,4}|\\d{1,2}\\s+[A-Za-z]{3,9}\\s+\\d{4})\\b", combined_text
        )))[:30],
    }
    required_metadata = {
        "document_type": document.get("document_type"),
        "language_code": document.get("language_code"),
        "issuing_org_id": mapped_document.get("issuing_org_id"),
        "jurisdiction_id": mapped_document.get("jurisdiction_id"),
        "issuing_office": mapped_document.get("issuing_office"),
        "subject": mapped_document.get("subject"),
        "search_text": mapped_document.get("search_text"),
    }
    incomplete = [k for k, v in required_metadata.items() if not v or v == "unknown" or v == "und"]
    if incomplete:
        finding("METADATA_COMPLETENESS", "REVIEW", "Missing or unresolved fields: " + ", ".join(incomplete))
    else:
        finding("METADATA_COMPLETENESS", "PASS", "Core metadata fields are populated.")

    if not mapped_document.get("search_text", "").strip():
        finding("SEARCH_TEXT_EMPTY", "REVIEW", "PostgreSQL document search_text is empty despite extracted evidence.")
    else:
        finding("SEARCH_TEXT_PRESENT", "PASS", "Document search_text is populated.")

    # Reconcile page text with evidence without requiring exact concatenation ordering.
    page_text_issues = []
    for page in pages:
        page_text = page.get("page_text") or ""
        page_items = page.get("evidence") or []
        if not page_text.strip() and page_items:
            page_text_issues.append(page.get("page_number"))
    if page_text_issues:
        finding("PAGE_TEXT_COVERAGE", "REVIEW", f"Pages have evidence units but empty page_text: {page_text_issues}")
    else:
        finding("PAGE_TEXT_COVERAGE", "PASS", "No page has evidence units with an empty page_text field.")

    severities = {x["severity"] for x in findings}
    overall = "FAIL" if "FAIL" in severities else ("REVIEW_REQUIRED" if "REVIEW" in severities else "PASS")
    return {
        "schema": "phase2e-step10-integrity-audit-v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": overall,
        "source": {
            "path": source.get("path"),
            "sha256": source.get("sha256"),
            "unchanged": source.get("unchanged"),
        },
        "counts": {
            "pages": len(pages),
            "mapped_pages": len(mapped_pages),
            "manifest_evidence": len(original_evidence),
            "mapped_evidence": len(mapped_evidence),
            "mapped_bbox_present": bbox_present,
            "bbox_not_promoted": bbox_not_promoted,
            "bbox_missing": bbox_missing,
            "low_confidence_evidence_below_0_70": low_confidence,
            "verification_statuses": dict(statuses),
        },
        "metadata_candidates_for_human_review": candidates,
        "findings": findings,
        "execution": {
            "postgresql_written": False,
            "qdrant_written": False,
            "source_modified": False,
            "ocr_executed": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only Phase 2E Step 10 OCR/evidence integrity audit.")
    parser.add_argument("--input", default="data/processed/phase2e_step9_ocr_report.json")
    parser.add_argument("--output", default="data/processed/phase2e_step10_integrity_audit.json")
    args = parser.parse_args()

    input_path = Path(args.input).resolve()
    output_path = Path(args.output).resolve()
    if not input_path.is_file():
        print(json.dumps({"status": "FAIL", "error": "Input report not found", "input": str(input_path)}))
        return 2

    try:
        source_report = load_json(input_path)
        result = audit(source_report)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = output_path.with_suffix(output_path.suffix + ".tmp")
        temp_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        temp_path.replace(output_path)
        compact = {
            "status": result["status"],
            "output": str(output_path),
            "pages": result["counts"]["pages"],
            "evidence": result["counts"]["mapped_evidence"],
            "bbox_not_promoted": result["counts"]["bbox_not_promoted"],
            "low_confidence": result["counts"]["low_confidence_evidence_below_0_70"],
            "review_findings": [x["code"] for x in result["findings"] if x["severity"] == "REVIEW"],
            "fail_findings": [x["code"] for x in result["findings"] if x["severity"] == "FAIL"],
            "database_writes": False,
            "source_modified": False,
        }
        print(json.dumps(compact, ensure_ascii=False))
        return 0 if result["status"] != "FAIL" else 1
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error": f"{type(exc).__name__}: {exc}"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
