from __future__ import annotations

import argparse
import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCHEMA = "phase2e-step18-human-adjudication-v1"
EXPECTED_SOURCE_SHA256 = "c56e99305305f394954b758ea30c21631fcf68eb5a8c63439f1c9b4c5fa00a2c"

MANUAL_OBSERVATIONS = {
    "review_method": "user_visual_inspection_of_original_pdf",
    "reviewed_at_utc": "2026-12-08T10:49:12Z",
    "circular_heading_visible": True,
    "page_1_date_occurrences": 1,
    "page_2_date_visible": True,
    "file_number_character_after_SERV": "0",
    "issuing_authority_and_signatories_visually_confirmed": True,
    "additional_observations": None,
}

ACCEPTED_METADATA = {
    "document_type": {
        "value": "circular",
        "status": "HUMAN_VERIFIED",
        "basis": "User visually confirmed the circular heading on page 1.",
    },
    "document_number": {
        "value": "28-JK(GAD) of 2026",
        "status": "HUMAN_VERIFIED",
        "basis": "OCR candidate is supported by the visually confirmed circular heading and printed circular number.",
    },
    "document_date": {
        "value": "01.12.2026",
        "status": "HUMAN_VERIFIED",
        "basis": "User confirmed one printed occurrence on page 1 and a repeated date on page 2.",
        "normalized_iso_date": "2026-12-01",
    },
    "file_number": {
        "value": "GAD-SERV0KAS/43/2021",
        "status": "HUMAN_VERIFIED",
        "basis": "User explicitly confirmed the character after SERV is numeric zero (0).",
    },
    "issuing_authority": {
        "value": "Government of Jammu and Kashmir, General Administration Department (Services)",
        "status": "HUMAN_VERIFIED",
        "basis": "User visually confirmed issuing authority.",
    },
    "issuing_office": {
        "value": "Civil Secretariat, Jammu",
        "status": "HUMAN_VERIFIED",
        "basis": "Visible page 1 heading in the OCR source; authority and heading visually confirmed by user.",
    },
    "jurisdiction": {
        "value": "Jammu and Kashmir",
        "status": "HUMAN_VERIFIED",
        "basis": "User confirmed issuing authority; page 1 heading identifies Government of Jammu and Kashmir.",
    },
    "signatories": [
        {
            "name": "M. Raju",
            "designation": "Commissioner/Secretary to the Government",
            "status": "HUMAN_VERIFIED",
            "basis": "User visually confirmed signatories.",
        },
        {
            "name": "Mipun Tickoo",
            "designation": "Under Secretary to the Government",
            "status": "HUMAN_VERIFIED",
            "basis": "Page 3 OCR text; user visually confirmed signatories.",
        },
    ],
    "subject": {
        "value": "Pendency in processing of Annual Performance Reports (APRs) for the members of Jammu & Kashmir Administrative Service-instructions thereof.",
        "status": "OCR_DERIVED_NOT_SEPARATELY_HUMAN_CONFIRMED",
        "basis": "Page 1 OCR subject line. User did not separately confirm exact subject wording.",
    },
}

EVIDENCE_DISPOSITIONS = [
    {
        "evidence_id": "011df680-d000-5bce-9495-d7d5cf585a2c",
        "page_number": 1,
        "role": "PRIMARY_COMPOSITE_CIRCULAR_NUMBER_AND_DATE_SUPPORT",
        "text_excerpt": "Circular No. 28-JK(GAD) of 2026, Dated: 01.12.2026.",
        "review_status": "HUMAN_REVIEWED_SUPPORTING_EVIDENCE",
        "action": "Preserve original OCR record; designate as primary supporting evidence for circular number and page 1 date.",
    },
    {
        "evidence_id": "0e5c8fa7-d0c9-56f7-b657-1e24869686c6",
        "page_number": 1,
        "role": "REDUNDANT_DATE_SEGMENTATION",
        "text_excerpt": "Dated: 01.12.2026.",
        "review_status": "HUMAN_REVIEWED_DUPLICATE_SEGMENTATION",
        "action": "Preserve original OCR record and ID; mark as overlapping duplicate segmentation, not a second printed date.",
    },
    {
        "evidence_id": "b3201104-43b0-5d03-a1b4-568aaa49ddd3",
        "page_number": 2,
        "role": "REPEATED_DOCUMENT_DATE",
        "text_excerpt": "Dated: 01.12.2026",
        "review_status": "HUMAN_REVIEWED_SUPPORTING_EVIDENCE",
        "action": "Preserve original OCR record; designate as page 2 repeated-date support.",
    },
    {
        "evidence_id": "c5696761-99df-550d-a236-c436813a21e8",
        "page_number": 2,
        "role": "FILE_NUMBER",
        "text_excerpt": "No. GAD-SERV0KAS/43/2021",
        "review_status": "HUMAN_REVIEWED_SUPPORTING_EVIDENCE",
        "action": "Preserve original OCR record; use zero (0) in the adjudicated file-number value.",
    },
]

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


