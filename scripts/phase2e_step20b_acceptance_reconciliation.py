#!/usr/bin/env python3
"""Step20B: read-only acceptance reconciliation for the Step20A preview.

This script performs local JSON validation only. It does not connect to PostgreSQL,
Qdrant, Ollama, OCR services, or any network service.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


REQUIRED_FIELDS = (
    "document_type",
    "document_number",
    "document_date",
    "file_number",
    "issuing_authority",
    "issuing_office",
    "jurisdiction",
    "signatories",
)

REQUIRED_EVIDENCE_ROLES = {
    "PRIMARY_COMPOSITE_CIRCULAR_NUMBER_AND_DATE_SUPPORT": 1,
    "REDUNDANT_DATE_SEGMENTATION_NOT_PRIMARY_SUPPORT": 1,
    "REPEATED_DOCUMENT_DATE": 2,
    "FILE_NUMBER": 2,
}


def _fail(errors: list[str], message: str) -> None:
    errors.append(message)


def reconcile(step20a: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    reviews: list[str] = []

    if step20a.get("schema") != "phase2e-step20a-metadata-acceptance-preview-v1":
        _fail(errors, "Unexpected or missing Step20A schema.")
    if step20a.get("status") != "PREVIEW_READY_REQUIRES_HUMAN_APPROVAL":
        _fail(errors, "Step20A status is not PREVIEW_READY_REQUIRES_HUMAN_APPROVAL.")

    source = step20a.get("source_document") or {}
    source_sha = source.get("sha256")
    if not source.get("filename") or not source_sha or len(str(source_sha)) != 64:
        _fail(errors, "Source filename or valid SHA256 is missing.")
    if source.get("source_unchanged") is not True:
        _fail(errors, "Source document is not confirmed unchanged.")

    metadata = step20a.get("accepted_metadata_preview") or {}
    missing_fields = [field for field in REQUIRED_FIELDS if field not in metadata]
    if missing_fields:
        _fail(errors, "Missing accepted metadata fields: " + ", ".join(missing_fields))

    accepted_summary = {}
    for field in REQUIRED_FIELDS:
        item = metadata.get(field)
        if not isinstance(item, dict):
            continue
        if item.get("verification_status") != "HUMAN_VERIFIED":
            _fail(errors, f"{field} is not marked HUMAN_VERIFIED.")
        value = item.get("value")
        if value is None or value == "" or value == []:
            _fail(errors, f"{field} has an empty accepted value.")
        accepted_summary[field] = {
            "value": value,
            "verification_status": item.get("verification_status"),
            "supporting_evidence_ids": item.get("supporting_evidence_ids", []),
        }

    signatories = (metadata.get("signatories") or {}).get("value")
    if not isinstance(signatories, list) or not signatories:
        _fail(errors, "Signatories must be a non-empty list.")
    else:
        for index, person in enumerate(signatories, start=1):
            if not isinstance(person, dict):
                _fail(errors, f"Signatory #{index} is not an object.")
                continue
            if person.get("verification_status") != "HUMAN_VERIFIED":
                _fail(errors, f"Signatory #{index} is not HUMAN_VERIFIED.")
            if not str(person.get("name") or "").strip():
                _fail(errors, f"Signatory #{index} has no name.")
            if not str(person.get("designation") or "").strip():
                _fail(errors, f"Signatory #{index} has no designation.")

    dispositions = step20a.get("evidence_dispositions")
    if not isinstance(dispositions, list):
        dispositions = []
        _fail(errors, "Evidence dispositions are missing or not a list.")

    disposition_by_id = {}
    observed_roles = {}
    for entry in dispositions:
        if not isinstance(entry, dict):
            _fail(errors, "An evidence disposition is not an object.")
            continue
        evidence_id = entry.get("evidence_id")
        page = entry.get("page_number")
        role = entry.get("role")
        if not evidence_id or evidence_id in disposition_by_id:
            _fail(errors, f"Missing or duplicate evidence disposition ID: {evidence_id!r}")
            continue
        if not isinstance(page, int) or page < 1:
            _fail(errors, f"Invalid page number for evidence {evidence_id}.")
        if role not in REQUIRED_EVIDENCE_ROLES:
            _fail(errors, f"Unexpected evidence disposition role: {role!r}")
        disposition_by_id[evidence_id] = {"page_number": page, "role": role}
        observed_roles[role] = observed_roles.get(role, 0) + 1

    for role, expected_page in REQUIRED_EVIDENCE_ROLES.items():
        if observed_roles.get(role, 0) != 1:
            _fail(errors, f"Expected exactly one disposition with role {role}.")
        matching = [e for e in dispositions if isinstance(e, dict) and e.get("role") == role]
        if matching and matching[0].get("page_number") != expected_page:
            _fail(errors, f"Evidence role {role} has unexpected page number.")

    # Every referenced evidence ID must exist in the adjudicated disposition register.
    referenced_ids = set()
    for field, item in metadata.items():
        if isinstance(item, dict):
            ids = item.get("supporting_evidence_ids") or []
            if not isinstance(ids, list):
                _fail(errors, f"{field} supporting_evidence_ids is not a list.")
                continue
            for evidence_id in ids:
                referenced_ids.add(evidence_id)
                if evidence_id not in disposition_by_id:
                    _fail(errors, f"{field} references evidence absent from dispositions: {evidence_id}")

    if len(dispositions) != 4:
        _fail(errors, f"Expected 4 adjudicated evidence dispositions; found {len(dispositions)}.")

    counts = step20a.get("counts") or {}
    if counts.get("step9_evidence_records") != 19:
        _fail(errors, "Step9 evidence record count is not 19.")
    if counts.get("step16b_candidates") != 29:
        _fail(errors, "Step16B candidate count is not 29.")
    if counts.get("step16b_unresolved_candidates") != 9:
        _fail(errors, "Expected 9 unresolved candidates.")
    if counts.get("step18_human_verified_fields") != 8:
        _fail(errors, "Expected 8 human-verified metadata fields.")
    if counts.get("step18_evidence_dispositions_reconciled") != 4:
        _fail(errors, "Expected 4 reconciled evidence dispositions.")

    unresolved = step20a.get("unresolved_candidates")
    if not isinstance(unresolved, list) or len(unresolved) != 9:
        _fail(errors, "Unresolved candidate list must contain exactly 9 entries.")
    else:
        for index, candidate in enumerate(unresolved, start=1):
            if candidate.get("disposition") != "REMAINS_REVIEW_REQUIRED":
                _fail(errors, f"Unresolved candidate #{index} is not retained for review.")
            if candidate.get("link_status") not in {
                "NO_MATCH_REVIEW_REQUIRED",
                "AMBIGUOUS_MULTIPLE_EVIDENCE",
                "EXISTING_ID_IN_AMBIGUOUS_MATCH_SET",
            }:
                _fail(errors, f"Unresolved candidate #{index} has an unexpected link status.")

    excluded = step20a.get("excluded_metadata") or {}
    subject = excluded.get("subject") or {}
    if subject.get("status") != "OCR_DERIVED_NOT_SEPARATELY_HUMAN_CONFIRMED":
        _fail(errors, "OCR-derived subject is not explicitly excluded.")
    prior = excluded.get("referenced_document") or {}
    if prior.get("is_current_document_identifier") is not False:
        _fail(errors, "Referenced 2001 order is not explicitly excluded as current identifier.")

    persistence = step20a.get("persistence") or {}
    for flag in ("database_writes", "qdrant_writes", "metadata_committed"):
        if persistence.get(flag) is not False:
            _fail(errors, f"Safety flag {flag} must be false.")
    if persistence.get("approval_required") is not True:
        _fail(errors, "Explicit approval requirement is missing.")

    lineage = step20a.get("lineage") or {}
    for key in ("step9_sha256", "step16b_sha256", "step18_sha256", "step19b_sha256"):
        value = lineage.get(key)
        if not value or len(str(value)) != 64:
            _fail(errors, f"Missing or invalid lineage hash: {key}.")
    if lineage.get("step19b_status") != "AUDIT_PASS_WITH_REVIEW_ITEMS":
        _fail(errors, "Unexpected Step19B audit status.")
    if lineage.get("step19b_review_findings") != 1:
        _fail(errors, "Expected the one known Step19B review finding.")
    else:
        reviews.append("Step19B retains one documented review finding: Step18 predates corrected linkage reports.")

    if unresolved:
        reviews.append("Nine metadata candidates remain unresolved and must stay review-required.")
    if any(not item.get("supporting_evidence_ids") for field, item in metadata.items()
           if field in REQUIRED_FIELDS and field not in {"signatories"}):
        reviews.append("Some human-verified descriptive fields have no direct evidence ID mapping in Step20A; preserve their human-adjudication basis and do not invent links.")
    if subject:
        reviews.append("Subject remains excluded because it was not separately human-confirmed.")

    status = "RECONCILIATION_FAIL" if errors else "RECONCILIATION_PASS_WITH_REVIEW_ITEMS"
    return {
        "schema": "phase2e-step20b-acceptance-reconciliation-v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "decision": "NOT_COMMITTED_REQUIRES_EXPLICIT_USER_APPROVAL",
        "source_document": {
            "filename": source.get("filename"),
            "sha256": source_sha,
            "source_unchanged": source.get("source_unchanged"),
        },
        "accepted_metadata_reconciled": accepted_summary if not errors else {},
        "evidence_reconciliation": {
            "disposition_count": len(dispositions),
            "disposition_ids": sorted(disposition_by_id),
            "referenced_evidence_ids": sorted(referenced_ids),
            "all_referenced_ids_present": all(eid in disposition_by_id for eid in referenced_ids),
        },
        "unresolved_candidates": unresolved if isinstance(unresolved, list) else [],
        "counts": counts,
        "review_items": reviews,
        "failures": errors,
        "safety": {
            "database_connections": False,
            "database_writes": False,
            "qdrant_connections": False,
            "qdrant_writes": False,
            "ocr_execution": False,
            "source_report_modification": False,
            "metadata_committed": False,
            "explicit_approval_required": True,
        },
        "lineage": lineage,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run read-only Step20B acceptance reconciliation.")
    parser.add_argument("--step20a", required=True, help="Path to Step20A preview JSON.")
    parser.add_argument("--output", required=True, help="Path for Step20B reconciliation JSON.")
    args = parser.parse_args()

    input_path = Path(args.step20a)
    output_path = Path(args.output)
    with input_path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("Step20A report root must be a JSON object.")

    result = reconcile(data)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = output_path.with_suffix(output_path.suffix + ".tmp")
    with temp_path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    temp_path.replace(output_path)

    print(f"STATUS: {result['status']}")
    print(f"FAILURES: {len(result['failures'])}")
    print(f"REVIEW ITEMS: {len(result['review_items'])}")
    print(f"UNRESOLVED CANDIDATES: {len(result['unresolved_candidates'])}")
    print(f"OUTPUT: {output_path}")
    return 0 if not result["failures"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
