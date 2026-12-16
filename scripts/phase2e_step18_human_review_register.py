#!/usr/bin/env python
"""Phase 2E Step 18: build a human-review register from the Step 17 report.

Read-only with respect to source reports, documents, PostgreSQL, and Qdrant.
The generated register is a working review artifact; it does not approve metadata.
"""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
from pathlib import Path
from datetime import datetime, timezone

EXPECTED_UNRESOLVED = 9

ACTIONS = {
    "EVIDENCE_ID_CONFLICT": "INSPECT_BOTH_REFERENCES; CONFIRM_OR_LEAVE_UNRESOLVED",
    "AMBIGUOUS_MATCH": "COMPARE_ALL_CANDIDATE_EVIDENCE; DO_NOT_SELECT_AUTOMATICALLY",
    "POSSIBLE_OCR_VARIANT_OR_FRAGMENT": "INSPECT_ORIGINAL_PAGE; CONFIRM_ONLY_WITH_DIRECT_SUPPORT",
    "POSSIBLE_FRAGMENTED_TEXT": "INSPECT_ORIGINAL_PAGE; CONFIRM_ONLY_WITH_DIRECT_SUPPORT",
    "NO_SUPPORTING_TEXT_FOUND": "CHECK_ORIGINAL_PAGE_AND_SOURCE; OTHERWISE_LEAVE_UNRESOLVED",
    "INSUFFICIENT_PROVENANCE": "SEEK_ADDITIONAL_PROVENANCE; OTHERWISE_LEAVE_UNRESOLVED",
}

def load(path: Path):
    with path.open("r", encoding="utf-8-sig") as f:
        return json.load(f)

def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")) if value is not None else ""

def build_register(report: dict):
    if report.get("schema") != "phase2e-step17-resolution-investigation-v1":
        raise ValueError("Unexpected Step 17 schema; refusing to build register.")
    investigations = report.get("investigations")
    if not isinstance(investigations, list):
        raise ValueError("Step 17 investigations collection is missing.")
    if len(investigations) != EXPECTED_UNRESOLVED:
        raise ValueError(f"Expected {EXPECTED_UNRESOLVED} unresolved cases, found {len(investigations)}.")
    rows = []
    seen = set()
    for n, item in enumerate(investigations, 1):
        hypothesis = str(item.get("diagnostic_hypothesis") or "INSUFFICIENT_PROVENANCE")
        candidate_id = item.get("candidate_id")
        marker = (str(candidate_id), str(item.get("field")), str(item.get("candidate_value")), str(item.get("link_status")))
        if marker in seen:
            raise ValueError(f"Duplicate investigation row detected: {marker}")
        seen.add(marker)
        leads = item.get("top_evidence_leads") or []
        rows.append({
            "review_no": n,
            "candidate_id": candidate_id or "",
            "metadata_field": item.get("field") or "",
            "candidate_value": item.get("candidate_value") or "",
            "page_number": item.get("page_number") if item.get("page_number") is not None else "",
            "link_status": item.get("link_status") or "",
            "diagnostic_hypothesis": hypothesis,
            "existing_or_matched_evidence_ids": compact(item.get("existing_or_matched_evidence_ids") or []),
            "evidence_leads": compact(leads),
            "investigation_reason": item.get("reason") or "",
            "recommended_review_action": ACTIONS.get(hypothesis, "MANUAL_INSPECTION_REQUIRED"),
            "human_decision": "",
            "reviewer": "",
            "reviewed_at": "",
            "reviewer_justification": "",
            "final_evidence_id": "",
            "final_evidence_page": "",
            "final_evidence_quote_or_excerpt": "",
            "review_status": "PENDING_HUMAN_REVIEW",
        })
    return rows

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="data/processed/phase2e_step17_resolution_investigation.json")
    ap.add_argument("--json-output", default="data/processed/phase2e_step18_human_review_register.json")
    ap.add_argument("--csv-output", default="data/processed/phase2e_step18_human_review_register.csv")
    args = ap.parse_args()
    src = Path(args.input)
    if not src.is_file():
        raise SystemExit(f"INPUT_MISSING: {src}")
    report = load(src)
    rows = build_register(report)
    src_hash = hashlib.sha256(src.read_bytes()).hexdigest()
    result = {
        "schema": "phase2e-step18-human-review-register-v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "REGISTER_CREATED",
        "source_report": str(src),
        "source_report_sha256": src_hash,
        "summary": {
            "review_cases": len(rows),
            "pending_human_review": len(rows),
            "decisions_recorded": 0,
            "metadata_accepted": 0,
        },
        "review_instructions": [
            "Review each case against the original source page and the cited OCR evidence.",
            "For conflicts, inspect both the candidate's existing evidence ID and the proposed evidence leads; do not overwrite IDs without documented human justification.",
            "For ambiguous cases, compare every plausible evidence record; do not choose by score alone.",
            "For unmatched cases, absence of an OCR match is not proof that the information is absent from the source.",
            "Record a human_decision, reviewer, reviewed_at, reviewer_justification, and final evidence reference only after inspection.",
            "A completed register is not a database approval or ingestion command."
        ],
        "rows": rows,
        "safety": {
            "input_report_modified": False,
            "source_documents_modified": False,
            "ocr_executed": False,
            "postgresql_writes": False,
            "qdrant_writes": False,
            "metadata_accepted": False,
        }
    }
    for output in (Path(args.json_output), Path(args.csv_output)):
        output.parent.mkdir(parents=True, exist_ok=True)
    json_path = Path(args.json_output)
    tmp = json_path.with_suffix(json_path.suffix + ".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(json_path)
    csv_path = Path(args.csv_output)
    fields = list(rows[0].keys()) if rows else []
    tmp_csv = csv_path.with_suffix(csv_path.suffix + ".tmp")
    with tmp_csv.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    tmp_csv.replace(csv_path)
    print(json.dumps({
        "status": "REGISTER_CREATED",
        "review_cases": len(rows),
        "pending_human_review": len(rows),
        "decisions_recorded": 0,
        "json_output": str(json_path),
        "csv_output": str(csv_path),
        "source_report_unchanged": True,
        "database_writes": False,
        "qdrant_writes": False
    }, ensure_ascii=False))

if __name__ == "__main__":
    main()
