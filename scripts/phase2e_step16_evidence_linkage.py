#!/usr/bin/env python3
"""Step 16: conservatively link Step 15 candidates to Step 9 OCR evidence.

Read-only with respect to source reports, source PDF, PostgreSQL and Qdrant.
Only exact normalized text matches on the same page can be auto-linked.
Ambiguous matches remain REVIEW_REQUIRED. No metadata is accepted/promoted.
"""
from __future__ import annotations
import argparse, csv, hashlib, json, re
from collections import Counter, defaultdict
from pathlib import Path

DEFAULT_CANDIDATES = Path("data/processed/phase2e_step15_metadata_review.json")
DEFAULT_OCR = Path("data/processed/phase2e_step9_ocr_report.json")
DEFAULT_JSON = Path("data/processed/phase2e_step16_evidence_linkage.json")
DEFAULT_CSV = Path("data/processed/phase2e_step16_evidence_linkage.csv")

ID_KEYS = ("evidence_id", "evidence_unit_id", "unit_id", "id")
PAGE_KEYS = ("page_number", "page", "page_no", "source_page")
TEXT_KEYS = ("text", "ocr_text", "content", "text_content", "raw_text", "value", "transcription")
NESTED_EVIDENCE_KEYS = {"evidence", "evidence_units", "units", "blocks", "ocr_blocks", "records", "items"}

def norm(s):
    s = str(s or "").casefold()
    s = s.replace("\u200c", "").replace("\u200d", "")
    s = re.sub(r"[\s\u00a0]+", " ", s)
    s = re.sub(r"[“”‘’`]", "'", s)
    return s.strip()

def first_scalar(d, keys):
    for k in keys:
        v = d.get(k)
        if isinstance(v, (str, int)) and str(v).strip():
            return str(v).strip()
    return ""

def extract_evidence(root):
    """Find evidence-like records anywhere in OCR report without assuming one layout."""
    found = []
    seen = set()

    def walk(obj, path="$", inherited_page=""):
        if isinstance(obj, dict):
            page = first_scalar(obj, PAGE_KEYS) or inherited_page
            eid = first_scalar(obj, ID_KEYS)
            text_value = first_scalar(obj, TEXT_KEYS)
            # Require an explicit evidence-like ID and textual content.
            if eid and page and text_value and len(norm(text_value)) >= 3:
                key = (eid, page, norm(text_value))
                if key not in seen:
                    seen.add(key)
                    found.append({
                        "evidence_id": eid,
                        "page": page,
                        "text": text_value,
                        "normalized_text": norm(text_value),
                        "source_path": path,
                    })
            for k, v in obj.items():
                if isinstance(v, (dict, list)):
                    walk(v, f"{path}.{k}", page)
        elif isinstance(obj, list):
            for i, value in enumerate(obj):
                walk(value, f"{path}[{i}]", inherited_page)

    walk(root)
    return found

