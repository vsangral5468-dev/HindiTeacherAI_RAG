#!/usr/bin/env python3
"""Step 15 schema-aware review packager for the actual Step 14 report."""
from __future__ import annotations
import argparse, csv, hashlib, json, re
from collections import Counter, defaultdict
from pathlib import Path

COLLECTIONS = (
    "document_type_candidates",
    "jurisdiction_candidates",
    "issuing_authority_candidates",
    "identifier_candidates",
    "date_candidates",
    "subject_candidates",
)
VALUE_KEYS = (
    "value", "candidate", "text", "raw_text", "matched_text",
    "candidate_value", "identifier", "date", "subject", "name",
    "authority", "jurisdiction", "document_type", "label", "match"
)
PAGE_KEYS = ("page_number", "page", "page_no", "source_page")
EVIDENCE_KEYS = ("evidence_id", "source_evidence_id", "evidence_ids")
CONFIDENCE_KEYS = ("confidence", "score", "ocr_confidence")
PROVENANCE_KEYS = ("provenance", "locator", "source", "match_context", "context")

def scalar_text(value):
    if value is None or isinstance(value, (dict, list)):
        return ""
    return str(value).strip()

def flatten_scalars(obj, prefix=""):
    found = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (str, int, float, bool)) and v is not None:
                found.append((f"{prefix}{k}", str(v).strip()))
            elif isinstance(v, (dict, list)):
                found.extend(flatten_scalars(v, f"{prefix}{k}."))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            found.extend(flatten_scalars(v, f"{prefix}[{i}]."))
    return [(k, v) for k, v in found if v]

def first_value(item, keys):
    for key in keys:
        if key in item:
            v = item[key]
            if isinstance(v, (str, int, float)) and str(v).strip():
                return str(v).strip()
            if isinstance(v, list) and v:
                return json.dumps(v, ensure_ascii=False)
    return ""

def extract_display(item):
    direct = first_value(item, VALUE_KEYS)
    if direct:
        return direct
    # Preserve meaningful source fields instead of emitting an empty candidate.
    ignored = {
        "field", "page_number", "page", "evidence_id", "status",
        "review_status", "confidence", "score", "source_json_path"
    }
    pairs = [(k, v) for k, v in flatten_scalars(item) if k.split(".")[-1] not in ignored]
    if pairs:
        return " | ".join(f"{k}={v}" for k, v in pairs)
    # Empty candidate objects are retained transparently for schema debugging.
    return "[NO DISPLAYABLE SCALAR FIELDS]"

def normalize(value):
    return re.sub(r"\s+", " ", value.casefold()).strip()

def build_review(report):
    if not isinstance(report, dict):
        raise ValueError("Step 14 report root must be a JSON object")
    rows = []
    missing = []
    candidate_metadata = report.get("candidate_metadata")
    if not isinstance(candidate_metadata, dict):
        raise ValueError("Expected candidate_metadata object is missing from Step 14 report")
    for collection in COLLECTIONS:
        entries = candidate_metadata.get(collection)
        if not isinstance(entries, list):
            missing.append(collection)
            continue
        for index, item in enumerate(entries):
            if not isinstance(item, dict):
                item = {"raw_candidate": item}
            field = item.get("field") or item.get("candidate_type") or collection.removesuffix("_candidates")
            value = extract_display(item)
            page = first_value(item, PAGE_KEYS)
            evidence = first_value(item, EVIDENCE_KEYS)
            confidence = first_value(item, CONFIDENCE_KEYS)
            provenance = first_value(item, PROVENANCE_KEYS)
            raw = json.dumps(item, ensure_ascii=False, sort_keys=True)
            rows.append({
                "candidate_id": hashlib.sha256(
                    f"{collection}|{index}|{raw}".encode("utf-8")
                ).hexdigest()[:20],
                "collection": collection,
                "field": str(field),
                "value": value,
                "page": page,
                "evidence_id": evidence,
                "confidence": confidence,
                "provenance": provenance,
                "source_index": index,
                "raw_candidate_json": raw,
                "review_status": "REVIEW_REQUIRED",
                "review_note": (
                    "Evidence ID missing; verify against page evidence."
                    if not evidence else
                    "Human verification required; no automatic promotion."
                ),
            })

    duplicate_map = defaultdict(list)
    for row in rows:
        duplicate_map[(row["field"].casefold(), normalize(row["value"]))].append(row)
    duplicates = []
    for (field, value), members in duplicate_map.items():
        if len(members) > 1:
            duplicates.append({
                "field": field, "normalized_value": value,
                "occurrences": len(members),
                "candidate_ids": [m["candidate_id"] for m in members],
                "pages": sorted({m["page"] for m in members if m["page"]}),
            })

    counts = Counter(r["collection"] for r in rows)
    expected_count = sum(
        len(candidate_metadata.get(c, []))
        for c in COLLECTIONS
        if isinstance(candidate_metadata.get(c), list)
    )
    return {
        "status": "REVIEW_PACKAGE_CREATED" if not missing and len(rows) == expected_count else "REVIEW_PACKAGE_INCOMPLETE",
        "candidate_count": len(rows),
        "candidate_counts_by_collection": dict(counts),
        "duplicate_group_count": len(duplicates),
        "missing_collections": missing,
        "all_candidates_require_human_review": True,
        "automatic_acceptance": False,
        "database_writes": False, "qdrant_writes": False, "ocr_executed": False,
        "candidates": rows, "duplicate_groups": duplicates,
        "input_schema_collections": [c for c in COLLECTIONS if isinstance(candidate_metadata.get(c), list)],
    }

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="data/processed/phase2e_step14_metadata_candidates.json")
    ap.add_argument("--output-json", default="data/processed/phase2e_step15_metadata_review.json")
    ap.add_argument("--output-csv", default="data/processed/phase2e_step15_metadata_review.csv")
    args = ap.parse_args(argv)
    src = Path(args.input)
    if not src.is_file():
        print(json.dumps({"status":"ERROR","error":"Step 14 input not found","input":str(src)}))
        return 2
    raw = src.read_bytes()
    try:
        report = json.loads(raw.decode("utf-8-sig"))
        result = build_review(report)
    except Exception as exc:
        print(json.dumps({"status":"ERROR","error":str(exc)}))
        return 2
    result["input_sha256"] = hashlib.sha256(raw).hexdigest()
    outj, outc = Path(args.output_json), Path(args.output_csv)
    outj.parent.mkdir(parents=True, exist_ok=True)
    outc.parent.mkdir(parents=True, exist_ok=True)
    outj.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    fields = ["candidate_id","collection","field","value","page","evidence_id","confidence","provenance","review_status","review_note"]
    with outc.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(result["candidates"])
    print(json.dumps({
        "status":result["status"], "candidate_count":result["candidate_count"],
        "candidate_counts_by_collection":result["candidate_counts_by_collection"],
        "duplicate_group_count":result["duplicate_group_count"],
        "missing_collections":result["missing_collections"],
        "candidates_missing_evidence_id":sum(not r["evidence_id"] for r in result["candidates"]),
        "json_output":str(outj.resolve()), "csv_output":str(outc.resolve()),
        "database_writes":False,"qdrant_writes":False,"ocr_executed":False,
        "input_sha256":result["input_sha256"]
    }, ensure_ascii=False))
    return 0 if result["status"] == "REVIEW_PACKAGE_CREATED" else 3

if __name__ == "__main__":
    raise SystemExit(main())
