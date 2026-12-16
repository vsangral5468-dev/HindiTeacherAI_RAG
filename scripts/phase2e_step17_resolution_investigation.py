#!/usr/bin/env python
"""Phase 2E Step 17: read-only investigation of unresolved metadata evidence links.

This tool does not accept/reject metadata, change evidence IDs, or write to PostgreSQL/Qdrant.
It produces diagnostic hypotheses only. A human must decide any resolution.
"""
from __future__ import annotations

import argparse
import json
import re
import hashlib
from pathlib import Path
from collections import Counter
from datetime import datetime, timezone
from typing import Any

LINKED_STATUSES = {"EXISTING_ID_CONFIRMED", "LINKED_EXACT_TEXT"}
EXPECTED_CANDIDATES = 29
EXPECTED_EVIDENCE = 19
STOP = {
    "the","and","for","with","from","that","this","was","are","is","of","to","in","on",
    "by","as","at","or","an","a","be","it","not","no","order","government","office"
}

def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as f:
        return json.load(f)

def norm(value: Any) -> str:
    s = str(value or "").casefold()
    s = re.sub(r"[\u200b-\u200f\uFEFF]", "", s)
    s = re.sub(r"[^\w]+", " ", s, flags=re.UNICODE)
    return " ".join(s.split())

def tokens(value: Any) -> set[str]:
    return {t for t in norm(value).split() if len(t) > 1 and t not in STOP}

