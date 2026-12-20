from __future__ import annotations
import json
from collections import Counter
from datetime import datetime, timezone

from . import config
from .common import load_json, read_jsonl, stable_id, write_json, write_jsonl


def build() -> dict:
    config.ensure_dirs()
    text_rows = read_jsonl(config.TEXT_CHUNKS)
    if not text_rows:
        raise RuntimeError(f"No text chunks found at {config.TEXT_CHUNKS}. Run build_text_corpus first.")
    rows = list(text_rows)
    visual_count = 0
    partial_count = 0
    visual_ocr_count = 0
    visual_ocr_skipped_not_recommended = 0
    visual_excluded_by_review = 0
    visual_exclusion_details = []
    review_decisions = {}
    if config.VISUAL_REVIEW_FILE.exists():
        review_data = load_json(config.VISUAL_REVIEW_FILE)
        for decision in review_data.get("decisions", []):
            key = (decision.get("document_id"), int(decision.get("pdf_page_number", -1)), decision.get("region_id"))
            review_decisions[key] = decision
    ocr_root = config.RENDER_FIRST_DIR
    for path in sorted(ocr_root.rglob("*.ocr.json")):
        if "visual_region_ocr_v1" not in path.parts or "pages" not in path.parts:
            continue
        record = load_json(path)
        if record.get("status") != "completed" or not (record.get("recognized_text") or "").strip():
            continue
        # OCR is eligible only when the geometry analysis recommended it.
        if record.get("ocr_may_be_needed") is not True:
            visual_ocr_skipped_not_recommended += 1
            continue
        recognized = record["recognized_text"].strip()
        raw_blocks = ((record.get("raw_result") or {}).get("blocks") or [])
        confs = [float(b["conf"]) for b in raw_blocks if (b.get("text") or "").strip() and isinstance(b.get("conf"), (int, float))]
        mean_conf = round(sum(confs) / len(confs), 4) if confs else None
        page_context = ((record.get("native_text_association") or {}).get("inside_text") or "").strip()
        embedding_text = "Targeted visual-region OCR text:\n" + recognized
        if page_context:
            embedding_text += "\n\nAssociated selectable page text (context):\n" + page_context[:1000]
        record_id = stable_id("visual_ocr", record.get("document_id"), record.get("pdf_page_number"), record.get("region_id"), record.get("crop_sha256"))
        rows.append({
            "record_id": record_id,
            "evidence_type": "visual_ocr_text",
            "content": recognized,
            "embedding_text": embedding_text,
            "metadata": {
                "document_id": record.get("document_id"),
                "document_filename": record.get("document_filename"),
                "source_pdf_sha256": record.get("source_pdf_sha256"),
                "pdf_page_number": record.get("pdf_page_number"),
                "region_id": record.get("region_id"),
                "crop_sha256": record.get("crop_sha256"),
                "analysis_path": record.get("analysis_path"),
                "ocr_engine": record.get("engine"),
                "ocr_model_dir": record.get("model_dir"),
                "ocr_mean_confidence": mean_conf,
                "ocr_confidence_block_count": len(confs),
                "ocr_recommendation": True,
                "evidence_origin": "targeted_visual_region_ocr",
                "page_context": page_context[:1200],
            },
        })
        visual_ocr_count += 1

    for path in sorted(config.VISUAL_EVIDENCE_DIR.rglob("*.json")):
        record = load_json(path)
        if record.get("status") != "complete":
            if record.get("status") == "partial":
                partial_count += 1
            continue
        review_key = (record.get("document_id"), int(record.get("pdf_page_number", -1)), record.get("region_id"))
        review = review_decisions.get(review_key, {})
        if review.get("decision") == "exclude_from_semantic_index":
            visual_excluded_by_review += 1
            visual_exclusion_details.append({
                "document_id": review_key[0], "pdf_page_number": review_key[1],
                "region_id": review_key[2], "reason": review.get("reason", "No reason supplied")
            })
            continue
        visual = record.get("visual") or {}
        summary = (visual.get("visual_summary") or "").strip()
        if not summary:
            continue
        objects = visual.get("objects") or []
        labels = visual.get("observed_labels") or []
        relationships = visual.get("relationships") or []
        explanation = (visual.get("scientific_explanation") or "").strip()
        page_context = (record.get("page_context") or "").strip()
        embedding_parts = ["Textbook visual evidence.", "Visual summary: " + summary]
        if objects: embedding_parts.append("Visible components: " + "; ".join(objects))
        if labels: embedding_parts.append("Observed labels: " + "; ".join(labels))
        if relationships: embedding_parts.append("Relationships: " + "; ".join(relationships))
        if explanation: embedding_parts.append("Scientific explanation: " + explanation)
        if page_context: embedding_parts.append("Associated page text: " + page_context[:1200])
        embedding_text = "\n".join(embedding_parts)
        record_id = stable_id("visual", record.get("document_id"), record.get("pdf_page_number"), record.get("region_id"), record.get("crop_sha256"))
        rows.append({
            "record_id": record_id,
            "evidence_type": "visual_description",
            "content": summary,
            "embedding_text": embedding_text,
            "metadata": {
                "document_id": record.get("document_id"),
                "document_filename": record.get("document_filename"),
                "source_pdf_sha256": record.get("source_pdf_sha256"),
                "pdf_page_number": record.get("pdf_page_number"),
                "region_id": record.get("region_id"),
                "crop_sha256": record.get("crop_sha256"),
                "crop_path": record.get("crop_path"),
                "analysis_path": record.get("analysis_path"),
                "candidate_visual_role": record.get("candidate_visual_role"),
                "classification_is_heuristic": record.get("classification_is_heuristic", True),
                "language": "und",
                "visual_objects": objects,
                "visual_labels": labels,
                "visual_relationships": relationships,
                "scientific_explanation": explanation,
                "uncertainties": visual.get("uncertainties") or [],
                "page_context": page_context[:1600],
                "vision_model": record.get("model"),
                "vision_prompt_version": record.get("prompt_version"),
                "evidence_origin": "qwen_model_interpretation",
                "status": "complete",
            },
        })
        visual_count += 1
    record_ids = [row.get("record_id") for row in rows]
    if any(not isinstance(value, str) or not value.strip() for value in record_ids):
        raise RuntimeError("Index corpus contains a record without a valid record_id.")
    if len(record_ids) != len(set(record_ids)):
        raise RuntimeError(
            "Index corpus contains duplicate record_id values. Resolve duplicate "
            "source evidence before writing the corpus."
        )

    count = write_jsonl(config.INDEX_CORPUS, rows)
    report = {
        "schema_version": "rag-index-corpus-v1.1",
        "text_records": len(text_rows),
        "visual_ocr_records": visual_ocr_count,
        "visual_ocr_skipped_not_recommended": visual_ocr_skipped_not_recommended,
        "complete_visual_records": visual_count,
        "partial_visual_records_excluded": partial_count,
        "visual_records_excluded_by_review": visual_excluded_by_review,
        "visual_exclusion_details": visual_exclusion_details,
        "visual_review_file": str(config.VISUAL_REVIEW_FILE) if config.VISUAL_REVIEW_FILE.exists() else None,
        "total_records": count,
        "records_by_evidence_type": dict(Counter(r["evidence_type"] for r in rows)),
        "output": str(config.INDEX_CORPUS),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    write_json(config.REPORT_DIR / "index_corpus_report.json", report)
    print("========== RAG V2 INDEX CORPUS ==========")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    build()
