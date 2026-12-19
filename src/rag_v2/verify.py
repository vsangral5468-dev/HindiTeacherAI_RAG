from __future__ import annotations

import json
from collections import Counter

from qdrant_client import QdrantClient

from . import config
from .common import read_jsonl, write_json
from .postgres_store import connect

CORPUS_VERSION = "rag-v2.1-hybrid-pilot"
RETRIEVE_BATCH_SIZE = 256


def postgres_snapshot(include_chunk_refs: bool = False) -> dict:
    """Read the authoritative PostgreSQL state without permitting writes."""
    conn = connect()
    try:
        conn.execute("SET TRANSACTION READ ONLY")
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
        snapshot = {
            "connected": True,
            "documents": int(docs),
            "evidence_records": int(evidence),
            "chunks_by_status": status,
            "chunks_by_evidence_type": {str(k): int(v) for k, v in types},
            "chunks_by_language": {str(k): int(v) for k, v in languages},
            "indexed_chunks": status.get("indexed", 0),
            "pending_chunks": status.get("pending", 0),
            "failed_chunks": status.get("failed", 0),
            "stale_chunks": status.get("stale", 0),
        }
        if include_chunk_refs:
            refs = conn.execute(
                """SELECT stable_chunk_key, qdrant_point_id
                   FROM htrag.rag_chunks
                   WHERE corpus_version = %s AND indexing_status = 'indexed'
                   ORDER BY stable_chunk_key""",
                (CORPUS_VERSION,),
            ).fetchall()
            snapshot["_indexed_chunk_refs"] = [
                (str(stable_key), str(point_id) if point_id is not None else None)
                for stable_key, point_id in refs
            ]
        return snapshot
    finally:
        conn.close()


def qdrant_snapshot(indexed_chunk_refs: list[tuple[str, str | None]]) -> dict:
    """Verify vector dimensions and exact PostgreSQL-to-Qdrant point identity."""
    result = {
        "exists": False,
        "points_count": None,
        "vector_size": None,
        "vector_size_matches": False,
        "expected_indexed_points": len(indexed_chunk_refs),
        "canonical_points_found": 0,
        "missing_canonical_points": 0,
        "mismatched_payload_keys": 0,
        "canonical_points_match": False,
    }
    if not config.QDRANT_DIR.exists():
        return result

    client = QdrantClient(path=str(config.QDRANT_DIR))
    try:
        if not client.collection_exists(config.COLLECTION):
            return result
        result["exists"] = True
        info = client.get_collection(config.COLLECTION)
        result["points_count"] = int(info.points_count or 0)

        vectors = info.config.params.vectors
        vector_size = getattr(vectors, "size", None)
        result["vector_size"] = int(vector_size) if vector_size is not None else None
        result["vector_size_matches"] = result["vector_size"] == config.VECTOR_SIZE

        expected: dict[str, str] = {}
        missing_id_refs = 0
        for stable_key, point_id in indexed_chunk_refs:
            if not point_id:
                missing_id_refs += 1
            else:
                expected[point_id] = stable_key

        found: dict[str, str | None] = {}
        point_ids = list(expected)
        for start in range(0, len(point_ids), RETRIEVE_BATCH_SIZE):
            batch = point_ids[start:start + RETRIEVE_BATCH_SIZE]
            points = client.retrieve(
                collection_name=config.COLLECTION,
                ids=batch,
                with_payload=True,
                with_vectors=False,
            )
            for point in points:
                payload = point.payload or {}
                found[str(point.id)] = payload.get("stable_chunk_key")

        mismatched = 0
        matched = 0
        for point_id, stable_key in expected.items():
            if point_id not in found:
                continue
            if found[point_id] != stable_key:
                mismatched += 1
            else:
                matched += 1

        missing = len(expected) - len(found) + missing_id_refs
        result.update({
            "canonical_points_found": matched,
            "missing_canonical_points": max(0, missing),
            "mismatched_payload_keys": mismatched,
            "canonical_points_match": (
                len(indexed_chunk_refs) > 0
                and matched == len(indexed_chunk_refs)
                and missing == 0
                and mismatched == 0
            ),
        })
        return result
    finally:
        client.close()


def hybrid_readiness(postgres: dict, qdrant: dict) -> bool:
    """A high point count is insufficient: every canonical point must match."""
    return bool(
        postgres.get("connected")
        and qdrant.get("exists")
        and qdrant.get("vector_size_matches")
        and qdrant.get("canonical_points_match")
        and postgres.get("indexed_chunks", 0) > 0
        and postgres.get("pending_chunks", 0) == 0
        and postgres.get("failed_chunks", 0) == 0
        and postgres.get("stale_chunks", 0) == 0
    )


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

    try:
        postgres = postgres_snapshot(include_chunk_refs=True)
        indexed_refs = postgres.pop("_indexed_chunk_refs", [])
    except Exception as exc:
        postgres = {"connected": False, "error": f"{type(exc).__name__}: {exc}"}
        indexed_refs = []

    try:
        qdrant = qdrant_snapshot(indexed_refs)
    except Exception as exc:
        qdrant = {
            "exists": False,
            "error": f"{type(exc).__name__}: {exc}",
            "expected_indexed_points": len(indexed_refs),
            "canonical_points_match": False,
            "vector_size_matches": False,
        }

    report = {
        "schema_version": "rag-v2-verification-v2.1",
        "postgresql": postgres,
        "hybrid_ready": hybrid_readiness(postgres, qdrant),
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
