#!/usr/bin/env python3
"""Offline citation provenance checks for HindiTeacherAI_RAG Text RAG V1.

This module deliberately separates deterministic provenance checks from semantic
entailment. It never declares a paraphrase semantically correct merely because
it shares words with a source passage.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

CITATION_RE = re.compile(r"\[(S\d+)\]", re.IGNORECASE)
# Double quotes only: avoids treating possessives/contractions as quotations.
QUOTE_RE = re.compile(r'“([^”]{3,})”|"([^"\n]{3,})"|‘([^’]{3,})’')
# Tokenise Unicode letters, combining marks and numbers, including Devanagari.
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "because", "been", "being",
    "by", "can", "do", "does", "during", "for", "from", "has", "have", "in",
    "into", "is", "it", "its", "of", "on", "or", "that", "the", "their",
    "them", "there", "these", "this", "those", "to", "was", "were", "which",
    "when", "where", "while", "will", "with", "would", "you", "your", "such",
    "passage", "states", "state", "according", "example", "shows", "shown",
    "explains", "explained", "provides", "provided", "says", "said", "textbook",
}


def normalize_text(value: str) -> str:
    """Normalize Unicode, dash variants, soft hyphens, and whitespace."""
    value = unicodedata.normalize("NFKC", value or "")
    value = value.replace("\u00ad", "")
    value = re.sub(r"[\u2010-\u2015\u2212]", "-", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip().casefold()


def tokenize_anchors(value: str) -> set[str]:
    """Extract simple content anchors. This is a warning signal, not entailment."""
    result: set[str] = set()
    words: list[str] = []
    current: list[str] = []
    for character in normalize_text(value):
        category = unicodedata.category(character)
        if category[0] in {"L", "M", "N"}:
            current.append(character)
        elif current:
            words.append("".join(current))
            current = []
    if current:
        words.append("".join(current))
    for match in words:
        token = match.casefold()
        if token in STOPWORDS or len(token) < 3:
            continue
        # Conservative suffix normalization for common inflections.
        if token.endswith("ies") and len(token) > 5:
            token = token[:-3] + "y"
        elif token.endswith("ing") and len(token) > 5:
            token = token[:-3]
        elif token.endswith("ed") and len(token) > 4:
            token = token[:-2]
        elif token.endswith("s") and not token.endswith("ss") and len(token) > 4:
            token = token[:-1]
        result.add(token)
    return result


def extract_quotes(text: str) -> list[str]:
    quotes: list[str] = []
    for match in QUOTE_RE.finditer(text or ""):
        quote = next((group for group in match.groups() if group is not None), "")
        if quote.strip():
            quotes.append(quote.strip())
    return quotes


def _load_report(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"Evidence report not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Evidence report is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("evidence"), list):
        raise ValueError("Evidence report must be an object containing an 'evidence' array.")
    return data


def _build_source_map(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    sources: dict[str, dict[str, Any]] = {}
    for item in report.get("evidence", []):
        if not isinstance(item, dict):
            continue
        source_id = str(item.get("source_id", "")).upper().strip()
        if not re.fullmatch(r"S\d+", source_id):
            continue
        if source_id in sources:
            raise ValueError(f"Duplicate source_id in evidence report: {source_id}")
        sources[source_id] = item
    return sources


def _claim_units(answer: str) -> list[str]:
    """Split answer into auditable prose units while retaining citation markers."""
    units: list[str] = []
    for raw_line in (answer or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        line = re.sub(r"^\s*(?:[-*•]+|\d+[.)])\s*", "", line)
        if not line or line.startswith("#") or line in {"---", "***"}:
            continue
        # Keep source markers attached to the sentence they cite. Include Hindi
        # danda/double-danda as sentence boundaries, not just Latin punctuation.
        start = 0
        for boundary in re.finditer(r"[.!?।॥](?:\s*\[S\d+\])*(?=\s|$)", line, re.I):
            part = line[start:boundary.end()].strip()
            if part:
                units.append(part)
            start = boundary.end()
        tail = line[start:].strip()
        if tail:
            units.append(tail)
    return units


def _source_description(item: dict[str, Any]) -> str:
    filename = item.get("document_filename") or "unknown document"
    page = item.get("pdf_page_number")
    return f"{filename} | PDF page {page}"


def validate_answer(report: dict[str, Any], answer: str) -> dict[str, Any]:
    """Validate source references and quotation provenance; flag paraphrases.

    Statuses are intentionally conservative:
      PASS_QUOTE_MATCH: the exact normalized quote occurs in this cited source.
      FAIL_QUOTE_NOT_FOUND: quoted wording is absent from that cited source.
      FAIL_UNKNOWN_SOURCE: citation ID does not exist in the evidence report.
      REVIEW_PARAPHRASE: citation exists but the sentence has no direct quote.
      REVIEW_LOW_TOPIC_OVERLAP: a cited source shares few content anchors with claim.
      REVIEW_MISSING_CITATION: a likely factual prose unit has no source ID.

    None of the PASS statuses certify semantic entailment.
    """
    sources = _build_source_map(report)
    units = _claim_units(answer)
    results: list[dict[str, Any]] = []
    all_cited: Counter[str] = Counter()

    for index, unit in enumerate(units, start=1):
        ids = [value.upper() for value in CITATION_RE.findall(unit)]
        # Remove duplicate IDs within a unit while preserving order.
        ids = list(dict.fromkeys(ids))
        quotes = extract_quotes(unit)
        claim_anchors = tokenize_anchors(CITATION_RE.sub("", unit))
        unit_result: dict[str, Any] = {
            "unit": index,
            "text": unit,
            "citation_ids": ids,
            "quotes": quotes,
            "checks": [],
        }

        if not ids:
            # Headings and conversational follow-up questions are not treated as claims.
            plain = re.sub(r"\[[^]]+\]", "", unit).strip(" *:—-\t")
            if len(tokenize_anchors(plain)) >= 3 and not re.match(
                r"^(do you want|would you like|let me know|here is|here's)\b", plain, re.I
            ):
                unit_result["checks"].append({
                    "status": "REVIEW_MISSING_CITATION",
                    "detail": "This prose unit appears factual but contains no [S#] citation.",
                })
            else:
                unit_result["checks"].append({
                    "status": "INFO_NO_CITATION",
                    "detail": "No citation found; this may be a heading or non-factual text.",
                })
            results.append(unit_result)
            continue

        all_cited.update(ids)
        for source_id in ids:
            item = sources.get(source_id)
            if item is None:
                unit_result["checks"].append({
                    "source_id": source_id,
                    "status": "FAIL_UNKNOWN_SOURCE",
                    "detail": f"{source_id} is not present in the supplied evidence report.",
                })
                continue

            content = str(item.get("content") or "")
            normalized_content = normalize_text(content)
            if quotes:
                unmatched = [q for q in quotes if normalize_text(q) not in normalized_content]
                if unmatched:
                    unit_result["checks"].append({
                        "source_id": source_id,
                        "source": _source_description(item),
                        "status": "FAIL_QUOTE_NOT_FOUND",
                        "detail": "At least one quoted span in this unit was not found in this cited source.",
                        "unmatched_quotes": unmatched,
                    })
                else:
                    unit_result["checks"].append({
                        "source_id": source_id,
                        "source": _source_description(item),
                        "status": "PASS_QUOTE_MATCH",
                        "detail": "All extracted quoted spans occur in this cited source after Unicode/whitespace normalization.",
                    })
            else:
                source_anchors = tokenize_anchors(content)
                overlap = claim_anchors & source_anchors
                ratio = round(len(overlap) / max(1, len(claim_anchors)), 3)
                status = "REVIEW_LOW_TOPIC_OVERLAP" if ratio < 0.25 and len(claim_anchors) >= 3 else "REVIEW_PARAPHRASE"
                detail = (
                    "Few content terms overlap. Inspect this citation; this is a warning, not a semantic verdict."
                    if status == "REVIEW_LOW_TOPIC_OVERLAP"
                    else "No direct quotation was supplied. Semantic claim-to-evidence support remains unverified."
                )
                unit_result["checks"].append({
                    "source_id": source_id,
                    "source": _source_description(item),
                    "status": status,
                    "detail": detail,
                    "anchor_overlap_ratio": ratio,
                    "matched_anchors": sorted(overlap),
                    "claim_anchors": sorted(claim_anchors),
                })
        results.append(unit_result)

    counts: Counter[str] = Counter()
    for unit in results:
        for check in unit["checks"]:
            counts[check["status"]] += 1

    fail_count = sum(value for key, value in counts.items() if key.startswith("FAIL_"))
    review_count = sum(value for key, value in counts.items() if key.startswith("REVIEW_"))
    return {
        "schema_version": "citation-evidence-validator-1.0",
        "validation_scope": [
            "citation source-ID existence",
            "exact quoted-text provenance",
            "heuristic topic-overlap warning",
        ],
        "semantic_entailment_verified": False,
        "overall_status": "FAIL" if fail_count else ("REVIEW_REQUIRED" if review_count else "PROVENANCE_CHECKS_PASSED"),
        "summary": {
            "evidence_sources": len(sources),
            "answer_units": len(results),
            "unique_cited_sources": len(all_cited),
            "citation_checks": dict(sorted(counts.items())),
            "failures": fail_count,
            "reviews_required": review_count,
        },
        "units": results,
        "important_limitation": (
            "A quotation match proves only that the words occur in the cited passage. "
            "It does not prove that the passage logically entails the claim. "
            "Paraphrases remain unverified until a separate semantic evidence check is run."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline citation provenance validator")
    parser.add_argument("--evidence", required=True, type=Path, help="latest_retrieval_report.json")
    parser.add_argument("--answer", required=True, type=Path, help="UTF-8 text file containing the generated answer")
    parser.add_argument("--output", required=True, type=Path, help="Path for the separate validation JSON report")
    args = parser.parse_args(argv)

    try:
        report = _load_report(args.evidence)
        answer = args.answer.read_text(encoding="utf-8-sig")
        result = validate_answer(report, answer)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print("========== CITATION VALIDATION ==========")
    print(f"Overall status: {result['overall_status']}")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))
    print(f"Validation report: {args.output}")
    print("Semantic entailment verified: NO (separate stage)")
    return 1 if result["overall_status"] == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
