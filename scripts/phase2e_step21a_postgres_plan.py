#!/usr/bin/env python3
"""Step21A: read-only PostgreSQL persistence plan builder.

Consumes Step9 OCR/PostgreSQL mapping output, Step20A acceptance preview,
and Step20B reconciliation. Produces a JSON plan only. No DB drivers, network,
PostgreSQL, Qdrant, OCR, or source/report modifications are used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


STEP20A_SCHEMA = "phase2e-step20a-metadata-acceptance-preview-v1"
STEP20B_SCHEMA = "phase2e-step20b-acceptance-reconciliation-v1"
EXPECTED_SHA = "c56e99305305f394954b758ea30c21631fcf68eb5a8c63439f1c9b4c5fa00a2c"
REQUIRED_FIELDS = (
    "document_type", "document_number", "document_date", "file_number",
    "issuing_authority", "issuing_office", "jurisdiction", "signatories",
)


class PlanError(ValueError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        value = json.load(f)
    if not isinstance(value, dict):
        raise PlanError(f"{path.name}: JSON root must be an object")
    return value


def _verified_value(metadata: dict[str, Any], field: str) -> dict[str, Any]:
    item = metadata.get(field)
    if not isinstance(item, dict) or item.get("verification_status") != "HUMAN_VERIFIED":
        raise PlanError(f"{field} is not HUMAN_VERIFIED")
    value = item.get("value")
    if value is None or value == "" or value == []:
        raise PlanError(f"{field} has no accepted value")
    return item


def build_plan(step9: dict[str, Any], step20a: dict[str, Any], step20b: dict[str, Any],
               step9_sha: str | None = None, step20a_sha: str | None = None,
               step20b_sha: str | None = None) -> dict[str, Any]:
    if step20a.get("schema") != STEP20A_SCHEMA:
        raise PlanError("Unexpected Step20A schema")
    if step20b.get("schema") != STEP20B_SCHEMA:
        raise PlanError("Unexpected Step20B schema")
    if step20a.get("status") != "PREVIEW_READY_REQUIRES_HUMAN_APPROVAL":
        raise PlanError("Step20A is not preview-ready")
    if step20b.get("status") != "RECONCILIATION_PASS_WITH_REVIEW_ITEMS":
        raise PlanError("Step20B reconciliation did not pass")
    if step20b.get("failures") != []:
        raise PlanError("Step20B contains failures")
    if step20b.get("decision") != "NOT_COMMITTED_REQUIRES_EXPLICIT_USER_APPROVAL":
        raise PlanError("Step20B decision is not the expected uncommitted state")

    safety = step20b.get("safety") or {}
    required_false = (
        "database_connections", "database_writes", "qdrant_connections",
        "qdrant_writes", "ocr_execution", "source_report_modification",
        "metadata_committed",
    )
    if any(safety.get(k) is not False for k in required_false):
        raise PlanError("Step20B safety flags do not prove a read-only run")
    if safety.get("explicit_approval_required") is not True:
        raise PlanError("Explicit approval requirement missing")

    accepted = step20a.get("accepted_metadata_preview") or {}
    for field in REQUIRED_FIELDS:
        _verified_value(accepted, field)
    signatory_values = accepted["signatories"]["value"]
    if not isinstance(signatory_values, list) or not signatory_values:
        raise PlanError("signatories must be a non-empty list")
    for index, person in enumerate(signatory_values, start=1):
        if not isinstance(person, dict):
            raise PlanError(f"signatory #{index} must be an object")
        if person.get("verification_status") != "HUMAN_VERIFIED":
            raise PlanError(f"signatory #{index} is not HUMAN_VERIFIED")
        if not str(person.get("name") or "").strip() or not str(person.get("designation") or "").strip():
            raise PlanError(f"signatory #{index} is missing name or designation")

    source = step20a.get("source_document") or {}
    source_sha = source.get("sha256")
    if source_sha != EXPECTED_SHA or source.get("source_unchanged") is not True:
        raise PlanError("Step20A source SHA or unchanged flag does not match the reviewed source")
    step9_records = step9.get("postgres_records") or {}
    document_base = step9_records.get("document") or {}
    if document_base.get("source_sha256") != source_sha:
        raise PlanError("Step9 document source SHA does not match Step20A")
    if document_base.get("stable_key") != f"sha256:{source_sha}":
        raise PlanError("Step9 stable_key does not match the source SHA")
    if step9.get("manifest", {}).get("document", {}).get("source_sha256") not in (None, source_sha):
        raise PlanError("Step9 manifest source SHA conflicts with accepted source SHA")

    pages = step9_records.get("pages")
    evidence = step9_records.get("evidence")
    if not isinstance(pages, list) or len(pages) != 3:
        raise PlanError("Expected exactly three source page records")
    if not isinstance(evidence, list) or len(evidence) != 19:
        raise PlanError("Expected exactly 19 OCR evidence records")

    page_numbers = [p.get("page_number") for p in pages]
    if page_numbers != [1, 2, 3]:
        raise PlanError("Page records must be ordered and numbered 1, 2, 3")
    page_by_number = {p["page_number"]: p for p in pages}

    evidence_ids = set()
    evidence_plan = []
    for record in evidence:
        evidence_id = record.get("evidence_id")
        page_number = record.get("page_number")
        if not evidence_id or evidence_id in evidence_ids:
            raise PlanError(f"Missing or duplicate evidence ID: {evidence_id!r}")
        evidence_ids.add(evidence_id)
        if page_number not in page_by_number:
            raise PlanError(f"Evidence {evidence_id} points to an unknown page")
        if record.get("verification_status") != "unverified":
            raise PlanError(f"Unexpected OCR verification status for {evidence_id}")
        bbox = record.get("bbox")
        if bbox is None:
            bbox = (((record.get("provenance") or {}).get("locator") or {}).get("extra") or {}).get("bbox")
        evidence_plan.append({
            **record,
            "page_id": None,
            "bbox": bbox,
            "page_id_resolution": "RESOLVE_FROM_INSERTED_DOCUMENT_PAGE_BY_PAGE_NUMBER",
            "verification_status": "unverified",
        })

    dispositions = {d.get("evidence_id"): d for d in step20a.get("evidence_dispositions", [])}
    if len(dispositions) != 4:
        raise PlanError("Expected four adjudicated evidence dispositions")
    if not set(dispositions).issubset(evidence_ids):
        raise PlanError("An adjudicated evidence ID is absent from the Step9 evidence records")

    unresolved = step20b.get("unresolved_candidates")
    if not isinstance(unresolved, list) or len(unresolved) != 9:
        raise PlanError("All nine unresolved candidates must be retained")
    if any(x.get("disposition") != "REMAINS_REVIEW_REQUIRED" for x in unresolved):
        raise PlanError("An unresolved candidate is not retained for review")

    doc_type = accepted["document_type"]["value"]
    doc_number = accepted["document_number"]["value"]
    file_number = accepted["file_number"]["value"]
    issue_date = accepted["document_date"]["normalized_iso_date"]
    office = accepted["issuing_office"]["value"]
    authority = accepted["issuing_authority"]["value"]
    jurisdiction = accepted["jurisdiction"]["value"]
    signatories = accepted["signatories"]["value"]

    if doc_type != "circular" or issue_date != "2026-12-01":
        raise PlanError("Reviewed document type/date differ from the approved Step20A values")

    # Preserve the parser's source-derived document shell. Only replace fields
    # explicitly human-verified in Step20A; do not promote the excluded subject.
    document_row = dict(document_base)
    document_row.update({
        "document_type": doc_type,
        "issuing_office": office,
        "subject": None,
        "issuing_org_id": None,
        "jurisdiction_id": None,
        "search_text": "\n\n".join((p.get("extracted_text") or p.get("native_text") or "") for p in pages).strip(),
    })
    metadata_json = dict(document_row.get("metadata") or {})
    metadata_json["human_verified_acceptance"] = {
        "document_number": doc_number,
        "document_date": accepted["document_date"]["value"],
        "document_date_iso": issue_date,
        "file_number": file_number,
        "issuing_authority": authority,
        "issuing_office": office,
        "jurisdiction": jurisdiction,
        "signatories": signatories,
        "verification_status": "HUMAN_VERIFIED",
        "step20a_sha256": step20a_sha,
        "step20b_sha256": step20b_sha,
    }
    metadata_json["review_controls"] = {
        "unresolved_candidate_count": 9,
        "unresolved_candidates": unresolved,
        "subject_excluded": True,
        "prior_document_reference_excluded_as_current_identifier": True,
        "organization_registry_resolution_required": True,
        "jurisdiction_registry_resolution_required": True,
        "signatory_evidence_linkage_unresolved": True,
    }
    document_row["metadata"] = metadata_json

    pages_plan = []
    for page in pages:
        pages_plan.append({
            "document_id": "RESOLVE_FROM_UPSERTED_DOCUMENT",
            "page_number": page["page_number"],
            "page_label": page.get("page_label"),
            "native_text": page.get("native_text"),
            "extracted_text": page.get("extracted_text"),
            "text_language": page.get("text_language", "und"),
            "extraction_method": page.get("extraction_method", "unknown"),
            "page_sha256": page.get("page_sha256"),
            "page_metadata": page.get("page_metadata") or {},
        })

    # Identifier and date rows use only adjudicated evidence links.
    identifiers = [
        {
            "document_id": "RESOLVE_FROM_UPSERTED_DOCUMENT",
            "identifier_type": "circular_number",
            "identifier_value": doc_number,
            "normalized_value": doc_number,
            "issuing_authority": authority,
            "evidence_id": next((eid for eid, d in dispositions.items()
                                 if d.get("role") == "PRIMARY_COMPOSITE_CIRCULAR_NUMBER_AND_DATE_SUPPORT"), None),
        },
        {
            "document_id": "RESOLVE_FROM_UPSERTED_DOCUMENT",
            "identifier_type": "file_number",
            "identifier_value": file_number,
            "normalized_value": file_number,
            "issuing_authority": authority,
            "evidence_id": next((eid for eid, d in dispositions.items()
                                 if d.get("role") == "FILE_NUMBER"), None),
        },
    ]
    date_evidence = next((eid for eid, d in dispositions.items()
                          if d.get("role") == "PRIMARY_COMPOSITE_CIRCULAR_NUMBER_AND_DATE_SUPPORT"), None)
    dates = [{
        "document_id": "RESOLVE_FROM_UPSERTED_DOCUMENT",
        "date_type": "issue_date",
        "date_value": issue_date,
        "date_text": accepted["document_date"]["value"],
        "calendar_system": "gregorian",
        "evidence_id": date_evidence,
        "confidence": None,
    }]

    parties = [{
        "document_id": "RESOLVE_FROM_UPSERTED_DOCUMENT",
        "person_name": person["name"],
        "role": "signatory",
        "designation": person["designation"],
        "organization_id": None,
        "jurisdiction_id": None,
        "evidence_id": None,
        "party_metadata": {
            "verification_status": "HUMAN_VERIFIED",
            "basis": person.get("basis"),
            "evidence_linkage": "NOT_ASSIGNED_IN_STEP18; DO_NOT_INFER",
        },
    } for person in signatories]

    return {
        "schema": "phase2e-step21a-postgres-persistence-plan-v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "PLAN_READY_REQUIRES_SCHEMA_PREFLIGHT_AND_EXPLICIT_APPROVAL",
        "decision": "NO_DATABASE_WRITE_AUTHORIZED",
        "source_document": {
            "filename": source.get("filename"),
            "sha256": source_sha,
            "stable_key": document_base["stable_key"],
        },
        "target_tables": {
            "htdoc.documents": {"operation": "UPSERT_BY_stable_key", "row": document_row},
            "htdoc.document_pages": {"operation": "UPSERT_BY_document_id_page_number", "rows": pages_plan},
            "htdoc.evidence_records": {
                "operation": "UPSERT_BY_evidence_id",
                "rows": evidence_plan,
                "verification_policy": "Keep all OCR evidence unverified; human-verified metadata does not automatically verify the OCR record.",
            },
            "htdoc.document_identifiers": {"operation": "UPSERT_BY_identifier_type_normalized_value_document_id", "rows": identifiers},
            "htdoc.document_dates": {"operation": "INSERT_OR_RECONCILE_ISSUE_DATE", "rows": dates},
            "htdoc.document_parties": {"operation": "INSERT_SIGNATORIES_WITHOUT_UNSUPPORTED_EVIDENCE_LINKS", "rows": parties},
        },
        "deferred_resolution": [
            {"field": "issuing_authority", "value": authority, "target": "htdoc.organizations", "action": "LOOKUP_EXISTING_CANONICAL_ORGANIZATION; do not create automatically", "foreign_key": "issuing_org_id"},
            {"field": "jurisdiction", "value": jurisdiction, "target": "htdoc.jurisdictions", "action": "LOOKUP_EXISTING_CANONICAL_JURISDICTION; do not create automatically", "foreign_key": "jurisdiction_id"},
            {"field": "signatory_evidence", "value": [p["name"] for p in signatories], "target": "htdoc.evidence_records", "action": "NO_DIRECT_EVIDENCE_ID_ASSIGNED; do not infer"},
            {"field": "prior_document_reference", "value": "1311-GAD of 2001", "target": "htdoc.document_relationships", "action": "DEFER until target document identity is independently resolved"},
        ],
        "indexing_outbox": {
            "planned": True,
            "operation": "upsert",
            "entity_type": "document",
            "entity_key": document_base["stable_key"],
            "write_now": False,
            "note": "Outbox enqueue belongs in the same approved PostgreSQL transaction; no Qdrant operation in this step.",
        },
        "counts": {
            "document_rows": 1,
            "page_rows": len(pages_plan),
            "evidence_rows": len(evidence_plan),
            "identifier_rows": len(identifiers),
            "date_rows": len(dates),
            "signatory_rows": len(parties),
            "unresolved_candidates": len(unresolved),
            "adjudicated_evidence_dispositions": len(dispositions),
        },
        "review_gates": [
            "Run live read-only schema/row preflight against current PostgreSQL; schema snapshot is historical and must not be assumed current.",
            "Resolve issuing organization and jurisdiction against existing canonical registry rows.",
            "Check stable_key/source_sha256 for an existing document; if found, compare and stop on any conflicting content.",
            "Confirm actual Step11 corrected bbox mapping before persistence; current plan only uses bbox already present in Step9 provenance.",
            "Keep OCR evidence verification_status=unverified unless a separate explicit evidence-verification decision is approved.",
            "Do not set subject; it remains excluded.",
            "Do not create a relationship to the 2001 order until that target document is independently identified.",
            "Review all 9 unresolved metadata candidates; preserve them as unresolved.",
            "Execute persistence and outbox enqueue atomically in one transaction with rollback verification.",
        ],
        "lineage": {
            "step9_report_sha256": step9_sha,
            "step20a_report_sha256": step20a_sha,
            "step20b_report_sha256": step20b_sha,
        },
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
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build read-only Step21A PostgreSQL persistence plan.")
    parser.add_argument("--step9", required=True)
    parser.add_argument("--step20a", required=True)
    parser.add_argument("--step20b", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    p9, p20a, p20b, out = map(Path, (args.step9, args.step20a, args.step20b, args.output))
    plan = build_plan(
        load_json(p9), load_json(p20a), load_json(p20b),
        sha256_file(p9), sha256_file(p20a), sha256_file(p20b),
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(plan, f, ensure_ascii=False, indent=2)
        f.write("\n")
    tmp.replace(out)
    print(f"STATUS: {plan['status']}")
    print(f"COUNTS: {json.dumps(plan['counts'], sort_keys=True)}")
    print(f"SAFETY: database_writes={plan['safety']['database_writes']}, qdrant_writes={plan['safety']['qdrant_writes']}")
    print(f"OUTPUT: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