def link_candidates(candidate_report, ocr_report):
    candidates = candidate_report.get("candidates") if isinstance(candidate_report, dict) else None
    if not isinstance(candidates, list):
        raise ValueError("Step 15 review JSON has no candidates array")
    evidence = extract_evidence(ocr_report)
    by_page = defaultdict(list)
    for item in evidence:
        by_page[item["page"]].append(item)

    output = []
    for c in candidates:
        page = str(c.get("page") or "").strip()
        value = str(c.get("value") or "").strip()
        candidate_norm = norm(value)
        matches = []
        if page and candidate_norm and not candidate_norm.startswith("[NO DISPLAYABLE"):
            for ev in by_page.get(page, []):
                # Strict containment only; no fuzzy guesses or cross-page matching.
                if candidate_norm in ev["normalized_text"] or ev["normalized_text"] in candidate_norm:
                    matches.append(ev)

        unique_ids = sorted({m["evidence_id"] for m in matches})
        if len(unique_ids) == 1:
            status = "LINKED_EXACT_TEXT"
            linked_id = unique_ids[0]
            reason = "Exact normalized text match on the same page."
        elif len(unique_ids) > 1:
            status = "AMBIGUOUS_MULTIPLE_EVIDENCE"
            linked_id = ""
            reason = "Text matched multiple evidence IDs on the same page; human review required."
        else:
            status = "NO_MATCH_REVIEW_REQUIRED"
            linked_id = ""
            reason = "No exact normalized text match on the same page; no link was invented."

        existing = str(c.get("evidence_id") or "").strip()
        if existing:
            # Preserve existing reference; verify it agrees with any newly found match.
            if linked_id and existing != linked_id:
                status = "CONFLICT_EXISTING_EVIDENCE_ID"
                reason = "Existing candidate evidence ID differs from text-matched OCR evidence."
                linked_id = ""
            elif existing == linked_id and linked_id:
                status = "EXISTING_ID_CONFIRMED"
                reason = "Existing evidence ID agrees with exact same-page text match."
            elif not matches:
                status = "EXISTING_ID_UNVERIFIED"
                linked_id = existing
                reason = "Existing evidence ID preserved but not independently matched by text."
            elif existing in unique_ids:
                # The existing ID is supported by the same-page match set, but
                # multiple IDs remain plausible. Preserve the ID as a review
                # lead; do not call it a conflict or auto-confirm the link.
                status = "EXISTING_ID_IN_AMBIGUOUS_MATCH_SET"
                linked_id = ""
                reason = (
                    "Existing evidence ID is among multiple same-page text matches; "
                    "ambiguity remains and human review is required."
                )
            else:
                # Same-page text matches exist, but the existing ID is not among them.
                status = "CONFLICT_EXISTING_EVIDENCE_ID"
                linked_id = ""
                reason = "Existing candidate evidence ID is not among same-page text matches."

        output.append({
            "candidate_id": c.get("candidate_id", ""),
            "collection": c.get("collection", ""),
            "field": c.get("field", ""),
            "value": value,
            "page": page,
            "existing_evidence_id": existing,
            "linked_evidence_id": linked_id,
            "link_status": status,
            "matched_evidence_ids": unique_ids,
            "match_count": len(matches),
            "reason": reason,
            "review_status": "REVIEW_REQUIRED",
            "source_candidate_json": c.get("raw_candidate_json", ""),
        })

    counts = Counter(r["link_status"] for r in output)
    return {
        "status": "LINKAGE_ANALYSIS_COMPLETE",
        "candidate_count": len(output),
        "ocr_evidence_records_found": len(evidence),
        "link_counts": dict(sorted(counts.items())),
        "linked_count": sum(r["link_status"] in {"LINKED_EXACT_TEXT", "EXISTING_ID_CONFIRMED"} for r in output),
        "unresolved_count": sum(r["link_status"] not in {"LINKED_EXACT_TEXT", "EXISTING_ID_CONFIRMED"} for r in output),
        "automatic_metadata_acceptance": False,
        "human_review_required_for_all_candidates": True,
        "matching_policy": "Exact normalized text containment on same page only; no fuzzy or cross-page matching.",
        "database_writes": False,
        "qdrant_writes": False,
        "ocr_executed": False,
        "source_reports_modified": False,
        "evidence_links": output,
    }

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidates", default=str(DEFAULT_CANDIDATES))
    ap.add_argument("--ocr-report", default=str(DEFAULT_OCR))
    ap.add_argument("--output-json", default=str(DEFAULT_JSON))
    ap.add_argument("--output-csv", default=str(DEFAULT_CSV))
    args = ap.parse_args(argv)
    cp, op = Path(args.candidates), Path(args.ocr_report)
    if not cp.is_file() or not op.is_file():
        print(json.dumps({"status":"ERROR","error":"Input report missing","candidates_exists":cp.is_file(),"ocr_report_exists":op.is_file()}))
        return 2
    cb, ob = cp.read_bytes(), op.read_bytes()
    try:
        result = link_candidates(json.loads(cb.decode("utf-8-sig")), json.loads(ob.decode("utf-8-sig")))
    except Exception as exc:
        print(json.dumps({"status":"ERROR","error":str(exc)}))
        return 2
    result["candidate_report_sha256"] = hashlib.sha256(cb).hexdigest()
    result["ocr_report_sha256"] = hashlib.sha256(ob).hexdigest()
    outj, outc = Path(args.output_json), Path(args.output_csv)
    outj.parent.mkdir(parents=True, exist_ok=True)
    outc.parent.mkdir(parents=True, exist_ok=True)
    outj.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    cols = ["candidate_id","collection","field","value","page","existing_evidence_id","linked_evidence_id","link_status","matched_evidence_ids","match_count","reason","review_status"]
    with outc.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for row in result["evidence_links"]:
            r = dict(row)
            r["matched_evidence_ids"] = ";".join(r["matched_evidence_ids"])
            w.writerow(r)
    print(json.dumps({
        "status": result["status"],
        "candidate_count": result["candidate_count"],
        "ocr_evidence_records_found": result["ocr_evidence_records_found"],
        "link_counts": result["link_counts"],
        "linked_count": result["linked_count"],
        "unresolved_count": result["unresolved_count"],
        "json_output": str(outj.resolve()),
        "csv_output": str(outc.resolve()),
        "database_writes": False, "qdrant_writes": False, "ocr_executed": False,
        "source_reports_modified": False,
    }, ensure_ascii=False))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
