from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

EXPECTED_SOURCE_SHA256 = "c56e99305305f394954b758ea30c21631fcf68eb5a8c63439f1c9b4c5fa00a2c"

# Only evidence explicitly adjudicated in Step18 is eligible for direct evidence attachment.
EVIDENCE_ROLES = {
    "011df680-d000-5bce-9495-d7d5cf585a2c": {
        "page_number": 1,
        "role": "PRIMARY_COMPOSITE_CIRCULAR_NUMBER_AND_DATE_SUPPORT",
    },
    "0e5c8fa7-d0c9-56f7-b657-1e24869686c6": {
        "page_number": 1,
        "role": "REDUNDANT_DATE_SEGMENTATION_NOT_PRIMARY_SUPPORT",
    },
    "b3201104-43b0-5d03-a1b4-568aaa49ddd3": {
        "page_number": 2,
        "role": "REPEATED_DOCUMENT_DATE",
    },
    "c5696761-99df-550d-a236-c436813a21e8": {
        "page_number": 2,
        "role": "FILE_NUMBER",
    },
}

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()

def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8-sig") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object: {path}")
    return data

def evidence_index(step9: dict[str, Any]) -> dict[str, dict[str, Any]]:
    pages = (step9.get("manifest") or {}).get("pages")
    if not isinstance(pages, list):
        raise ValueError("Step9 manifest.pages is missing or invalid")
    index: dict[str, dict[str, Any]] = {}
    for page in pages:
        if not isinstance(page, dict):
            continue
        page_number = page.get("page_number")
        for evidence in page.get("evidence") or []:
            if not isinstance(evidence, dict):
                continue
            evidence_id = str(evidence.get("evidence_id") or "").strip()
            if not evidence_id:
                continue
            if evidence_id in index:
                raise ValueError(f"Duplicate Step9 evidence ID: {evidence_id}")
            locator = evidence.get("locator") or {}
            index[evidence_id] = {
                "page_number": locator.get("page_number", page_number),
                "text": evidence.get("text", ""),
            }
    return index

def accepted_value(record: Any, field: str) -> dict[str, Any]:
    if not isinstance(record, dict):
        raise ValueError(f"Step18 accepted_metadata.{field} is missing or invalid")
    if record.get("status") != "HUMAN_VERIFIED":
        raise ValueError(f"Refusing non-human-verified metadata field: {field}")
    value = record.get("value")
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ValueError(f"Human-verified metadata field has an empty value: {field}")
    return {"value": value, "verification_status": "HUMAN_VERIFIED", "basis": record.get("basis")}

