from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DEVANAGARI = re.compile(r"[\u0900-\u097F]")
LATIN = re.compile(r"[A-Za-z]")
DIGIT_TRANSLATION = str.maketrans("०१२३४५६७८९", "0123456789")

# Candidate patterns deliberately capture text around explicit labels. They do
# not assert that a detected string is authoritative or legally effective.
IDENTIFIER_PATTERNS = [
    ("government_order_number", re.compile(
        r"(?im)^\s*(?:government\s+)?order\s*(?:no\.?|number|#)\s*[:\-]?\s*([^\n\r]{2,100})"
    )),
    ("notification_number", re.compile(
        r"(?im)^\s*notification\s*(?:no\.?|number|#)\s*[:\-]?\s*([^\n\r]{2,100})"
    )),
    ("circular_number", re.compile(
        r"(?im)^\s*circular\s*(?:no\.?|number|#)\s*[:\-]?\s*([^\n\r]{2,100})"
    )),
    ("sro_number", re.compile(
        r"(?im)^\s*(S\.?\s*R\.?\s*O\.?)\s*(?:no\.?|number)?\s*[:\-]?\s*([^\n\r]{1,100})"
    )),
    ("government_order_hindi", re.compile(
        r"(?im)^\s*(?:शासनादेश|सरकारी\s+आदेश|आदेश)\s*(?:संख्या|सं\.?|क्रमांक|नं\.?)\s*[:\-]?\s*([^\n\r]{2,100})"
    )),
    ("notification_hindi", re.compile(
        r"(?im)^\s*अधिसूचना\s*(?:संख्या|सं\.?|क्रमांक|नं\.?)\s*[:\-]?\s*([^\n\r]{2,100})"
    )),
    ("circular_hindi", re.compile(
        r"(?im)^\s*परिपत्र\s*(?:संख्या|सं\.?|क्रमांक|नं\.?)\s*[:\-]?\s*([^\n\r]{2,100})"
    )),
]

