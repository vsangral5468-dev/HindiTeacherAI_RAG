#!/usr/bin/env python3
"""Standalone claim-to-evidence citation quality validator for HindiTeacherAI_RAG.

Reads a retrieval report with an `evidence` list and a saved answer. It does not
modify the RAG pipeline, retrieval report, or answer. Uses local mDeBERTa NLI
weights and CPU inference only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any


MODEL_DEFAULT = r"E:\AI_Workspace\Models\mdeberta-v3-base-mnli-xnli"
CITATION_RE = re.compile(r"[\[(]\s*((?:S\d+\s*(?:[,;]\s*)?)+)\s*[\])]", re.I)
SOURCE_TOKEN_RE = re.compile(r"\bS\d+\b", re.I)

# Conservative starter thresholds. They are documented in the output and should
# be calibrated against project-specific positive/negative examples before any
# production gate is enabled.
THRESHOLDS = {
    "cited_entailment_support": 0.62,
    "cited_contradiction": 0.62,
    "alternative_source_entailment": 0.70,
    "cited_source_weak_entailment": 0.45,
}


def read_text_auto(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def normalize_source_id(value: str) -> str:
    return value.upper()


def split_sentences(paragraph: str) -> list[str]:
    # Split at sentence punctuation followed by whitespace; avoid decimals.
    pieces = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9“\"*])", paragraph.strip())
    return [p.strip() for p in pieces if p.strip()]


def extract_answer_claims(answer: str) -> tuple[list[dict[str, Any]], list[str]]:
    claims: list[dict[str, Any]] = []
    warnings: list[str] = []
    lines = answer.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    paragraphs: list[str] = []
    current: list[str] = []
    in_citation_key = False

    for line in lines:
        stripped = line.strip()
        if re.search(r"CITATION\s+KEY|SOURCE\s+KEY", stripped, re.I):
            if current:
                paragraphs.append(" ".join(current))
                current = []
            in_citation_key = True
            continue
        if in_citation_key:
            # The citation key is metadata, not answer claims.
            continue
        if not stripped:
            if current:
                paragraphs.append(" ".join(current))
                current = []
            continue
        if re.match(r"^\s*[-=]{4,}.*(?:ANSWER|EVIDENCE|CITATION).*[-=]{2,}\s*$", stripped, re.I):
            continue
        current.append(stripped)
    if current:
        paragraphs.append(" ".join(current))

    for paragraph in paragraphs:
        # Skip obvious section headings, source dumps, and empty formatting.
        clean_para = re.sub(r"\*{1,3}|_{1,3}|`", "", paragraph).strip()
        if not clean_para or re.fullmatch(r"[\W_]+", clean_para):
            continue
        if re.match(r"^(?:Evidence|Citation Key|Sources?|References?)\s*:?\s*$", clean_para, re.I):
            continue

        for sentence in split_sentences(clean_para):
            citation_matches = list(CITATION_RE.finditer(sentence))
            ids = sorted({normalize_source_id(x) for m in citation_matches for x in SOURCE_TOKEN_RE.findall(m.group(1))})
            text = CITATION_RE.sub("", sentence)
            text = re.sub(r"\*{1,3}|_{1,3}|`", "", text)
            text = re.sub(r"\s+", " ", text).strip(" \t:;—–-*")
            if not text:
                continue
            if re.match(r"^(?:heading|definition|evidence|example|conclusion)\s*:?\s*$", text, re.I):
                continue
            # Do not classify conversational lead-ins or obvious headings as factual claims.
            is_factual = bool(re.search(
                r"\b(is|are|was|were|states?|shows?|demonstrates?|means?|contains?|forms?|equals?|equal|mass|reaction|law|because|therefore|result|produced|measured|proposed|defined|consists|causes?|increases?|decreases?)\b|\d+(?:\.\d+)?\s*(?:g|kg|u|cm|m|%|°c)",
                text, re.I
            ))
            claims.append({
                "claim_id": f"C{len(claims)+1}",
                "claim_text": text,
                "citation_ids": ids,
                "factual_candidate": is_factual,
            })
    if not claims:
        warnings.append("No answer claims were extracted. Check the answer file and citation format.")
    return claims, warnings


def load_evidence(report_path: Path) -> list[dict[str, Any]]:
    report = json.loads(read_text_auto(report_path))
    evidence = report.get("evidence")
    if not isinstance(evidence, list):
        raise ValueError("Retrieval report must contain a top-level 'evidence' list.")
    normalized = []
    for item in evidence:
        sid = item.get("source_id")
        content = item.get("content")
        if not sid or not isinstance(content, str) or not content.strip():
            continue
        normalized.append({
            "source_id": normalize_source_id(str(sid)),
            "content": content.strip(),
            "document_filename": item.get("document_filename", ""),
            "pdf_page_number": item.get("pdf_page_number", item.get("page", "")),
            "record_id": item.get("record_id", ""),
            "retrieval_score": item.get("rrf_score"),
        })
    if not normalized:
        raise ValueError("No usable evidence entries with source_id and content found.")
    return normalized



def extract_answer_source_key(answer: str) -> list[dict[str, Any]]:
    """Extract source-id/page/file entries from an answer's citation-key block."""
    heading = re.search(r"CITATION\s+KEY|SOURCE\s+KEY", answer, re.I)
    if not heading:
        return []
    key_text = answer[heading.end():]
    blocks = re.split(r"(?=SourceID\s*:)", key_text, flags=re.I)
    entries: list[dict[str, Any]] = []
    for block in blocks:
        sid_match = re.search(r"SourceID\s*:\s*(S\d+)", block, re.I)
        if not sid_match:
            continue
        page_match = re.search(r"Page\s*:\s*(\d+)", block, re.I)
        file_match = re.search(r"Filename\s*:\s*([^\r\n]+)", block, re.I)
        entries.append({
            "source_id": sid_match.group(1).upper(),
            "page": int(page_match.group(1)) if page_match else None,
            "filename": file_match.group(1).strip() if file_match else None,
        })
    return entries


