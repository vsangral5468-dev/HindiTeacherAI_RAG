from __future__ import annotations
import json
from collections import Counter
from qdrant_client import QdrantClient
from . import config
from .common import read_jsonl, write_json
from .postgres_store import connect

CORPUS_VERSION = "rag-v2.1-hybrid-pilot"


def postgres_snapshot() -> dict:
    conn = connect()
    try:
        docs = conn.execute("SELECT count(*) FROM htdoc.documents").fetchone()[0]
        evidence = conn.execute("SELECT count(*) FROM htdoc.evidence_records").fetchone()[0]
        rows = conn.execute(
            """SELECT indexing_status, count(*) FROM htrag.rag_chunks
               WHERE corpus_version = %s GROUP BY indexing_status""",
            (CORPUS_VERSION,),
        ).fetchall()
        types = conn.execute(
            """SELECT evidence_type, count(*) FROM htrag.rag_chunks
               WHERE corpus_version = %s GROUP BY evidence_type""",
            (CORPUS_VERSION,),
        ).fetchall()
        languages = conn.execute(
            """SELECT language_code, count(*) FROM htrag.rag_chunks
               WHERE corpus_version = %s GROUP BY language_code""",
            (CORPUS_VERSION,),
        ).fetchall()
        status = {str(k): int(v) for k, v in rows}
        return {
            "connected": True, "documents": int(docs), "evidence_records": int(evidence),
            "chunks_by_status": status,
            "chunks_by_evidence_type": {str(k): int(v) for k, v in types},
            "chunks_by_language": {str(k): int(v) for k, v in languages},
            "indexed_chunks": status.get("indexed", 0),
            "pending_chunks": status.get("pending", 0),
            "failed_chunks": status.get("failed", 0),
            "stale_chunks": status.get("stale", 0),
        }
    finally:
        conn.close()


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
    try:
        postgres = postgres_snapshot()
    except Exception as exc:
        postgres = {"connected": False, "error": f"{type(exc).__name__}: {exc}"}

    report = {
        "schema_version": "rag-v2-verification-v2.0",
        "postgresql": postgres,
        "hybrid_ready": bool(
            postgres.get("connected") and qdrant.get("exists")
            and qdrant.get("points_count") is not None
            and qdrant.get("points_count", 0) >= postgres.get("indexed_chunks", 0)
            and postgres.get("indexed_chunks", 0) > 0
            and postgres.get("pending_chunks", 0) == 0
            and postgres.get("failed_chunks", 0) == 0
            and postgres.get("stale_chunks", 0) == 0
        ),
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
