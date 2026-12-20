from __future__ import annotations

import argparse
import json
import math
import uuid
import urllib.error
import urllib.request

from qdrant_client import QdrantClient, models

from src.rag_v2 import config
from src.rag_v2.postgres_store import connect

POINT_NAMESPACE = "hindi-teacher-rag-v2-chunk:"


def embed(texts: list[str]) -> list[list[float]]:
    if not texts or any(not isinstance(text, str) or not text.strip() for text in texts):
        raise ValueError("Embedding input must contain non-empty text strings.")
    body = json.dumps({"model": config.EMBED_MODEL, "input": texts}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(config.OLLAMA_EMBED_URL, data=body,
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=300) as response:
            result = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"Embedding request failed: {exc}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Embedding endpoint returned invalid JSON/UTF-8.") from exc
    if not isinstance(result, dict):
        raise RuntimeError("Embedding endpoint returned an unexpected response.")
    vectors = result.get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise RuntimeError("Embedding response count mismatch.")

    checked: list[list[float]] = []
    for vector_index, vector in enumerate(vectors):
        if not isinstance(vector, list) or len(vector) != config.VECTOR_SIZE:
            raise RuntimeError(
                f"Embedding vector {vector_index} dimension mismatch: expected {config.VECTOR_SIZE}."
            )
        checked_vector: list[float] = []
        for value_index, value in enumerate(vector):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise RuntimeError(
                    f"Embedding value [{vector_index}][{value_index}] is not numeric."
                )
            number = float(value)
            if not math.isfinite(number):
                raise RuntimeError(
                    f"Embedding value [{vector_index}][{value_index}] is not finite."
                )
            checked_vector.append(number)
        checked.append(checked_vector)
    return checked


def validate_collection_config(client: QdrantClient, collection: str) -> None:
    info = client.get_collection(collection)
    vectors = info.config.params.vectors
    if isinstance(vectors, dict) or not hasattr(vectors, "size"):
        raise RuntimeError(
            f"Collection {collection} must use one unnamed dense vector; named/multi-vector "
            "configuration is not accepted by this indexer."
        )
    if vectors.size != config.VECTOR_SIZE:
        raise RuntimeError(
            f"Qdrant vector size mismatch: collection={vectors.size}, "
            f"embedding_model={config.VECTOR_SIZE}."
        )
    distance = getattr(vectors.distance, "value", str(vectors.distance)).lower()
    if distance != "cosine":
        raise RuntimeError(
            f"Qdrant distance mismatch: collection={distance}, expected=cosine."
        )


def verify_qdrant_points(client: QdrantClient, collection: str, points) -> None:
    expected = {str(point.id): point.payload["stable_chunk_key"] for point in points}
    stored = client.retrieve(
        collection_name=collection,
        ids=list(expected),
        with_payload=["stable_chunk_key"],
        with_vectors=False,
    )
    actual = {str(point.id): (point.payload or {}).get("stable_chunk_key") for point in stored}
    missing = sorted(set(expected) - set(actual))
    mismatched = sorted(
        point_id for point_id, stable_key in expected.items()
        if point_id in actual and actual[point_id] != stable_key
    )
    if missing or mismatched or len(stored) != len(points):
        raise RuntimeError(
            "Qdrant post-upsert verification failed: "
            f"expected={len(points)}, retrieved={len(stored)}, "
            f"missing_ids={missing[:5]}, payload_mismatches={mismatched[:5]}."
        )