def check_answer_report_pair(answer: str, evidence: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare embedded answer source-key metadata with the matching report."""
    answer_key = extract_answer_source_key(answer)
    if not answer_key:
        return {
            "status": "PAIR_CHECK_INCONCLUSIVE_NO_SOURCE_KEY",
            "answer_source_key_entries": 0,
            "mismatches": [],
            "detail": "No SourceID/Page/Filename citation-key block was found in the answer; source mapping cannot be preflighted.",
        }
    report_map = {item["source_id"]: item for item in evidence}
    mismatches = []
    for entry in answer_key:
        source = report_map.get(entry["source_id"])
        if source is None:
            mismatches.append({"source_id": entry["source_id"], "reason": "SOURCE_ID_NOT_IN_RETRIEVAL_REPORT", "answer_key": entry})
            continue
        report_page = source.get("pdf_page_number")
        report_file = source.get("document_filename")
        if entry.get("page") is not None and report_page is not None and int(entry["page"]) != int(report_page):
            mismatches.append({
                "source_id": entry["source_id"],
                "reason": "PAGE_MAPPING_MISMATCH",
                "answer_key_page": entry["page"],
                "report_page": report_page,
                "filename": entry.get("filename"),
            })
        if entry.get("filename") and report_file:
            if Path(entry["filename"]).name.casefold() != Path(str(report_file)).name.casefold():
                mismatches.append({
                    "source_id": entry["source_id"],
                    "reason": "FILENAME_MAPPING_MISMATCH",
                    "answer_key_filename": entry["filename"],
                    "report_filename": report_file,
                })
    return {
        "status": "INPUT_PAIR_MISMATCH" if mismatches else "SOURCE_KEY_MATCHED_REPORT",
        "answer_source_key_entries": len(answer_key),
        "mismatches": mismatches,
        "detail": "Answer citation-key source IDs/pages were compared with the retrieval report.",
    }

def get_label_indices(model) -> dict[str, int]:
    result: dict[str, int] = {}
    for key, value in model.config.id2label.items():
        label = str(value).lower()
        if "entail" in label:
            result["entailment"] = int(key)
        elif "contrad" in label:
            result["contradiction"] = int(key)
        elif "neutral" in label:
            result["neutral"] = int(key)
    missing = {"entailment", "neutral", "contradiction"} - result.keys()
    if missing:
        raise ValueError(f"Model label mapping missing: {sorted(missing)}; id2label={model.config.id2label}")
    return result


def nli_scores_for_claim(
    claim_text: str,
    evidence: list[dict[str, Any]],
    tokenizer,
    model,
    label_indices: dict[str, int],
    batch_size: int = 6,
) -> list[dict[str, Any]]:
    import torch

    pairs = [(item, item["content"], claim_text) for item in evidence]
    scored: list[dict[str, Any]] = []
    model.eval()
    with torch.inference_mode():
        for start in range(0, len(pairs), batch_size):
            batch = pairs[start:start + batch_size]
            premises = [p[1] for p in batch]
            hypotheses = [p[2] for p in batch]
            encoded = tokenizer(
                premises,
                hypotheses,
                padding=True,
                truncation="only_first",
                max_length=512,
                return_tensors="pt",
            )
            # Explicit CPU tensors: do not use or initialize Intel XPU for NLI.
            encoded = {k: v.to("cpu") for k, v in encoded.items()}
            logits = model(**encoded).logits
            probs = torch.softmax(logits.float(), dim=-1).cpu().tolist()
            for (item, _, _), row in zip(batch, probs):
                scored.append({
                    "source_id": item["source_id"],
                    "document_filename": item["document_filename"],
                    "pdf_page_number": item["pdf_page_number"],
                    "entailment": round(float(row[label_indices["entailment"]]), 4),
                    "neutral": round(float(row[label_indices["neutral"]]), 4),
                    "contradiction": round(float(row[label_indices["contradiction"]]), 4),
                    "evidence_excerpt": item["content"][:420],
                    "retrieval_score": item["retrieval_score"],
                })
    return sorted(scored, key=lambda x: x["entailment"], reverse=True)


def evaluate_claim(claim: dict[str, Any], all_scores: list[dict[str, Any]], known_ids: set[str]) -> dict[str, Any]:
    cited_ids = claim["citation_ids"]
    invalid = [sid for sid in cited_ids if sid not in known_ids]
    cited_scores = [s for s in all_scores if s["source_id"] in cited_ids]
    uncited_scores = [s for s in all_scores if s["source_id"] not in cited_ids]
    best_cited = max(cited_scores, key=lambda x: x["entailment"], default=None)
    best_alternative = max(uncited_scores, key=lambda x: x["entailment"], default=None)

    if invalid:
        verdict = "INVALID_SOURCE_ID"
        reason = "Citation ID does not exist in the matching retrieval report."
    elif not cited_ids:
        verdict = "MISSING_CITATION" if claim["factual_candidate"] else "NO_CITATION_NONFACTUAL_OR_UNCERTAIN"
        reason = "No citation marker attached to this claim."
    elif best_cited and best_cited["contradiction"] >= THRESHOLDS["cited_contradiction"]:
        verdict = "CONTRADICTED"
        reason = "The cited source has a strong contradiction score for this claim."
    elif best_cited and best_cited["entailment"] >= THRESHOLDS["cited_entailment_support"]:
        verdict = "SUPPORTED"
        reason = "At least one cited source has a strong entailment score."
    elif (
        best_alternative
        and best_alternative["entailment"] >= THRESHOLDS["alternative_source_entailment"]
        and (best_cited is None or best_cited["entailment"] < THRESHOLDS["cited_source_weak_entailment"])
    ):
        verdict = "WRONG_SOURCE_CANDIDATE"
        reason = "A retrieved source not cited by the answer scores as supporting the claim more strongly than the cited source. Manual confirmation required."
    else:
        verdict = "NEEDS_REVIEW"
        reason = "NLI did not produce a sufficiently strong support or contradiction signal."

    return {
        **claim,
        "verdict": verdict,
        "reason": reason,
        "cited_source_scores": cited_scores,
        "best_cited_source": best_cited,
        "best_uncited_alternative": best_alternative,
        "top_evidence_candidates": all_scores[:3],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Standalone NLI-based citation quality validator V2")
    parser.add_argument("--evidence", required=True, help="Matching retrieval report JSON")
    parser.add_argument("--answer", required=True, help="Saved answer text file")
    parser.add_argument("--output", required=True, help="Output validation JSON")
    parser.add_argument("--model", default=MODEL_DEFAULT, help="Local NLI model directory")
    parser.add_argument("--batch-size", type=int, default=6)
    parser.add_argument("--focus", default="", help="Optional substring filter to validate only matching claims")
    args = parser.parse_args()

    evidence_path = Path(args.evidence)
    answer_path = Path(args.answer)
    output_path = Path(args.output)
    model_path = Path(args.model)
    for path in (evidence_path, answer_path, model_path):
        if not path.exists():
            raise FileNotFoundError(path)

    answer = read_text_auto(answer_path)
    claims, extraction_warnings = extract_answer_claims(answer)
    if args.focus:
        focus = args.focus.casefold()
        claims = [c for c in claims if focus in c["claim_text"].casefold()]
        if not claims:
            raise ValueError(f"--focus matched no extracted claims: {args.focus!r}")

    evidence = load_evidence(evidence_path)
    known_ids = {e["source_id"] for e in evidence}
    pair_check = check_answer_report_pair(answer, evidence)
    print("Answer/report source-map preflight:", pair_check["status"])
    if pair_check["status"] == "INPUT_PAIR_MISMATCH":
        output = {
            "schema_version": "citation-quality-validator-v2.0",
            "validator": "claim-level local NLI evidence comparison",
            "input_files": {"answer": str(answer_path), "retrieval_report": str(evidence_path)},
            "overall_status": "INPUT_PAIR_MISMATCH",
            "source_map_preflight": pair_check,
            "claims_not_scored": len(claims),
            "message": "NLI scoring was intentionally skipped because the answer citation key and retrieval report map source IDs to different pages/files. Use the report generated by the same RAG run as this answer.",
        }
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
        print("NLI SKIPPED: answer/report source mapping mismatch.")
        print("Output:", output_path)
        return 2

    print("Loading local NLI model on CPU...")
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(str(model_path), local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(str(model_path), local_files_only=True)
    model.to("cpu")
    label_indices = get_label_indices(model)
    print(f"Loaded NLI model. Claims: {len(claims)} | evidence sources: {len(evidence)}")

    results = []
    for index, claim in enumerate(claims, start=1):
        scores = nli_scores_for_claim(claim["claim_text"], evidence, tokenizer, model, label_indices, args.batch_size)
        result = evaluate_claim(claim, scores, known_ids)
        results.append(result)
        print(f"[{index}/{len(claims)}] {claim['claim_id']} -> {result['verdict']} | citations={claim['citation_ids']}")

    counts: dict[str, int] = {}
    for item in results:
        counts[item["verdict"]] = counts.get(item["verdict"], 0) + 1
    critical = sum(counts.get(k, 0) for k in ("INVALID_SOURCE_ID", "CONTRADICTED", "WRONG_SOURCE_CANDIDATE"))
    if critical:
        overall = "DEMO_REVIEW_REQUIRED"
    elif counts.get("NEEDS_REVIEW", 0) or counts.get("MISSING_CITATION", 0):
        overall = "REVIEW_REQUIRED"
    else:
        overall = "NLI_SCREENING_PASSED_MANUAL_REVIEW_STILL_REQUIRED"

    output = {
        "schema_version": "citation-quality-validator-v2.0",
        "validator": "claim-level local NLI evidence comparison",
        "input_files": {"answer": str(answer_path), "retrieval_report": str(evidence_path)},
        "model": str(model_path),
        "device": "cpu",
        "offline_loading": True,
        "label_mapping": model.config.id2label,
        "thresholds": THRESHOLDS,
        "source_map_preflight": pair_check,
        "overall_status": overall,
        "summary": {
            "claims_checked": len(results),
            "evidence_sources": len(evidence),
            "verdict_counts": counts,
            "critical_citation_risks": critical,
        },
        "extraction_warnings": extraction_warnings,
        "claims": results,
        "limitations": [
            "NLI scores are probabilistic screening signals, not proof of truth.",
            "WRONG_SOURCE_CANDIDATE requires human confirmation before being reported as a confirmed wrong citation.",
            "Claim extraction is heuristic; review extracted claims and citation attachment for the demo.",
            "Thresholds are initial conservative values and have not yet been calibrated on a held-out HindiTeacherAI_RAG dataset.",
            "Use only the answer and retrieval report produced by the same RAG run.",
        ],
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n========== CITATION QUALITY V2 ==========")
    print("Overall:", overall)
    print("Verdicts:", json.dumps(counts, ensure_ascii=False))
    print("Output:", output_path)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
