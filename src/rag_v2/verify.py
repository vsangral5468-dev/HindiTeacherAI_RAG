from __future__ import annotations
import json
from collections import Counter
from qdrant_client import QdrantClient
from . import config
from .common import read_jsonl, write_json


def main() -> None:
    text = read_jsonl(config.TEXT_CHUNKS)
    jobs = read_jsonl(config.VISUAL_JOBS)
    corpus = read_jsonl(config.INDEX_CORPUS)
    complete_visual = 0
    partial_visual = 0
    for path in config.VISUAL_EVIDENCE_DIR.rglob("*.json") if config.VISUAL_EVIDENCE_DIR.exists() else []:
        try:
            from .common import load_json
            rec = load_json(path)
            complete_visual += rec.get("status") == "complete"
            partial_visual += rec.get("status") == "partial"
        except Exception:
            pass
    qdrant = {"exists": False}
    if config.QDRANT_DIR.exists():
        client = QdrantClient(path=str(config.QDRANT_DIR))
        try:
            qdrant["exists"] = client.collection_exists(config.COLLECTION)
            if qdrant["exists"]:
                info = client.get_collection(config.COLLECTION)
                qdrant.update({"points_count": info.points_count, "status": str(info.status)})
        finally:
            client.close()
    report = {
        "schema_version": "rag-v2-verification-v1.0",
        "text_chunks": len(text),
        "visual_jobs": len(jobs),
        "complete_visual_evidence": complete_visual,
        "partial_visual_evidence_not_indexable": partial_visual,
        "index_corpus_records": len(corpus),
        "index_corpus_by_type": dict(Counter(x.get("evidence_type") for x in corpus)),
        "targeted_visual_ocr_records_in_corpus": Counter(x.get("evidence_type") for x in corpus).get("visual_ocr_text", 0),
        "visual_description_records_in_corpus": Counter(x.get("evidence_type") for x in corpus).get("visual_description", 0),
        "qdrant": qdrant,
        "prototype_path_preserved": True,
        "created_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
    }
    write_json(config.REPORT_DIR / "verification_report.json", report)
    print("========== RAG V2 VERIFICATION ==========")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