def main() -> None:
    ap = argparse.ArgumentParser(description="Index persisted PostgreSQL chunks into Qdrant.")
    ap.add_argument("--batch-size", type=int, default=8)
    ap.add_argument("--apply", action="store_true", help="Write points to Qdrant and mark chunks indexed.")
    ap.add_argument("--document-id")
    args = ap.parse_args()
    if not 1 <= args.batch_size <= 32:
        raise ValueError("batch-size must be between 1 and 32.")

    conn = connect()
    client = None
    try:
        document_filter = (
            "AND (c.document_id::text = %s OR d.stable_key = %s)"
            if args.document_id else ""
        )
        params = (args.document_id, args.document_id) if args.document_id else ()

        stale_rows = conn.execute(f"""
            SELECT c.stable_chunk_key, c.qdrant_point_id
            FROM htrag.rag_chunks c
            JOIN htdoc.documents d ON d.document_id = c.document_id
            WHERE c.indexing_status = 'stale' {document_filter}
            ORDER BY c.document_id, c.chunk_index
        """, params).fetchall()
        pending_rows = conn.execute(f"""
            SELECT c.stable_chunk_key, c.document_id, c.evidence_id, c.page_id,
                   c.chunk_text, c.evidence_type, c.language_code, c.corpus_version,
                   c.chunk_index, COALESCE(p.page_number, e.page_number) AS page_number,
                   d.title AS document_title, d.source_filename
            FROM htrag.rag_chunks c
            JOIN htdoc.documents d ON d.document_id = c.document_id
            LEFT JOIN htdoc.document_pages p ON p.page_id = c.page_id
            LEFT JOIN htdoc.evidence_records e ON e.evidence_id = c.evidence_id
            WHERE c.indexing_status IN ('pending','failed') {document_filter}
            ORDER BY c.document_id, c.chunk_index, c.stable_chunk_key
        """, params).fetchall()

        collection_exists = False
        if config.QDRANT_DIR.is_dir() and (config.QDRANT_DIR / "meta.json").is_file():
            client = QdrantClient(path=str(config.QDRANT_DIR))
            collection_exists = client.collection_exists(config.COLLECTION)

        if not args.apply:
            collection_status = "MISSING"
            if collection_exists:
                validate_collection_config(client, config.COLLECTION)
                collection_status = "EXISTS_AND_COMPATIBLE"
            print(json.dumps({
                "status": "DRY_RUN" if collection_exists else "BLOCKED_COLLECTION_MISSING",
                "pending_chunks": len(pending_rows),
                "stale_chunks_to_retire": len(stale_rows),
                "stale_qdrant_points_to_delete": sum(1 for _, point_id in stale_rows if point_id is not None),
                "qdrant_directory": str(config.QDRANT_DIR),
                "qdrant_collection": config.COLLECTION,
                "collection_status": collection_status,
                "embedding_model": config.EMBED_MODEL,
                "embedding_dimensions": config.VECTOR_SIZE,
                "writes": False,
                "payload_fields": [
                    "stable_chunk_key", "document_id", "evidence_id", "page_id",
                    "chunk_index", "page_number", "evidence_type", "language_code",
                    "corpus_version", "document_title", "document_filename"
                ],
            }, indent=2))
            return

        if client is None or not collection_exists:
            raise RuntimeError(
                f"Qdrant collection {config.COLLECTION} is missing at {config.QDRANT_DIR}. "
                "Run the separate Step 24 collection preparation command explicitly; "
                "this indexer never creates collections."
            )
        validate_collection_config(client, config.COLLECTION)

        stale_point_ids = [str(point_id) for _, point_id in stale_rows if point_id is not None]
        # Stale deletion remains limited to the exact point IDs recorded for the
        # selected document(s); no collection-wide delete is performed.
        for start in range(0, len(stale_point_ids), 256):
            client.delete(
                collection_name=config.COLLECTION,
                points_selector=models.PointIdsList(points=stale_point_ids[start:start + 256]),
                wait=True,
            )

        stale_keys = [stable_key for stable_key, _ in stale_rows]
        if stale_keys:
            with conn.transaction():
                conn.execute("""
                    UPDATE htrag.rag_chunks
                    SET indexing_status = 'deleted', qdrant_point_id = NULL,
                        indexing_error = NULL, updated_at = now()
                    WHERE stable_chunk_key = ANY(%s) AND indexing_status = 'stale'
                """, (stale_keys,))

        indexed = 0
        expected_indexed: list[tuple[uuid.UUID, str]] = []
        for start in range(0, len(pending_rows), args.batch_size):
            batch = pending_rows[start:start + args.batch_size]
            vectors = embed([row[4] for row in batch])
            points = []
            for row, vector in zip(batch, vectors):
                (stable_key, doc_id, evidence_id, page_id, chunk_text, kind, language,
                 corpus, chunk_index, page_number, document_title, document_filename) = row
                point_id = uuid.uuid5(uuid.NAMESPACE_URL, POINT_NAMESPACE + stable_key)
                points.append(models.PointStruct(id=str(point_id), vector=vector, payload={
                    "stable_chunk_key": stable_key, "document_id": str(doc_id),
                    "evidence_id": str(evidence_id) if evidence_id else None,
                    "page_id": str(page_id) if page_id else None,
                    "chunk_index": chunk_index, "page_number": page_number,
                    "content": chunk_text, "evidence_type": kind,
                    "language_code": language, "corpus_version": corpus,
                    "document_title": document_title, "document_filename": document_filename,
                }))
            client.upsert(collection_name=config.COLLECTION, points=points, wait=True)
            verify_qdrant_points(client, config.COLLECTION, points)
            with conn.transaction():
                for point in points:
                    cursor = conn.execute("""
                        UPDATE htrag.rag_chunks
                        SET qdrant_point_id = %s, indexing_status = 'indexed',
                            indexing_error = NULL, updated_at = now()
                        WHERE stable_chunk_key = %s AND indexing_status IN ('pending','failed')
                    """, (uuid.UUID(point.id), point.payload["stable_chunk_key"]))
                    if cursor.rowcount != 1:
                        raise RuntimeError(
                            "PostgreSQL chunk status update did not affect exactly one row "
                            f"for stable_chunk_key={point.payload['stable_chunk_key']}."
                        )
            expected_indexed.extend(
                (uuid.UUID(point.id), point.payload["stable_chunk_key"]) for point in points
            )
            indexed += len(points)

        # Verify the committed PostgreSQL state after all batch transactions.
        if expected_indexed:
            keys = [stable_key for _, stable_key in expected_indexed]
            persisted = conn.execute("""
                SELECT stable_chunk_key, qdrant_point_id, indexing_status
                FROM htrag.rag_chunks
                WHERE stable_chunk_key = ANY(%s)
            """, (keys,)).fetchall()
            persisted_by_key = {row[0]: row for row in persisted}
            failures = [
                stable_key for point_id, stable_key in expected_indexed
                if stable_key not in persisted_by_key
                or persisted_by_key[stable_key][1] != point_id
                or persisted_by_key[stable_key][2] != "indexed"
            ]
            if failures:
                raise RuntimeError(
                    "Post-commit PostgreSQL verification failed for stable chunk keys: "
                    + ", ".join(failures[:5])
                )

        print(json.dumps({
            "status": "INDEXED_AND_VERIFIED",
            "indexed_chunks": indexed,
            "verified_qdrant_points": len(expected_indexed),
            "verified_postgres_chunks": len(expected_indexed),
            "retired_chunks": len(stale_rows),
            "deleted_qdrant_points": len(stale_point_ids),
            "qdrant_directory": str(config.QDRANT_DIR),
            "qdrant_collection": config.COLLECTION,
            "collection_recreated": False,
        }, indent=2))
    finally:
        if client is not None:
            client.close()
        conn.close()


if __name__ == "__main__":
    main()