def build_preview(step9_path: Path, step16b_path: Path, step18_path: Path, step19b_path: Path) -> dict[str, Any]:
    step9 = load_json(step9_path)
    step16b = load_json(step16b_path)
    step18 = load_json(step18_path)
    step19b = load_json(step19b_path)

    source = step9.get("source") or {}
    source_sha = source.get("sha256")
    if source_sha != EXPECTED_SOURCE_SHA256 or source.get("sha256_after") != source_sha:
        raise ValueError("Step9 source hash does not match the reviewed source PDF or before/after hashes differ")
    if (step18.get("document") or {}).get("source_sha256") != source_sha:
        raise ValueError("Step18 source SHA does not match Step9")
    if step19b.get("status") not in {"AUDIT_PASS", "AUDIT_PASS_WITH_REVIEW_ITEMS"}:
        raise ValueError("Step19B is not in an accepted audit-pass state")
    # Step19B stores fail_findings/review_findings inside its summary object.
    # Accept the top-level form as a compatibility fallback, but fail closed if absent.
    step19b_summary = step19b.get("summary") or {}
    fail_count_raw = step19b_summary.get("fail_findings", step19b.get("fail_findings"))
    if fail_count_raw is None or int(fail_count_raw) != 0:
        raise ValueError(f"Step19B failure count is missing or non-zero: {fail_count_raw!r}")
    if not isinstance(step16b.get("evidence_links"), list) or len(step16b["evidence_links"]) != 29:
        raise ValueError("Step16B must contain exactly 29 evidence-link candidate records")
    if int(step16b.get("unresolved_count", -1)) != 9:
        raise ValueError("Step16B unresolved count differs from the reviewed baseline")

    idx = evidence_index(step9)
    dispositions = step18.get("evidence_dispositions")
    if not isinstance(dispositions, list) or len(dispositions) != 4:
        raise ValueError("Step18 must contain exactly four explicit evidence dispositions")

    disposition_by_id = {}
    for disposition in dispositions:
        evidence_id = str(disposition.get("evidence_id") or "").strip()
        if evidence_id not in EVIDENCE_ROLES or evidence_id not in idx:
            raise ValueError(f"Step18 disposition references an unexpected/missing Step9 evidence ID: {evidence_id}")
        expected = EVIDENCE_ROLES[evidence_id]
        if int(disposition.get("page_number", -1)) != expected["page_number"]:
            raise ValueError(f"Step18 page mismatch for evidence ID: {evidence_id}")
        if idx[evidence_id].get("page_number") is not None and int(idx[evidence_id]["page_number"]) != expected["page_number"]:
            raise ValueError(f"Step9 page mismatch for evidence ID: {evidence_id}")
        disposition_by_id[evidence_id] = disposition
    if set(disposition_by_id) != set(EVIDENCE_ROLES):
        raise ValueError("The four expected human-adjudicated evidence dispositions are not all present")

    metadata = step18.get("accepted_metadata") or {}
    fields = (
        "document_type", "document_number", "document_date", "file_number",
        "issuing_authority", "issuing_office", "jurisdiction", "signatories",
    )
    accepted = {}
    for field in fields:
        if field == "signatories":
            signatories = metadata.get("signatories")
            if not isinstance(signatories, list) or not signatories:
                raise ValueError("Step18 accepted_metadata.signatories must be a non-empty list")
            verified_signatories = []
            for index, person in enumerate(signatories, start=1):
                if not isinstance(person, dict) or person.get("status") != "HUMAN_VERIFIED":
                    raise ValueError(f"Refusing non-human-verified signatory record #{index}")
                if not str(person.get("name") or "").strip() or not str(person.get("designation") or "").strip():
                    raise ValueError(f"Signatory record #{index} is missing name or designation")
                verified_signatories.append({
                    "name": person["name"],
                    "designation": person["designation"],
                    "verification_status": "HUMAN_VERIFIED",
                    "basis": person.get("basis"),
                })
            accepted[field] = {
                "value": verified_signatories,
                "verification_status": "HUMAN_VERIFIED",
                "supporting_evidence_ids": [],
            }
        else:
            accepted[field] = accepted_value(metadata.get(field), field)

    # Do not promote OCR-derived subject wording or the referenced 2001 order into this document's identity.
    accepted["document_date"]["normalized_iso_date"] = metadata["document_date"].get("normalized_iso_date")
    accepted["document_number"]["supporting_evidence_ids"] = [
        "011df680-d000-5bce-9495-d7d5cf585a2c"
    ]
    accepted["document_date"]["supporting_evidence_ids"] = [
        "011df680-d000-5bce-9495-d7d5cf585a2c",
        "b3201104-43b0-5d03-a1b4-568aaa49ddd3",
    ]
    accepted["file_number"]["supporting_evidence_ids"] = [
        "c5696761-99df-550d-a236-c436813a21e8"
    ]
    # These fields are human-verified by visual inspection, but Step18 did not assign
    # a specific evidence_id disposition to them. Do not invent one.
    for field in ("document_type", "issuing_authority", "issuing_office", "jurisdiction", "signatories"):
        accepted[field]["supporting_evidence_ids"] = []

    unresolved = [
        {
            "candidate_id": item.get("candidate_id"),
            "field": item.get("field"),
            "candidate_value": item.get("value"),
            "link_status": item.get("link_status"),
            "matched_evidence_ids": item.get("matched_evidence_ids") or [],
            "disposition": "REMAINS_REVIEW_REQUIRED",
        }
        for item in step16b["evidence_links"]
        if item.get("link_status") in {
            "NO_MATCH_REVIEW_REQUIRED", "AMBIGUOUS_MULTIPLE_EVIDENCE",
            "EXISTING_ID_IN_AMBIGUOUS_MATCH_SET", "CONFLICT_EXISTING_EVIDENCE_ID",
        }
    ]

    return {
        "schema": "phase2e-step20a-metadata-acceptance-preview-v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "PREVIEW_READY_REQUIRES_HUMAN_APPROVAL",
        "source_document": {
            "filename": (step18.get("document") or {}).get("source_filename"),
            "sha256": source_sha,
            "source_unchanged": True,
        },
        "accepted_metadata_preview": accepted,
        "excluded_metadata": {
            "subject": {
                "value": (metadata.get("subject") or {}).get("value"),
                "status": (metadata.get("subject") or {}).get("status"),
                "reason": "OCR-derived and not separately human-confirmed; excluded from accepted metadata.",
            },
            "referenced_document": step18.get("referenced_document"),
            "reason": "The 1311-GAD of 2001 reference is not the current circular's identifier.",
        },
        "evidence_dispositions": [
            {
                "evidence_id": evidence_id,
                "page_number": EVIDENCE_ROLES[evidence_id]["page_number"],
                "role": EVIDENCE_ROLES[evidence_id]["role"],
                "human_action": disposition_by_id[evidence_id].get("action"),
            }
            for evidence_id in EVIDENCE_ROLES
        ],
        "unresolved_candidates": unresolved,
        "counts": {
            "step9_evidence_records": len(idx),
            "step16b_candidates": len(step16b["evidence_links"]),
            "step16b_unresolved_candidates": len(unresolved),
            "step18_human_verified_fields": len(fields),
            "step18_evidence_dispositions_reconciled": len(disposition_by_id),
        },
        "persistence": {
            "database_writes": False,
            "qdrant_writes": False,
            "metadata_committed": False,
            "approval_required": True,
        },
        "lineage": {
            "step9_sha256": sha256_file(step9_path),
            "step16b_sha256": sha256_file(step16b_path),
            "step18_sha256": sha256_file(step18_path),
            "step19b_sha256": sha256_file(step19b_path),
            "step19b_status": step19b.get("status"),
            "step19b_review_findings": step19b_summary.get("review_findings", step19b.get("review_findings")),
        },
    }

def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only Step20A human-verified metadata acceptance preview")
    parser.add_argument("--step9", required=True, type=Path)
    parser.add_argument("--step16b", required=True, type=Path)
    parser.add_argument("--step18", required=True, type=Path)
    parser.add_argument("--step19b", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    preview = build_preview(args.step9, args.step16b, args.step18, args.step19b)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temp = args.output.with_suffix(args.output.suffix + ".tmp")
    temp.write_text(json.dumps(preview, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(args.output)
    print(json.dumps({
        "status": preview["status"],
        "accepted_metadata_fields": len(preview["accepted_metadata_preview"]),
        "unresolved_candidates": preview["counts"]["step16b_unresolved_candidates"],
        "evidence_dispositions_reconciled": preview["counts"]["step18_evidence_dispositions_reconciled"],
        "database_writes": False,
        "qdrant_writes": False,
        "metadata_committed": False,
        "output": str(args.output.resolve()),
    }, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