def recursive_dicts(obj: Any):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from recursive_dicts(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from recursive_dicts(v)

def first_value(d: dict, keys: tuple[str, ...]):
    for k in keys:
        if k in d and d[k] not in (None, ""):
            return d[k]
    return None

def extract_candidates(linkage: Any) -> list[dict]:
    # Step 16 review output is expected to retain candidate records. Discover them
    # structurally rather than assuming one particular wrapper key.
    found = []
    seen = set()
    for d in recursive_dicts(linkage):
        status = first_value(d, ("link_status", "linkage_status", "status", "resolution_status"))
        cid = first_value(d, ("candidate_id", "review_candidate_id", "candidate_key"))
        field = first_value(d, ("field", "candidate_type", "metadata_field", "collection"))
        value = first_value(d, ("candidate_value", "value", "normalized_value", "text"))
        # Avoid counting arbitrary nested evidence dictionaries as metadata candidates.
        if status and (cid is not None or (field is not None and value is not None)):
            marker = json.dumps(d, ensure_ascii=False, sort_keys=True, default=str)
            if marker not in seen:
                seen.add(marker)
                found.append(d)
    return found

def _page_value(d: dict):
    p = first_value(d, ("page_number", "page", "page_no"))
    if isinstance(p, dict):
        p = first_value(p, ("number", "page_number", "value"))
    if p is None:
        locator = d.get("locator")
        if isinstance(locator, dict):
            p = first_value(locator, ("page_number", "page", "page_no"))
    try:
        return int(p) if p is not None else None
    except (TypeError, ValueError):
        return None

def extract_evidence(ocr: Any) -> list[dict]:
    """Extract evidence while inheriting page numbers from enclosing page records.

    Step 9 stores evidence under manifest.pages[].evidence[] and also carries
    locator.page_number. Both are supported. The resolved page is attached to
    a shallow copy so the input report remains untouched.
    """
    found = []
    seen = set()

    def walk(obj: Any, inherited_page: int | None = None):
        if isinstance(obj, dict):
            current_page = _page_value(obj)
            if current_page is None:
                current_page = inherited_page

            eid = first_value(obj, ("evidence_id", "stable_evidence_id", "record_id"))
            txt = first_value(obj, ("text", "ocr_text", "content", "text_content", "value"))
            if eid and txt:
                marker = str(eid)
                if marker not in seen:
                    seen.add(marker)
                    item = dict(obj)
                    if current_page is not None:
                        item["_resolved_page_number"] = current_page
                    found.append(item)

            for value in obj.values():
                if isinstance(value, (dict, list)):
                    walk(value, current_page)
        elif isinstance(obj, list):
            for value in obj:
                walk(value, inherited_page)

    walk(ocr)
    return found

def page_of(d: dict):
    resolved = d.get("_resolved_page_number")
    if resolved is not None:
        try:
            return int(resolved)
        except (TypeError, ValueError):
            pass
    return _page_value(d)

def evidence_text(d: dict):
    return str(first_value(d, ("text", "ocr_text", "content", "text_content", "value")) or "")

def candidate_text(d: dict):
    # Prefer the literal candidate value; fall back to original/raw candidate text.
    v = first_value(d, ("candidate_value", "value", "normalized_value", "text", "raw_value"))
    return str(v or "")

def candidate_page(d: dict):
    return page_of(d)

def status_of(d: dict):
    return str(first_value(d, ("link_status", "linkage_status", "status", "resolution_status")) or "UNKNOWN").upper()

def evidence_ids(d: dict):
    vals = []
    for k in ("evidence_id", "existing_evidence_id", "matched_evidence_id", "matched_evidence_ids", "evidence_ids"):
        v = d.get(k)
        if isinstance(v, list):
            vals.extend(str(x) for x in v if x)
        elif v:
            vals.append(str(v))
    return sorted(set(vals))

def diagnostic(candidate: dict, evidence: list[dict]) -> dict:
    ctext = candidate_text(candidate)
    ctoks = tokens(ctext)
    cpage = candidate_page(candidate)
    same_page = [e for e in evidence if cpage is not None and page_of(e) == cpage]
    pool = same_page if same_page else evidence
    scored = []
    for e in pool:
        etext = evidence_text(e)
        etoks = tokens(etext)
        if not ctoks or not etoks:
            continue
        overlap = ctoks & etoks
        ratio = len(overlap) / max(1, len(ctoks))
        if overlap:
            scored.append((ratio, len(overlap), e, overlap))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    top = []
    for ratio, count, e, overlap in scored[:3]:
        top.append({
            "evidence_id": first_value(e, ("evidence_id", "stable_evidence_id", "record_id")),
            "page_number": page_of(e),
            "candidate_token_coverage": round(ratio, 3),
            "overlap_token_count": count,
            "overlap_tokens": sorted(overlap)[:20],
            "evidence_excerpt": evidence_text(e)[:500]
        })
    status = status_of(candidate)
    ids = evidence_ids(candidate)
    if status == "CONFLICT_EXISTING_EVIDENCE_ID":
        hypothesis = "EVIDENCE_ID_CONFLICT"
        reason = "The linkage report marks an existing evidence-ID conflict. Existing IDs are preserved; no replacement is proposed."
    elif status == "AMBIGUOUS_MULTIPLE_EVIDENCE":
        hypothesis = "AMBIGUOUS_MATCH"
        reason = "The linkage report found multiple plausible evidence records. No record is selected."
    elif not scored:
        hypothesis = "NO_SUPPORTING_TEXT_FOUND"
        reason = "No token overlap was found in the investigated OCR evidence pool; this does not prove the text is absent."
    elif scored[0][0] >= 0.8:
        hypothesis = "POSSIBLE_OCR_VARIANT_OR_FRAGMENT"
        reason = "Strong token overlap exists, but exact linkage was not established. This is a review lead only."
    elif scored[0][0] >= 0.35:
        hypothesis = "POSSIBLE_FRAGMENTED_TEXT"
        reason = "Partial token overlap exists; the phrase may be fragmented or OCR-altered. Human inspection is required."
    else:
        hypothesis = "INSUFFICIENT_PROVENANCE"
        reason = "Only weak lexical overlap exists; available evidence is insufficient for a reliable link."
    return {
        "candidate_id": first_value(candidate, ("candidate_id", "review_candidate_id", "candidate_key")),
        "field": first_value(candidate, ("field", "candidate_type", "metadata_field", "collection")),
        "candidate_value": ctext,
        "page_number": cpage,
        "link_status": status,
        "existing_or_matched_evidence_ids": ids,
        "diagnostic_hypothesis": hypothesis,
        "reason": reason,
        "top_evidence_leads": top,
        "decision": "HUMAN_REVIEW_REQUIRED",
        "metadata_accepted": False,
        "evidence_id_changed": False,
        "raw_candidate_record": candidate
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--linkage", default="data/processed/phase2e_step16_evidence_linkage.json")
    ap.add_argument("--ocr", default="data/processed/phase2e_step9_ocr_report.json")
    ap.add_argument("--output", default="data/processed/phase2e_step17_resolution_investigation.json")
    ap.add_argument("--expected-candidates", type=int, default=EXPECTED_CANDIDATES)
    ap.add_argument("--expected-evidence", type=int, default=EXPECTED_EVIDENCE)
    args = ap.parse_args()

    linkage_path, ocr_path, out_path = Path(args.linkage), Path(args.ocr), Path(args.output)
    for p in (linkage_path, ocr_path):
        if not p.is_file():
            raise SystemExit(f"INPUT_MISSING: {p}")

    linkage = load_json(linkage_path)
    ocr = load_json(ocr_path)
    candidates = extract_candidates(linkage)
    evidence = extract_evidence(ocr)

    if len(candidates) != args.expected_candidates:
        raise SystemExit(f"GUARD_FAILED: expected {args.expected_candidates} candidate records, found {len(candidates)}")
    if len(evidence) != args.expected_evidence:
        raise SystemExit(f"GUARD_FAILED: expected {args.expected_evidence} OCR evidence records, found {len(evidence)}")

    unresolved = [c for c in candidates if status_of(c) not in LINKED_STATUSES]
    rows = [diagnostic(c, evidence) for c in unresolved]
    counts = Counter(r["diagnostic_hypothesis"] for r in rows)
    out = {
        "schema": "phase2e-step17-resolution-investigation-v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "INVESTIGATION_COMPLETE" if len(rows) == 9 else "REVIEW_REQUIRED_COUNT_MISMATCH",
        "inputs": {
            "linkage_report": str(linkage_path),
            "linkage_sha256": hashlib.sha256(linkage_path.read_bytes()).hexdigest(),
            "ocr_report": str(ocr_path),
            "ocr_sha256": hashlib.sha256(ocr_path.read_bytes()).hexdigest()
        },
        "summary": {
            "candidate_count": len(candidates),
            "evidence_count": len(evidence),
            "linked_candidates_excluded": len(candidates) - len(unresolved),
            "unresolved_candidates_investigated": len(rows),
            "hypothesis_counts": dict(counts),
            "all_decisions_human_review": True
        },
        "investigations": rows,
        "safety": {
            "metadata_accepted": False,
            "evidence_ids_modified": False,
            "source_reports_modified": False,
            "source_documents_modified": False,
            "ocr_executed": False,
            "postgresql_writes": False,
            "qdrant_writes": False
        },
        "limitations": [
            "Diagnostic token overlap is a review aid, not proof of identity or correctness.",
            "A missing lexical match does not prove the candidate is absent from the source.",
            "Page association is used only when a page number is available; otherwise all OCR evidence may be considered.",
            "No fuzzy match is automatically accepted and no evidence ID is assigned or replaced."
        ]
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(out_path.suffix + ".tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(out_path)
    print(json.dumps({
        "status": out["status"],
        "candidates": len(candidates),
        "ocr_evidence": len(evidence),
        "unresolved_investigated": len(rows),
        "hypotheses": dict(counts),
        "output": str(out_path),
        "database_writes": False,
        "qdrant_writes": False
    }, ensure_ascii=False))

if __name__ == "__main__":
    main()