def find_investigations(report: dict[str, Any]) -> list[dict[str, Any]]:
    items = report.get("investigations")
    if not isinstance(items, list):
        raise ValueError("Step 17 report is missing 'investigations' list.")
    return [x for x in items if isinstance(x, dict)]


def build_report(project_root: Path) -> dict[str, Any]:
    processed = project_root / "data" / "processed"
    ocr_path = processed / "phase2e_step9_ocr_report.json"
    linkage_path = processed / "phase2e_step16_evidence_linkage.json"
    review_path = processed / "phase2e_step15_metadata_review.json"
    investigation_path = processed / "phase2e_step17_resolution_investigation.json"

    for path in (ocr_path, linkage_path, review_path, investigation_path):
        if not path.is_file():
            raise FileNotFoundError(f"Required input report not found: {path}")

    ocr = load_json(ocr_path)
    linkage = load_json(linkage_path)
    review = load_json(review_path)
    investigation = load_json(investigation_path)

    source = ocr.get("source") or {}
    source_sha = source.get("sha256") or source.get("source_sha256")
    if source_sha != EXPECTED_SOURCE_SHA256:
        raise ValueError(
            "Source PDF SHA-256 does not match the reviewed document. "
            "No output was written. Expected " + EXPECTED_SOURCE_SHA256 +
            ", got " + str(source_sha)
        )

    investigations = find_investigations(investigation)
    if len(investigations) != 9:
        raise ValueError(
            f"Expected exactly 9 unresolved Step 17 investigations; found {len(investigations)}. "
            "Review inputs before proceeding."
        )

    # Preserve all Step 17 unresolved candidates as open. The user reviewed document-level
    # metadata and selected evidence roles, not every candidate's text-to-evidence linkage.
    unresolved = []
    for item in investigations:
        raw = item.get("raw_candidate_record") or {}
        unresolved.append({
            "candidate_id": item.get("candidate_id"),
            "field": item.get("field"),
            "candidate_value": item.get("candidate_value"),
            "page_number": item.get("page_number"),
            "step16_link_status": item.get("link_status"),
            "step17_diagnostic_hypothesis": item.get("diagnostic_hypothesis"),
            "existing_or_matched_evidence_ids": item.get("existing_or_matched_evidence_ids") or [],
            "step16_reason": raw.get("reason"),
            "decision": "REMAINS_REVIEW_REQUIRED",
            "metadata_accepted_by_this_candidate_record": False,
            "evidence_id_changed": False,
        })

    # Step 17 has a demonstrable diagnostic inconsistency: for two conflict records,
    # the existing evidence ID is visibly included in matched_evidence_ids. Do not auto-fix.
    conflict_audit = []
    for item in unresolved:
        if item["step16_link_status"] == "CONFLICT_EXISTING_EVIDENCE_ID":
            raw_item = next(
                (x for x in investigations if x.get("candidate_id") == item["candidate_id"]),
                {},
            ).get("raw_candidate_record") or {}
            existing = raw_item.get("existing_evidence_id")
            matched = raw_item.get("matched_evidence_ids") or []
            conflict_audit.append({
                "candidate_id": item["candidate_id"],
                "existing_evidence_id": existing,
                "existing_id_appears_in_step17_matched_ids": existing in matched if existing else False,
                "step17_reason": raw_item.get("reason"),
                "disposition": "RETAIN_CONFLICT_FLAG_PENDING_CODE_AND_PAGE_LOCATOR_AUDIT",
            })

    return {
        "schema": SCHEMA,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "HUMAN_ADJUDICATION_RECORDED_WITH_LINKAGE_REVIEW_OPEN",
        "document": {
            "source_filename": "show order.pdf",
            "source_sha256": EXPECTED_SOURCE_SHA256,
            "source_unchanged_check": "SHA256_MATCHED_STEP9_REPORT",
            "document_number": ACCEPTED_METADATA["document_number"]["value"],
            "file_number": ACCEPTED_METADATA["file_number"]["value"],
            "document_date": ACCEPTED_METADATA["document_date"]["value"],
        },
        "manual_observations": MANUAL_OBSERVATIONS,
        "accepted_metadata": ACCEPTED_METADATA,
        "evidence_dispositions": EVIDENCE_DISPOSITIONS,
        "referenced_document": {
            "identifier": "1311-GAD of 2001",
            "date": "09.11.2001",
            "relationship": "REFERENCES_PRIOR_GOVERNMENT_ORDER",
            "is_current_document_identifier": False,
        },
        "candidate_review": {
            "step15_candidate_count": review.get("candidate_count"),
            "step16_candidate_count": linkage.get("candidate_count"),
            "step17_unresolved_count": len(unresolved),
            "unresolved_candidates": unresolved,
            "conflict_consistency_audit": conflict_audit,
            "policy": "Do not force-link unresolved candidates or modify existing evidence IDs.",
        },
        "input_reports": {
            "step9_ocr_report_sha256": sha256_file(ocr_path),
            "step15_metadata_review_sha256": sha256_file(review_path),
            "step16_evidence_linkage_sha256": sha256_file(linkage_path),
            "step17_resolution_investigation_sha256": sha256_file(investigation_path),
        },
        "safety": {
            "postgresql_connected": False,
            "postgresql_writes": False,
            "qdrant_connected": False,
            "qdrant_writes": False,
            "ocr_executed": False,
            "source_pdf_modified": False,
            "source_reports_modified": False,
            "existing_evidence_ids_modified": False,
            "original_ocr_records_deleted": False,
        },
        "limitations": [
            "User visually confirmed the fields explicitly listed in manual_observations.",
            "Subject wording remains OCR-derived because the user did not separately confirm its exact transcription.",
            "Only the listed evidence dispositions are adjudicated; unrelated OCR evidence remains in its prior verification state.",
            "All nine Step 17 unresolved candidate links remain open.",
            "Two Step 16 conflict cases require a separate code/page-locator audit; no automatic repair is performed.",
        ],
    }


