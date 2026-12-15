from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

EXPECTED_SOURCE_SHA256 = "c56e99305305f394954b758ea30c21631fcf68eb5a8c63439f1c9b4c5fa00a2c"
ADJUDICATED_EVIDENCE = {
    "011df680-d000-5bce-9495-d7d5cf585a2c": {"page": 1, "role": "PRIMARY_COMPOSITE_CIRCULAR_NUMBER_AND_DATE_SUPPORT"},
    "0e5c8fa7-d0c9-56f7-b657-1e24869686c6": {"page": 1, "role": "REDUNDANT_DATE_SEGMENTATION"},
    "b3201104-43b0-5d03-a1b4-568aaa49ddd3": {"page": 2, "role": "REPEATED_DOCUMENT_DATE"},
    "c5696761-99df-550d-a236-c436813a21e8": {"page": 2, "role": "FILE_NUMBER"},
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8-sig") as f:
        value = json.load(f)
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def norm_id(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def norm_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def evidence_index(ocr: dict[str, Any]) -> dict[str, dict[str, Any]]:
    pages = ((ocr.get("manifest") or {}).get("pages"))
    if not isinstance(pages, list):
        raise ValueError("Step9 manifest.pages is missing or invalid")
    result: dict[str, dict[str, Any]] = {}
    for page in pages:
        if not isinstance(page, dict):
            continue
        page_no = page.get("page_number")
        for item in page.get("evidence") or []:
            if not isinstance(item, dict):
                continue
            eid = norm_id(item.get("evidence_id"))
            if not eid:
                continue
            loc = item.get("locator") or {}
            resolved = loc.get("page_number", page_no)
            if eid in result:
                raise ValueError(f"Duplicate evidence ID in Step9: {eid}")
            result[eid] = {"page_number": resolved, "text": item.get("text", ""), "text_sha256": item.get("text_sha256")}
    return result


def candidate_map(step16: dict[str, Any]) -> dict[str, dict[str, Any]]:
    records = step16.get("evidence_links")
    if not isinstance(records, list):
        raise ValueError("Step16B evidence_links list missing")
    result: dict[str, dict[str, Any]] = {}
    for item in records:
        if not isinstance(item, dict):
            continue
        cid = norm_id(item.get("candidate_id"))
        if not cid:
            continue
        if cid in result:
            raise ValueError(f"Duplicate candidate ID in Step16B: {cid}")
        result[cid] = item
    return result


def build_audit(step9_path: Path, step16_path: Path, step17_path: Path, step18_path: Path) -> dict[str, Any]:
    ocr, s16, s17, s18 = map(load_json, (step9_path, step16_path, step17_path, step18_path))
    source_sha = ((ocr.get("source") or {}).get("sha256"))
    if source_sha != EXPECTED_SOURCE_SHA256:
        raise ValueError("Step9 source SHA does not match the human-reviewed PDF")
    if ((ocr.get("source") or {}).get("sha256_after")) != source_sha:
        raise ValueError("Step9 source before/after SHA mismatch")

    idx = evidence_index(ocr)
    links = candidate_map(s16)
    investigations = s17.get("investigations") or []
    s17_by_id: dict[str, dict[str, Any]] = {}
    for item in investigations:
        if isinstance(item, dict):
            cid = norm_id(item.get("candidate_id"))
            if cid in s17_by_id:
                raise ValueError(f"Duplicate Step17B investigation candidate: {cid}")
            s17_by_id[cid] = item

    actual_s9_hash = sha256_file(step9_path)
    actual_s16_hash = sha256_file(step16_path)
    actual_s17_hash = sha256_file(step17_path)
    actual_s18_hash = sha256_file(step18_path)
    s17_inputs = s17.get("inputs") or {}
    s18_inputs = s18.get("input_reports") or {}

    findings: list[dict[str, Any]] = []
    def add(code: str, severity: str, detail: str, disposition: str) -> None:
        findings.append({"code": code, "severity": severity, "detail": detail, "disposition": disposition})

    # Report lineage: Step17B must be downstream of these exact Step9/Step16B bytes.
    step17_linkage_hash_ok = s17_inputs.get("linkage_sha256") == actual_s16_hash
    step17_ocr_hash_ok = s17_inputs.get("ocr_sha256") == actual_s9_hash
    if not step17_linkage_hash_ok:
        add("STEP17B_LINKAGE_HASH_MISMATCH", "FAIL", "Step17B linkage_sha256 does not match the supplied Step16B file.", "Regenerate Step17B from this exact Step16B report.")
    if not step17_ocr_hash_ok:
        add("STEP17B_OCR_HASH_MISMATCH", "FAIL", "Step17B ocr_sha256 does not match the supplied Step9 report.", "Regenerate Step17B from this exact Step9 report.")

    # Step18 is intentionally earlier than the B reports; preserve human decisions but flag stale lineage.
    step18_step16_hash = s18_inputs.get("step16_evidence_linkage_sha256")
    step18_step17_hash = s18_inputs.get("step17_resolution_investigation_sha256")
    step18_lineage_current = step18_step16_hash == actual_s16_hash and step18_step17_hash == actual_s17_hash
    if not step18_lineage_current:
        add("STEP18_PRECEDES_CORRECTED_LINKAGE_REPORTS", "REVIEW", "Step18 human adjudication references the original Step16/Step17 hashes, not the corrected Step16B/Step17B files. Its visual observations and explicit evidence dispositions remain usable, but its embedded candidate-link statuses are historical.", "Treat Step18 as the human decision record; compare its adjudicated evidence IDs against Step9 and the corrected reports without importing its old linkage statuses.")

    # Counts and status distribution.
    status_counts: dict[str, int] = {}
    missing_evidence_ids: list[dict[str, str]] = []
    page_mismatches: list[dict[str, Any]] = []
    for cid, record in links.items():
        status = str(record.get("link_status") or "")
        status_counts[status] = status_counts.get(status, 0) + 1
        ids = [norm_id(x) for x in (record.get("matched_evidence_ids") or []) if norm_id(x)]
        for eid in ids:
            if eid not in idx:
                missing_evidence_ids.append({"candidate_id": cid, "evidence_id": eid})
        page_raw = record.get("page")
        try:
            candidate_page = int(page_raw) if page_raw not in (None, "") else None
        except (TypeError, ValueError):
            candidate_page = None
        if candidate_page is not None:
            for eid in ids:
                if eid in idx and idx[eid].get("page_number") is not None and int(idx[eid]["page_number"]) != candidate_page:
                    page_mismatches.append({"candidate_id": cid, "candidate_page": candidate_page, "evidence_id": eid, "evidence_page": idx[eid].get("page_number")})

    expected_counts = {"candidate_count": 29, "ocr_evidence_count": 19, "linked_count": 20, "unresolved_count": 9}
    actual_counts = {
        "candidate_count": len(links),
        "ocr_evidence_count": len(idx),
        "linked_count": int(s16.get("linked_count", -1)),
        "unresolved_count": int(s16.get("unresolved_count", -1)),
    }
    if actual_counts != expected_counts:
        add("STEP16B_COUNTS_DIFFER_FROM_REVIEWED_RUN", "REVIEW", f"Expected {expected_counts}; observed {actual_counts}.", "Confirm that the intended Step16B run was supplied.")
    if missing_evidence_ids:
        add("MATCHED_EVIDENCE_ID_NOT_IN_STEP9", "FAIL", f"{len(missing_evidence_ids)} matched IDs are absent from the Step9 evidence index.", "Investigate report integrity; do not repair links automatically.")
    if page_mismatches:
        add("CROSS_PAGE_MATCH_IN_STEP16B", "FAIL", f"{len(page_mismatches)} candidate-to-evidence links disagree on page number.", "Inspect locator and matching logic; do not relink automatically.")

    # Step17B must contain precisely the unresolved Step16B candidates, and raw records must agree.
    unresolved_ids = {cid for cid, rec in links.items() if rec.get("link_status") in {"NO_MATCH_REVIEW_REQUIRED", "AMBIGUOUS_MULTIPLE_EVIDENCE", "EXISTING_ID_IN_AMBIGUOUS_MATCH_SET", "CONFLICT_EXISTING_EVIDENCE_ID"}}
    investigated_ids = set(s17_by_id)
    missing_investigation = sorted(unresolved_ids - investigated_ids)
    unexpected_investigation = sorted(investigated_ids - unresolved_ids)
    raw_diffs: list[dict[str, Any]] = []
    for cid, inv in s17_by_id.items():
        raw = inv.get("raw_candidate_record") or {}
        src = links.get(cid)
        if src is None:
            continue
        fields = ("link_status", "matched_evidence_ids", "existing_evidence_id", "linked_evidence_id", "page", "candidate_id")
        diff = {}
        for field in fields:
            left, right = src.get(field), raw.get(field)
            if field == "existing_evidence_id":
                equal = norm_id(left) == norm_id(right)
            elif field == "matched_evidence_ids":
                equal = [norm_id(x) for x in (left or [])] == [norm_id(x) for x in (right or [])]
            else:
                equal = left == right
            if not equal:
                diff[field] = {"step16b": left, "step17b_raw": right}
        if diff:
            raw_diffs.append({"candidate_id": cid, "differences": diff})
    if missing_investigation or unexpected_investigation:
        add("STEP17B_UNRESOLVED_CANDIDATE_SET_MISMATCH", "FAIL", f"Missing investigations={missing_investigation}; unexpected investigations={unexpected_investigation}.", "Regenerate or inspect Step17B candidate selection.")
    if raw_diffs:
        add("STEP17B_RAW_CANDIDATE_RECORD_DRIFT", "FAIL", f"{len(raw_diffs)} Step17B embedded raw records differ from Step16B.", "Inspect serialization; do not accept diagnostic decisions until reconciled.")

    # Step18 human evidence dispositions: verify ID, page and excerpt against Step9.
    adjudication_checks = []
    for disp in s18.get("evidence_dispositions") or []:
        eid = norm_id(disp.get("evidence_id"))
        source = idx.get(eid)
        expected_page = disp.get("page_number")
        actual_page = source.get("page_number") if source else None
        excerpt_ok = bool(source and norm_text(disp.get("text_excerpt")) in norm_text(source.get("text")))
        page_ok = source is not None and str(actual_page) == str(expected_page)
        adjudication_checks.append({"evidence_id": eid, "exists_in_step9": source is not None, "expected_page": expected_page, "actual_page": actual_page, "page_matches": page_ok, "excerpt_contained_in_source_text": excerpt_ok, "role": disp.get("role"), "action": disp.get("action")})
    bad_adjudications = [x for x in adjudication_checks if not x["exists_in_step9"] or not x["page_matches"] or not x["excerpt_contained_in_source_text"]]
    if bad_adjudications:
        add("HUMAN_ADJUDICATION_EVIDENCE_NOT_RECONCILED", "FAIL", f"{len(bad_adjudications)} Step18 evidence dispositions do not reconcile to Step9 ID/page/text.", "Review the original PDF and OCR manifest before relying on the disposition.")

    # Explicitly test the two formerly-conflicting candidate IDs remain ambiguous, not force-linked.
    corrected_conflicts = []
    for cid, expected_eid in (("4307c372ee5bd92aec5d", "011df680-d000-5bce-9495-d7d5cf585a2c"), ("5c397562cd1b29c8cd28", "0e5c8fa7-d0c9-56f7-b657-1e24869686c6")):
        rec = links.get(cid)
        ok = bool(rec and rec.get("link_status") == "EXISTING_ID_IN_AMBIGUOUS_MATCH_SET" and norm_id(rec.get("existing_evidence_id")) == expected_eid and not norm_id(rec.get("linked_evidence_id")) and expected_eid in [norm_id(x) for x in (rec.get("matched_evidence_ids") or [])])
        corrected_conflicts.append({"candidate_id": cid, "expected_existing_evidence_id": expected_eid, "conservative_ambiguous_state_valid": ok})
    if not all(x["conservative_ambiguous_state_valid"] for x in corrected_conflicts):
        add("FORMER_CONFLICT_CASE_NOT_CONSERVATIVELY_PRESERVED", "FAIL", "One or both corrected conflict cases no longer satisfy the expected ambiguous, unlinked state.", "Stop and inspect Step16B output; never force-link these cases automatically.")

    # No hidden side effects claimed by source reports.
    safety_claims = {
        "step16b_database_writes": s16.get("database_writes"),
        "step16b_qdrant_writes": s16.get("qdrant_writes"),
        "step16b_ocr_executed": s16.get("ocr_executed"),
        "step17b_database_writes": (s17.get("safety") or {}).get("postgresql_writes"),
        "step17b_qdrant_writes": (s17.get("safety") or {}).get("qdrant_writes"),
        "step17b_ocr_executed": (s17.get("safety") or {}).get("ocr_executed"),
        "step18_database_writes": (s18.get("safety") or {}).get("postgresql_writes"),
        "step18_qdrant_writes": (s18.get("safety") or {}).get("qdrant_writes"),
        "step18_ocr_executed": (s18.get("safety") or {}).get("ocr_executed"),
    }
    unexpected_true = [k for k, v in safety_claims.items() if v is True]
    if unexpected_true:
        add("INPUT_REPORT_CLAIMS_SIDE_EFFECTS", "FAIL", f"Unexpected true safety flags: {unexpected_true}.", "Stop and independently investigate before proceeding.")

    fail_count = sum(1 for x in findings if x["severity"] == "FAIL")
    review_count = sum(1 for x in findings if x["severity"] == "REVIEW")
    status = "AUDIT_PASS_WITH_REVIEW_ITEMS" if fail_count == 0 and review_count else "AUDIT_PASS" if fail_count == 0 else "AUDIT_FAIL"
    return {
        "schema": "phase2e-step19b-fresh-linkage-human-adjudication-audit-v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "scope": "Read-only reconciliation of Step9 OCR evidence, corrected Step16B linkage, Step17B unresolved-candidate investigation, and Step18 human adjudication.",
        "inputs": {
            "step9_path": str(step9_path), "step9_sha256": actual_s9_hash,
            "step16b_path": str(step16_path), "step16b_sha256": actual_s16_hash,
            "step17b_path": str(step17_path), "step17b_sha256": actual_s17_hash,
            "step18_path": str(step18_path), "step18_sha256": actual_s18_hash,
            "step17b_linkage_hash_matches_step16b": step17_linkage_hash_ok,
            "step17b_ocr_hash_matches_step9": step17_ocr_hash_ok,
            "step18_embedded_step16_hash": step18_step16_hash,
            "step18_embedded_step17_hash": step18_step17_hash,
            "step18_lineage_matches_corrected_reports": step18_lineage_current,
            "source_pdf_sha256": source_sha,
        },
        "summary": {
            "step9_evidence_records": len(idx), "step16b_candidate_records": len(links),
            "step16b_status_counts": status_counts, "step17b_investigations": len(s17_by_id),
            "step16b_unresolved_candidates": len(unresolved_ids), "step18_evidence_dispositions": len(adjudication_checks),
            "step18_evidence_dispositions_reconciled": len(adjudication_checks) - len(bad_adjudications),
            "matched_ids_missing_from_step9": len(missing_evidence_ids), "cross_page_link_mismatches": len(page_mismatches),
            "step17b_raw_record_differences": len(raw_diffs), "fail_findings": fail_count, "review_findings": review_count,
        },
        "step18_adjudication_evidence_checks": adjudication_checks,
        "former_conflict_case_checks": corrected_conflicts,
        "step17b_raw_record_differences": raw_diffs,
        "missing_investigations": missing_investigation,
        "unexpected_investigations": unexpected_investigation,
        "matched_evidence_ids_missing_from_step9": missing_evidence_ids,
        "cross_page_link_mismatches": page_mismatches,
        "safety_claims_from_inputs": safety_claims,
        "findings": findings,
        "safety": {"postgresql_connected": False, "postgresql_writes": False, "qdrant_connected": False, "qdrant_writes": False, "ocr_executed": False, "source_pdf_modified": False, "input_reports_modified": False, "evidence_ids_modified": False, "candidate_links_modified": False, "metadata_accepted": False},
        "limitations": [
            "Step18 predates corrected Step16B/Step17B; its human observations and explicit evidence dispositions are checked independently, while embedded old linkage statuses are treated as historical.",
            "This audit validates report consistency and OCR-manifest references; it does not independently re-inspect PDF pixels or prove OCR correctness.",
            "No unresolved candidate is automatically linked or accepted.",
        ],
    }


def main() -> int:
    p = argparse.ArgumentParser(description="Read-only fresh Step19B linkage/adjudication audit")
    p.add_argument("--step9", required=True)
    p.add_argument("--step16b", required=True)
    p.add_argument("--step17b", required=True)
    p.add_argument("--step18", required=True)
    p.add_argument("--output", required=True)
    args = p.parse_args()
    paths = [Path(x).resolve() for x in (args.step9, args.step16b, args.step17b, args.step18)]
    out = Path(args.output).resolve()
    if any(not x.is_file() for x in paths):
        missing = [str(x) for x in paths if not x.is_file()]
        raise FileNotFoundError(f"Missing input report(s): {missing}")
    if out.exists():
        raise FileExistsError(f"Refusing to overwrite existing output: {out}")
    report = build_audit(*paths)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(out)
    print(json.dumps({"status": report["status"], **report["summary"], "output": str(out), "safety": report["safety"]}, ensure_ascii=False, indent=2))
    return 0 if report["status"] != "AUDIT_FAIL" else 2

if __name__ == "__main__":
    raise SystemExit(main())
