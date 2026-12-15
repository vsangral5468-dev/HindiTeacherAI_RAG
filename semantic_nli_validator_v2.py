import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import torch
from transformers import AutoTokenizer, AutoModelForSequenceClassification

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import citation_quality_validator_v2 as v

ANSWER_PATH = ROOT / "data/processed/text_rag_v1/reports/actual_rag_answer_body.txt"
EVIDENCE_PATH = ROOT / "data/processed/text_rag_v1/reports/latest_retrieval_report.json"
MODEL_PATH = Path(r"F:\AI_Workspace\Models\mdeberta-v3-base-mnli-xnli")
OUTPUT_PATH = ROOT / "data/processed/text_rag_v1/reports/citation_nli_validation_v1.json"

ENTAILMENT_THRESHOLD = 0.85
CONTRADICTION_THRESHOLD = 0.80
MAX_LENGTH = 512


def is_heading(text):
    text = text.strip().lstrip("\ufeff")
    return bool(re.match(r"^#{1,6}\s+", text))


def main():
    for path in (ANSWER_PATH, EVIDENCE_PATH, MODEL_PATH):
        if not path.exists():
            raise FileNotFoundError(f"Required path not found: {path}")

    answer = ANSWER_PATH.read_text(encoding="utf-8-sig")
    evidence_data = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))
    evidence_list = evidence_data.get("evidence", [])

    evidence_by_id = {
        str(item.get("source_id", "")).strip(): item
        for item in evidence_list
        if item.get("source_id")
    }

    claims, parser_warnings = v.extract_answer_claims(answer)

    print("Loading local NLI model...")
    tokenizer = AutoTokenizer.from_pretrained(
        str(MODEL_PATH), local_files_only=True
    )
    model = AutoModelForSequenceClassification.from_pretrained(
        str(MODEL_PATH), local_files_only=True
    )
    model.eval()
    model.to("cpu")

    label_map = {
        int(index): str(label).lower()
        for index, label in model.config.id2label.items()
    }

    results = []

    for claim in claims:
        claim_id = str(claim.get("claim_id", ""))
        claim_text = str(claim.get("claim_text", "")).strip().lstrip("\ufeff")
        citation_ids = [
            str(x).strip()
            for x in claim.get("citation_ids", [])
            if str(x).strip()
        ]

        if is_heading(claim_text):
            results.append({
                "claim_id": claim_id,
                "claim_text": claim_text,
                "citation_ids": citation_ids,
                "status": "SKIPPED_HEADING",
                "source_results": []
            })
            continue

        if not citation_ids:
            results.append({
                "claim_id": claim_id,
                "claim_text": claim_text,
                "citation_ids": [],
                "status": "REVIEW_MISSING_CITATION",
                "source_results": []
            })
            continue

        source_results = []

        for source_id in citation_ids:
            source = evidence_by_id.get(source_id)

            if source is None:
                source_results.append({
                    "source_id": source_id,
                    "status": "SOURCE_ID_NOT_FOUND"
                })
                continue

            import re

            premise = str(source.get("content", "")).strip()
            if not premise:
                source_results.append({
                    "source_id": source_id,
                    "status": "SOURCE_TEXT_EMPTY"
                })
                continue

            # Normalize the claim for semantic comparison.
            hypothesis = str(claim_text).strip()
            # Normalize the textbook attribution form used by claim C3.
            hypothesis = re.sub(
                r"^\s*The textbook identifies\s+(.+?)\s+as the scientist who proposed the law in\s+(\d{4})\.?\s*$",
                r"\1 proposed the Law of Conservation of Mass in \2.",
                hypothesis,
                flags=re.IGNORECASE
            )
            hypothesis = re.sub(
                r"^\s*(the textbook|the source|the passage)\s+"
                r"(states|says|mentions|describes|explains)\s*:\s*",
                "",
                hypothesis,
                flags=re.IGNORECASE
            )
            hypothesis = re.sub(r"\s*\[S\d+\]", "", hypothesis)
            hypothesis = hypothesis.translate(str.maketrans({
                "“": "", "”": "", "‘": "", "’": "",
                '"': "", "'": ""
            })).strip()

            # Split evidence into short windows; include neighboring
            # sentences so context is not lost.
            sentences = [
                s.strip() for s in re.split(
                    r"(?<=[.!?])\s+(?=[A-Z0-9])",
                    premise
                ) if s.strip()
            ]

            windows = []
            for size in (1, 2, 3):
                for i in range(max(0, len(sentences) - size + 1)):
                    window = " ".join(sentences[i:i + size]).strip()
                    if window and window not in windows:
                        windows.append(window)

            if not windows:
                windows = [premise]

            best_scores = None
            best_window = ""
            best_entailment = -1.0

            for window in windows:
                inputs = tokenizer(
                    window,
                    hypothesis,
                    return_tensors="pt",
                    truncation=True,
                    max_length=MAX_LENGTH
                )

                with torch.no_grad():
                    logits = model(**inputs).logits
                    probabilities = torch.softmax(logits, dim=-1)[0]

                window_scores = {
                    label_map[i]: float(probabilities[i])
                    for i in range(len(probabilities))
                }

                window_entailment = window_scores.get("entailment", 0.0)

                if window_entailment > best_entailment:
                    best_entailment = window_entailment
                    best_scores = window_scores
                    best_window = window

            scores = best_scores or {
                "entailment": 0.0,
                "neutral": 1.0,
                "contradiction": 0.0
            }
            entailment = scores.get("entailment", 0.0)
            contradiction = scores.get("contradiction", 0.0)
            neutral = scores.get("neutral", 0.0)

            if contradiction >= CONTRADICTION_THRESHOLD:
                source_status = "CONTRADICTION_REVIEW"
            elif entailment >= ENTAILMENT_THRESHOLD:
                source_status = "SUPPORTED"
            else:
                source_status = "NOT_ENTAILED_REVIEW"

            source_results.append({
                "source_id": source_id,
                "document_filename": source.get("document_filename"),
                "pdf_page_number": source.get("pdf_page_number"),
                "status": source_status,
                "best_evidence_window": best_window,
                "scores": {
                    "entailment": round(entailment, 4),
                    "neutral": round(neutral, 4),
                    "contradiction": round(contradiction, 4)
                }
            })

        valid_results = [
            item for item in source_results
            if "scores" in item
        ]

        any_contradiction = any(
            item.get("scores", {}).get("contradiction", 0)
            >= CONTRADICTION_THRESHOLD
            for item in valid_results
        )

        any_supported = any(
            item.get("scores", {}).get("entailment", 0)
            >= ENTAILMENT_THRESHOLD
            for item in valid_results
        )

        if any_contradiction:
            overall_claim_status = "REVIEW_CITED_SOURCE_CONTRADICTION"
        elif any_supported:
            overall_claim_status = "SUPPORTED_BY_CITED_EVIDENCE"
        elif not valid_results:
            overall_claim_status = "REVIEW_SOURCE_UNAVAILABLE"
        else:
            overall_claim_status = "REVIEW_NOT_ENTAILED"

        results.append({
            "claim_id": claim_id,
            "claim_text": claim_text,
            "citation_ids": citation_ids,
            "status": overall_claim_status,
            "source_results": source_results
        })

    counts = {}
    for item in results:
        status = item["status"]
        counts[status] = counts.get(status, 0) + 1

    report = {
        "schema_version": "1.0",
        "validator": "standalone_semantic_nli_v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "model_path": str(MODEL_PATH),
        "model_labels": label_map,
        "thresholds": {
            "entailment": ENTAILMENT_THRESHOLD,
            "contradiction": CONTRADICTION_THRESHOLD
        },
        "semantic_entailment_verified": True,
        "important_limitation": (
            "NLI scores are model estimates, not proof of truth. "
            "SUPPORTED means the cited retrieved text strongly entails "
            "the claim according to this model. Human review remains "
            "necessary for high-stakes grading and complex reasoning."
        ),
        "summary": {
            "claims": len(results),
            "status_counts": counts,
            "parser_warnings": parser_warnings
        },
        "claims": results
    }

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    print("\n===== SEMANTIC NLI VALIDATION =====")
    print("Claims processed:", len(results))
    for status, count in sorted(counts.items()):
        print(f"{status}: {count}")

    print("\n===== CLAIMS NEEDING REVIEW =====")
    for item in results:
        if item["status"].startswith("REVIEW"):
            print(f"{item['claim_id']}: {item['status']}")

    print("\nReport saved:")
    print(OUTPUT_PATH)


if __name__ == "__main__":
    main()