def write_csv(report: dict[str, Any], path: Path) -> None:
    rows = []
    for key, value in report["accepted_metadata"].items():
        if isinstance(value, list):
            for entry in value:
                rows.append({
                    "record_type": "metadata",
                    "field": key,
                    "value": entry.get("name"),
                    "status": entry.get("status"),
                    "details": entry.get("designation"),
                })
        elif isinstance(value, dict):
            rows.append({
                "record_type": "metadata",
                "field": key,
                "value": value.get("value"),
                "status": value.get("status"),
                "details": value.get("basis"),
            })
    for item in report["evidence_dispositions"]:
        rows.append({
            "record_type": "evidence",
            "field": item["role"],
            "value": item["evidence_id"],
            "status": item["review_status"],
            "details": item["action"],
        })
    for item in report["candidate_review"]["unresolved_candidates"]:
        rows.append({
            "record_type": "unresolved_candidate",
            "field": item.get("field"),
            "value": item.get("candidate_value"),
            "status": item.get("decision"),
            "details": f"candidate_id={item.get('candidate_id')}; link_status={item.get('step16_link_status')}",
        })
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["record_type", "field", "value", "status", "details"])
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="Create local-only Step 18 human adjudication outputs.")
    parser.add_argument("--project-root", required=True, help="HindiTeacherAI_RAG project root")
    args = parser.parse_args()
    root = Path(args.project_root).resolve()
    output_dir = root / "data" / "processed"

    report = build_report(root)
    json_path = output_dir / "phase2e_step18_human_adjudication.json"
    csv_path = output_dir / "phase2e_step18_human_adjudication.csv"

    # Refuse overwrite to preserve prior review artifacts.
    if json_path.exists() or csv_path.exists():
        raise FileExistsError(
            "Step 18 output already exists. Move it aside manually after reviewing it; "
            "this script will not overwrite prior adjudication."
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    temp_json = json_path.with_suffix(".json.tmp")
    temp_csv = csv_path.with_suffix(".csv.tmp")
    try:
        temp_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        write_csv(report, temp_csv)
        temp_json.replace(json_path)
        temp_csv.replace(csv_path)
    except Exception:
        for p in (temp_json, temp_csv):
            if p.exists():
                p.unlink()
        raise

    print("STEP 18 HUMAN ADJUDICATION COMPLETE")
    print(json.dumps({
        "status": report["status"],
        "metadata_fields": len(report["accepted_metadata"]),
        "evidence_dispositions": len(report["evidence_dispositions"]),
        "unresolved_candidates_preserved": len(report["candidate_review"]["unresolved_candidates"]),
        "conflict_cases_flagged_for_audit": len(report["candidate_review"]["conflict_consistency_audit"]),
        "json": str(json_path),
        "csv": str(csv_path),
        "postgresql_writes": False,
        "qdrant_writes": False,
        "ocr_executed": False,
        "source_pdf_modified": False,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
