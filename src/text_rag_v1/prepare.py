from collections import Counter
from datetime import datetime, timezone
import json
from . import config
from .common import read_jsonl, validate_text_rows, write_json, write_jsonl


def main():
    config.ensure_dirs()
    if not config.TEXT_CHUNKS.exists():
        raise FileNotFoundError(f"Prepared text chunks not found: {config.TEXT_CHUNKS}. Run the existing 01_PREPARE_RAG_V2.ps1 first.")
    rows = read_jsonl(config.TEXT_CHUNKS)
    if not rows:
        raise RuntimeError("Existing text_chunks.jsonl is empty.")
    errors = validate_text_rows(rows)
    if errors:
        raise RuntimeError("Text corpus validation failed:\n" + "\n".join(errors[:40]))
    # Preserve only the already-prepared text evidence. Never pull in Qwen outputs or visual queues.
    out = []
    for r in rows:
        md = dict(r.get("metadata") or {})
        out.append({
            "record_id": r["record_id"],
            "evidence_type": r["evidence_type"],
            "content": r["content"].strip(),
            "embedding_text": (r.get("embedding_text") or r["content"]).strip(),
            "metadata": md,
        })
    write_jsonl(config.INDEX_CORPUS, out)
    docs = Counter(r["metadata"]["document_id"] for r in out)
    langs = Counter(r["metadata"]["language"] for r in out)
    types = Counter(r["evidence_type"] for r in out)
    report = {
        "schema_version": "text-rag-v1-corpus-1.0",
        "input": str(config.TEXT_CHUNKS),
        "output": str(config.INDEX_CORPUS),
        "records": len(out),
        "documents": dict(docs),
        "languages": dict(langs),
        "evidence_types": dict(types),
        "visual_evidence_included": False,
        "additional_hindi_ocr_run": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    write_json(config.REPORT_DIR / "text_corpus_validation.json", report)
    print("========== TEXT-ONLY CORPUS VALIDATED ==========")
    print(json.dumps(report, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