DATE_PATTERNS = [
    re.compile(r"\b(?:[0-3]?\d)[./\-](?:[01]?\d)[./\-](?:19|20)?\d{2}\b"),
    re.compile(r"\b(?:19|20)\d{2}[./\-](?:0?[1-9]|1[0-2])[./\-](?:0?[1-9]|[12]\d|3[01])\b"),
    re.compile(r"\b(?:0?[1-9]|[12]\d|3[01])\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+(?:19|20)\d{2}\b", re.I),
    re.compile(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+(?:0?[1-9]|[12]\d|3[01]),?\s+(?:19|20)\d{2}\b", re.I),
    re.compile(r"\b(?:[०-९]{1,2})[./\-](?:[०-९]{1,2})[./\-](?:[०-९]{2,4})\b"),
    re.compile(r"\b(?:[०-९]{1,2})\s+(?:जनवरी|फ़रवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|सितंबर|अक्टूबर|नवंबर|दिसंबर)\s+(?:[०-९]{4})\b"),
]

SUBJECT_PATTERNS = [
    re.compile(r"(?im)^\s*(?:subject|sub\.?|विषय|प्रकरण)\s*[:\-]\s*(.{3,240})$"),
]
ISSUER_PATTERNS = [
    re.compile(r"(?im)^\s*((?:government|govt\.?)\s+of\s+(?:india| जम्मू\s*(?:and|एवं)?\s*कश्मीर|jammu\s*(?:and|&)\s*kashmir)[^\n]{0,120})$"),
    re.compile(r"(?im)^\s*((?:भारत\s+सरकार|जम्मू\s*(?:एवं|और)\s*कश्मीर\s+सरकार)[^\n]{0,120})$"),
    re.compile(r"(?im)^\s*((?:office|department|directorate|secretariat)\s+of\s+[^\n]{3,140})$"),
    re.compile(r"(?im)^\s*((?:कार्यालय|विभाग|निदेशालय|सचिवालय)\s*[^\n]{3,140})$"),
]

DOC_TYPES = [
    ("government_order", re.compile(r"\bgovernment\s+order\b|शासनादेश|सरकारी\s+आदेश", re.I)),
    ("notification", re.compile(r"\bnotification\b|अधिसूचना", re.I)),
    ("circular", re.compile(r"\bcircular\b|परिपत्र", re.I)),
    ("gazette", re.compile(r"\bgazette\b|राजपत्र", re.I)),
    ("office_memorandum", re.compile(r"\boffice\s+memorandum\b|\bO\.?\s*M\.?\b|कार्यालय\s+ज्ञापन", re.I)),
    ("letter", re.compile(r"\bletter\b|\bD\.?\s*O\.?\s*letter\b|पत्र", re.I)),
    ("order", re.compile(r"\border\b|आदेश", re.I)),
]

JURISDICTIONS = [
    ("central_government_india", re.compile(r"\bgovernment\s+of\s+india\b|\bभारत\s+सरकार\b", re.I)),
    ("jammu_and_kashmir", re.compile(r"\bgovernment\s+of\s+jammu\s*(?:and|&)\s*kashmir\b|जम्मू\s*(?:एवं|और)\s*कश्मीर\s+सरकार", re.I)),
]


def _clean(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).translate(DIGIT_TRANSLATION)
    value = re.sub(r"\s+", " ", value).strip(" \t:;,-|")
    return value[:240]


def _snippet(text: str, start: int, end: int, radius: int = 90) -> str:
    left = max(0, start - radius)
    right = min(len(text), end + radius)
    return re.sub(r"\s+", " ", text[left:right]).strip()


def _add_candidate(target: list[dict[str, Any]], *, field: str, value: str,
                   page_number: int, evidence_id: str | None, method: str,
                   snippet: str, confidence: str = "candidate") -> None:
    cleaned = _clean(value)
    if not cleaned:
        return
    item = {
        "field": field,
        "candidate_value": cleaned,
        "page_number": page_number,
        "evidence_id": evidence_id,
        "detection_method": method,
        "review_status": "unconfirmed",
        "confidence_band": confidence,
        "source_snippet": snippet[:360],
    }
    key = (field, cleaned.casefold(), page_number, evidence_id)
    if key not in {(x["field"], x["candidate_value"].casefold(), x["page_number"], x["evidence_id"]) for x in target}:
        target.append(item)


def _extract_from_text(text: str, page_number: int, evidence_id: str | None,
                       candidates: list[dict[str, Any]]) -> None:
    for field, pattern in IDENTIFIER_PATTERNS:
        for match in pattern.finditer(text):
            value = match.group(2) if field == "sro_number" else match.group(1)
            _add_candidate(candidates, field="identifier:" + field, value=value,
                           page_number=page_number, evidence_id=evidence_id,
                           method="explicit_label_regex", snippet=_snippet(text, *match.span()))

    for pattern in DATE_PATTERNS:
        for match in pattern.finditer(text):
            _add_candidate(candidates, field="date_candidate", value=match.group(0),
                           page_number=page_number, evidence_id=evidence_id,
                           method="date_pattern", snippet=_snippet(text, *match.span()),
                           confidence="low_candidate")

    for pattern in SUBJECT_PATTERNS:
        for match in pattern.finditer(text):
            _add_candidate(candidates, field="subject_candidate", value=match.group(1),
                           page_number=page_number, evidence_id=evidence_id,
                           method="explicit_subject_label", snippet=_snippet(text, *match.span()))

    for pattern in ISSUER_PATTERNS:
        for match in pattern.finditer(text):
            _add_candidate(candidates, field="issuing_authority_candidate", value=match.group(1),
                           page_number=page_number, evidence_id=evidence_id,
                           method="explicit_issuer_line", snippet=_snippet(text, *match.span()))


def _language_profile(text: str) -> dict[str, Any]:
    dev = len(DEVANAGARI.findall(text))
    latin = len(LATIN.findall(text))
    total = dev + latin
    if total == 0:
        detected = "und"
    elif dev / total >= 0.65:
        detected = "hi"
    elif latin / total >= 0.75:
        detected = "en"
    else:
        detected = "mixed_or_uncertain"
    return {
        "candidate_language": detected,
        "script_counts": {"devanagari_letters": dev, "latin_letters": latin},
        "review_status": "unconfirmed",
        "note": "Heuristic script profile only; not a certified language identification.",
    }


def extract_candidates(report: dict[str, Any]) -> dict[str, Any]:
    manifest = report.get("manifest") or {}
    pages = manifest.get("pages") or []
    candidates: list[dict[str, Any]] = []
    page_texts: list[str] = []
    page_profiles = []

    for page in pages:
        page_number = int(page.get("page_number") or 0)
        page_text = page.get("page_text") or ""
        page_texts.append(page_text)
        page_candidates_before = len(candidates)
        _extract_from_text(page_text, page_number, None, candidates)

        evidence_items = page.get("evidence") or []
        for evidence in evidence_items:
            text = evidence.get("text") or ""
            if text and text != page_text:
                _extract_from_text(text, page_number, evidence.get("evidence_id"), candidates)

        profile = _language_profile(page_text)
        profile["page_number"] = page_number
        page_profiles.append(profile)

    full_text = "\n".join(page_texts)
    doc_type_hits = [
        {"candidate_value": label, "review_status": "unconfirmed",
         "evidence": _snippet(full_text, match.start(), match.end())}
        for label, pattern in DOC_TYPES
        for match in list(pattern.finditer(full_text))[:3]
    ]
    jurisdiction_hits = [
        {"candidate_value": label, "review_status": "unconfirmed",
         "evidence": _snippet(full_text, match.start(), match.end())}
        for label, pattern in JURISDICTIONS
        for match in list(pattern.finditer(full_text))[:3]
    ]

    # Global language profile is a candidate only. Do not overwrite document.language_code.
    global_language = _language_profile(full_text)
    counter = Counter(x["field"] for x in candidates)

    source = report.get("source") or {}
    return {
        "schema": "phase2e-step14-metadata-candidates-v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "CANDIDATES_EXTRACTED",
        "source": {
            "path": source.get("path"),
            "sha256": source.get("sha256"),
            "unchanged_claim_from_step9": source.get("unchanged"),
        },
        "document_identity": {
            "stable_key": (manifest.get("document") or {}).get("stable_key"),
            "title": (manifest.get("document") or {}).get("title"),
            "existing_document_type": (manifest.get("document") or {}).get("document_type"),
            "existing_language_code": (manifest.get("document") or {}).get("language_code"),
        },
        "candidate_metadata": {
            "document_type_candidates": doc_type_hits,
            "jurisdiction_candidates": jurisdiction_hits,
            "issuing_authority_candidates": [x for x in candidates if x["field"] == "issuing_authority_candidate"],
            "identifier_candidates": [x for x in candidates if x["field"].startswith("identifier:")],
            "date_candidates": [x for x in candidates if x["field"] == "date_candidate"],
            "subject_candidates": [x for x in candidates if x["field"] == "subject_candidate"],
            "language_profile": global_language,
            "per_page_language_profiles": page_profiles,
        },
        "summary": {
            "pages_scanned": len(pages),
            "candidate_count": len(candidates) + len(doc_type_hits) + len(jurisdiction_hits),
            "candidate_counts_by_field": dict(counter),
            "all_candidates_unconfirmed": True,
        },
        "review_rules": [
            "Candidates are extracted from OCR/native text and are not authoritative metadata.",
            "Do not infer an issuing department from a logo, seal, or generic heading alone.",
            "Do not treat every date as publication or effective date; human review must assign date role.",
            "Do not promote language heuristics to document.language_code without review.",
            "Preserve the original evidence text, page number, evidence ID, and source snippet.",
            "No candidate is written to PostgreSQL or Qdrant by this script.",
        ],
        "execution": {
            "ocr_executed": False,
            "postgresql_written": False,
            "qdrant_written": False,
            "source_modified": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract unconfirmed government-document metadata candidates.")
    parser.add_argument("--input", default="data/processed/phase2e_step9_ocr_report.json")
    parser.add_argument("--output", default="data/processed/phase2e_step14_metadata_candidates.json")
    args = parser.parse_args()

    input_path = Path(args.input).resolve()
    output_path = Path(args.output).resolve()
    if not input_path.is_file():
        print(json.dumps({"status": "FAIL", "error": "Input report not found", "input": str(input_path)}))
        return 2

    try:
        report = json.loads(input_path.read_text(encoding="utf-8"))
        result = extract_candidates(report)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = output_path.with_suffix(output_path.suffix + ".tmp")
        tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(output_path)
        summary = result["summary"]
        print(json.dumps({
            "status": result["status"],
            "output": str(output_path),
            "pages_scanned": summary["pages_scanned"],
            "candidate_count": summary["candidate_count"],
            "candidate_counts_by_field": summary["candidate_counts_by_field"],
            "document_type_candidates": len(result["candidate_metadata"]["document_type_candidates"]),
            "jurisdiction_candidates": len(result["candidate_metadata"]["jurisdiction_candidates"]),
            "language_candidate": result["candidate_metadata"]["language_profile"]["candidate_language"],
            "database_writes": False,
            "qdrant_writes": False,
            "ocr_executed": False,
        }, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error": f"{type(exc).__name__}: {exc}"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
