from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

EXPECTED_SOURCE_PDF_SHA256 = "c56e99305305f394954b758ea30c21631fcf68eb5a8c63439f1c9b4c5fa00a2c"
EXPECTED_STEP16_SHA256_FROM_STEP17 = "128cdab053481777a1f4142b5bce495ae198649193f478109b1a4e91ddd3375a"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8-sig") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return data


def normalize_id(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def collect_candidate_records(node: Any) -> list[dict[str, Any]]:
    """Recursively find serialized Step 16 candidate records without assuming one schema."""
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if (
            "candidate_id" in node
            and "link_status" in node
            and "matched_evidence_ids" in node
        ):
            found.append(node)
        for value in node.values():
            found.extend(collect_candidate_records(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(collect_candidate_records(value))
    return found


def build_evidence_index(ocr_report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    manifest = ocr_report.get("manifest") or {}
    pages = manifest.get("pages")
    if not isinstance(pages, list):
        raise ValueError("Step 9 OCR report missing manifest.pages list.")
    index: dict[str, dict[str, Any]] = {}
    for page in pages:
        if not isinstance(page, dict):
            continue
        page_no = page.get("page_number")
        evidence_items = page.get("evidence") or []
        for evidence in evidence_items:
            if not isinstance(evidence, dict):
                continue
            evidence_id = normalize_id(evidence.get("evidence_id"))
            if not evidence_id:
                continue
            locator = evidence.get("locator") or {}
            resolved_page = locator.get("page_number", page_no)
            if evidence_id in index:
                raise ValueError(f"Duplicate evidence_id in Step 9 manifest: {evidence_id}")
            index[evidence_id] = {
                "evidence_id": evidence_id,
                "page_number": resolved_page,
                "text": evidence.get("text", ""),
                "text_sha256": evidence.get("text_sha256"),
                "bbox": (locator.get("extra") or {}).get("bbox"),
                "block_label": ((evidence.get("attributes") or {}).get("block_label")),
            }
    return index


def audit_candidate(candidate: dict[str, Any], evidence_index: dict[str, dict[str, Any]]) -> dict[str, Any]:
    candidate_id = normalize_id(candidate.get("candidate_id"))
    existing_id = normalize_id(candidate.get("existing_evidence_id"))
    matched_raw = candidate.get("matched_evidence_ids") or []
    matched = [normalize_id(x) for x in matched_raw if normalize_id(x)]
    status = candidate.get("link_status")
    candidate_page_raw = candidate.get("page")
    try:
        candidate_page = int(candidate_page_raw) if candidate_page_raw not in (None, "") else None
    except (TypeError, ValueError):
        candidate_page = None

    page_details = [evidence_index.get(eid, {"evidence_id": eid, "page_number": None, "not_found_in_step9": True})
                    for eid in matched]
    existing_in_matches = bool(existing_id and existing_id in matched)
    existing_detail = evidence_index.get(existing_id) if existing_id else None
    existing_page_matches_candidate = (
        existing_detail is not None
        and candidate_page is not None
        and existing_detail.get("page_number") == candidate_page
    )

    flags: list[str] = []
    if status == "CONFLICT_EXISTING_EVIDENCE_ID" and existing_in_matches:
        flags.append("STATUS_REASON_CONTRADICTS_MATCHED_ID_LIST")
    if status == "CONFLICT_EXISTING_EVIDENCE_ID" and existing_page_matches_candidate:
        flags.append("EXISTING_ID_RESOLVES_TO_CANDIDATE_PAGE")
    if status == "CONFLICT_EXISTING_EVIDENCE_ID" and not existing_in_matches:
        flags.append("CONFLICT_STATUS_CONSISTENT_WITH_ID_NOT_IN_MATCH_LIST")
    if candidate_page is not None:
        wrong_page = [
            item["evidence_id"] for item in page_details
            if item.get("page_number") is not None and item.get("page_number") != candidate_page
        ]
        if wrong_page:
            flags.append("MATCHED_IDS_INCLUDE_OTHER_PAGE_EVIDENCE")
    else:
        wrong_page = []

    missing_ids = [item["evidence_id"] for item in page_details if item.get("not_found_in_step9")]
    if missing_ids:
        flags.append("MATCHED_IDS_NOT_FOUND_IN_STEP9_OCR_MANIFEST")

    return {
        "candidate_id": candidate_id,
        "field": candidate.get("field"),
        "candidate_value": candidate.get("value"),
        "candidate_page": candidate_page,
        "link_status": status,
        "existing_evidence_id": existing_id or None,
        "existing_id_in_matched_ids": existing_in_matches,
        "existing_evidence_locator": existing_detail,
        "matched_evidence_ids": matched,
        "matched_evidence_locators": page_details,
        "match_count_reported": candidate.get("match_count"),
        "match_count_recomputed": len(matched),
        "wrong_page_match_ids": wrong_page,
        "flags": flags,
        "step16_reason": candidate.get("reason"),
        "disposition": "DO_NOT_CHANGE_IDS_OR_LINKS",
    }


def build_audit(project_root: Path) -> dict[str, Any]:
    processed = project_root / "data" / "processed"
    step9_path = processed / "phase2e_step9_ocr_report.json"
    step16_path = processed / "phase2e_step16_evidence_linkage.json"
    step17_path = processed / "phase2e_step17_resolution_investigation.json"

    for path in (step9_path, step16_path, step17_path):
        if not path.is_file():
            raise FileNotFoundError(f"Required report missing: {path}")

    ocr = load_json(step9_path)
    step16 = load_json(step16_path)
    step17 = load_json(step17_path)

    source_sha = ((ocr.get("source") or {}).get("sha256"))
    if source_sha != EXPECTED_SOURCE_PDF_SHA256:
        raise ValueError("Step 9 source PDF SHA does not match the reviewed document.")
    actual_step16_sha = sha256_file(step16_path)
    expected_step16_sha = ((step17.get("inputs") or {}).get("linkage_sha256"))
    if expected_step16_sha and actual_step16_sha != expected_step16_sha:
        raise ValueError(
            "Step 16 report SHA does not match the Step 17 recorded input hash. "
            "Do not compare reports from different runs."
        )

    evidence_index = build_evidence_index(ocr)
    step16_records = collect_candidate_records(step16)
    step17_items = step17.get("investigations") or []
    step17_records = [
        item.get("raw_candidate_record")
        for item in step17_items
        if isinstance(item, dict) and isinstance(item.get("raw_candidate_record"), dict)
    ]

    # Use Step 16 source records as the authoritative linkage output. Step 17 records
    # are compared as a downstream serialization/diagnostic layer.
    audited = [audit_candidate(record, evidence_index) for record in step16_records]
    audited_by_id = {x["candidate_id"]: x for x in audited}
    downstream = []
    for raw in step17_records:
        cid = normalize_id(raw.get("candidate_id"))
        source = audited_by_id.get(cid)
        downstream.append({
            "candidate_id": cid,
            "step16_record_found": source is not None,
            "step16_vs_step17_link_status_equal": (
                source.get("link_status") == raw.get("link_status") if source else None
            ),
            "step16_vs_step17_existing_id_equal": (
                source.get("existing_evidence_id") == normalize_id(raw.get("existing_evidence_id"))
                if source else None
            ),
            "step16_vs_step17_matched_ids_equal": (
                source.get("matched_evidence_ids") == [
                    normalize_id(x) for x in (raw.get("matched_evidence_ids") or [])
                ] if source else None
            ),
        })

    conflict_records = [x for x in audited if x["link_status"] == "CONFLICT_EXISTING_EVIDENCE_ID"]
    contradiction_records = [
        x for x in audited if "STATUS_REASON_CONTRADICTS_MATCHED_ID_LIST" in x["flags"]
    ]
    page_mismatch_records = [
        x for x in audited if "MATCHED_IDS_INCLUDE_OTHER_PAGE_EVIDENCE" in x["flags"]
    ]

    return {
        "schema": "phase2e-step19-conflict-audit-v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "AUDIT_COMPLETE_REQUIRES_SOURCE_CODE_REVIEW",
        "scope": "Read-only report lineage, ID membership, and OCR page-locator consistency audit.",
        "inputs": {
            "step9_sha256": sha256_file(step9_path),
            "step16_sha256": actual_step16_sha,
            "step17_sha256": sha256_file(step17_path),
            "step16_sha256_expected_by_step17": expected_step16_sha,
            "source_pdf_sha256": source_sha,
        },
        "summary": {
            "step9_evidence_records_indexed": len(evidence_index),
            "step16_candidate_records_found": len(step16_records),
            "step17_raw_candidate_records_found": len(step17_records),
            "step16_conflict_records": len(conflict_records),
            "conflicts_with_existing_id_inside_match_list": len(contradiction_records),
            "records_with_cross_page_matches": len(page_mismatch_records),
            "step16_step17_comparison_records": len(downstream),
            "step16_step17_missing_or_different_records": sum(
                1 for x in downstream if not x["step16_record_found"]
                or x["step16_vs_step17_link_status_equal"] is False
                or x["step16_vs_step17_existing_id_equal"] is False
                or x["step16_vs_step17_matched_ids_equal"] is False
            ),
        },
        "conflict_audit": conflict_records,
        "all_candidate_audit": audited,
        "step16_to_step17_lineage": downstream,
        "findings": [
            {
                "finding": "The supplied Step 17 report records two conflict candidates whose existing IDs also occur in their matched_evidence_ids arrays.",
                "classification": "REPORT_LEVEL_INVARIANT_VIOLATION",
                "root_cause": "NOT_YET_ESTABLISHED",
                "next_required_action": "Inspect exact Step 16 and Step 17 Python source code and tests before modifying matching logic.",
            },
            {
                "finding": "Step 17 top_evidence_leads display page_number=null while Step 9 manifest stores page numbers in evidence.locator.page_number.",
                "classification": "DOWNSTREAM_PAGE_LOCATOR_PRESENTATION_OR_EXTRACTION_ISSUE_TO_VERIFY",
                "root_cause": "NOT_YET_ESTABLISHED",
                "next_required_action": "Trace how Step 17 constructs top_evidence_leads and compare with Step 9 evidence index.",
            },
        ],
        "safety": {
            "postgresql_connected": False,
            "postgresql_writes": False,
            "qdrant_connected": False,
            "qdrant_writes": False,
            "ocr_executed": False,
            "source_pdf_modified": False,
            "input_reports_modified": False,
            "evidence_ids_modified": False,
            "candidate_links_modified": False,
        },
        "limitations": [
            "This audit diagnoses generated reports; it does not prove the precise source-code defect.",
            "Step 16 and Step 17 Python source files are required for root-cause confirmation and a safe code patch.",
            "No conflict is auto-cleared, and no evidence ID is assigned, replaced, or deleted.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only Phase 2E Step 19 linkage conflict audit.")
    parser.add_argument("--project-root", required=True)
    args = parser.parse_args()
    root = Path(args.project_root).resolve()
    report = build_audit(root)
    out = root / "data" / "processed" / "phase2e_step19_conflict_audit.json"
    if out.exists():
        raise FileExistsError(f"Refusing to overwrite existing audit: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    temp = out.with_suffix(".json.tmp")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(out)
    print("STEP 19 READ-ONLY CONFLICT AUDIT COMPLETE")
    print(json.dumps({
        "status": report["status"],
        **report["summary"],
        "output": str(out),
        **report["safety"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
