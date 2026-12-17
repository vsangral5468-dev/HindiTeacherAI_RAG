from __future__ import annotations
import argparse
import json
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter
from datetime import datetime, timezone

from qdrant_client import QdrantClient, models

from . import config
from .common import read_jsonl, write_json


def embed_batch(texts: list[str], timeout: int = 300) -> list[list[float]]:
    body = json.dumps({"model": config.EMBED_MODEL, "input": texts}).encode("utf-8")
    req = urllib.request.Request(config.OLLAMA_EMBED_URL, data=body,
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        details = exc.read().decode("utf-8", errors="replace")[:1000]
        raise RuntimeError(f"Ollama embedding HTTP {exc.code}: {details}") from exc
    vectors = result.get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise RuntimeError("Embedding response count does not match input batch.")
    for i, vector in enumerate(vectors):
        if not isinstance(vector, list) or len(vector) != config.VECTOR_SIZE:
            actual = len(vector) if isinstance(vector, list) else type(vector).__name__
            raise RuntimeError(f"Embedding {i} dimension mismatch: expected {config.VECTOR_SIZE}, got {actual}")
    return vectors


def main() -> None:
    parser = argparse.ArgumentParser(description="Embed and index RAG V2 text+visual evidence.")
    parser.add_argument("--recreate", action="store_true", help="Delete and recreate ONLY the RAG V2 collection.")
    parser.add_argument("--batch-size", type=int, default=config.EMBED_BATCH_SIZE)
    args = parser.parse_args()
    if args.batch_size < 1 or args.batch_size > 64:
        raise ValueError("batch-size must be between 1 and 64")

    rows = read_jsonl(config.INDEX_CORPUS)
    if not rows:
        raise RuntimeError(f"Index corpus is empty: {config.INDEX_CORPUS}")
    if any(not (r.get("embedding_text") or "").strip() for r in rows):
        raise RuntimeError("Index corpus contains an empty embedding_text value.")

    # This collection is shared with PostgreSQL lexical retrieval. Every point
    # must carry the same canonical chunk key as htrag.rag_chunks.
    for index, row in enumerate(rows):
        metadata = row.get("metadata")
        stable_key = row.get("stable_chunk_key") or (
            metadata.get("stable_chunk_key") if isinstance(metadata, dict) else None
        )
        if not isinstance(stable_key, str) or not stable_key.strip():
            raise RuntimeError(
                "Refusing to index file-corpus rows without stable_chunk_key into "
                "the hybrid collection. Use scripts.phase2e_step23_build_pg_chunks "
                "and scripts.phase2e_step24_index_pg_chunks; the file-based "
                "build_index_corpus pipeline does not create PostgreSQL chunk identities."
            )
        if not isinstance(metadata, dict) or any(
            metadata.get(field) is None for field in ("document_id", "page_number", "chunk_index")
        ):
            raise RuntimeError(
                f"Index corpus row {index} lacks document/page/chunk provenance."
            )
        if row.get("content") != row.get("embedding_text"):
            raise RuntimeError(
                "Hybrid collection requires embedding_text to equal the persisted "
                "PostgreSQL chunk content. Use the Step 23/24 pipeline."
            )
    stable_keys = [
        row.get("stable_chunk_key") or row["metadata"]["stable_chunk_key"]
        for row in rows
    ]
    if len(stable_keys) != len(set(stable_keys)):
        raise RuntimeError("Index corpus contains duplicate stable_chunk_key values.")

    config.QDRANT_DIR.parent.mkdir(parents=True, exist_ok=True)
    client = QdrantClient(path=str(config.QDRANT_DIR))
    try:
        exists = client.collection_exists(config.COLLECTION)
        if exists and args.recreate:
            print("Recreating isolated collection:", config.COLLECTION)
            client.delete_collection(config.COLLECTION)
            exists = False
        if not exists:
            client.create_collection(
                collection_name=config.COLLECTION,
                vectors_config=models.VectorParams(size=config.VECTOR_SIZE, distance=models.Distance.COSINE),
            )
        else:
            info = client.get_collection(config.COLLECTION)
            size = info.config.params.vectors.size
            if size != config.VECTOR_SIZE:
                raise RuntimeError(f"Existing collection vector size is {size}; expected {config.VECTOR_SIZE}.")

        inserted = 0
        t0 = time.perf_counter()
        for start in range(0, len(rows), args.batch_size):
            batch = rows[start:start + args.batch_size]
            vectors = embed_batch([r["embedding_text"] for r in batch])
            points = []
            for row, vector in zip(batch, vectors):
                metadata = row.get("metadata") or {}
                stable_key = row.get("stable_chunk_key") or metadata["stable_chunk_key"]
                point_id = str(uuid.uuid5(
                    uuid.NAMESPACE_URL, "hindi-teacher-rag-v2-chunk:" + stable_key
                ))
                payload = {
                    "stable_chunk_key": stable_key,
                    "record_id": row.get("record_id"),
                    "evidence_type": row["evidence_type"],
                    "content": row["content"],
                    "document_id": metadata["document_id"],
                    "page_number": metadata["page_number"],
                    "chunk_index": metadata["chunk_index"],
                    "corpus_version": metadata.get("corpus_version", "rag-v2.1-hybrid-pilot"),
                    **metadata,
                }
                points.append(models.PointStruct(id=point_id, vector=vector, payload=payload))
            client.upsert(collection_name=config.COLLECTION, points=points, wait=True)
            inserted += len(points)
            print(f"Indexed {inserted}/{len(rows)} records")

        info = client.get_collection(config.COLLECTION)
        report = {
            "schema_version": "rag-index-run-v1.0",
            "collection": config.COLLECTION,
            "qdrant_path": str(config.QDRANT_DIR),
            "embedding_model": config.EMBED_MODEL,
            "vector_size": config.VECTOR_SIZE,
            "records_in_corpus": len(rows),
            "upserted_this_run": inserted,
            "stored_points": info.points_count,
            "types_in_corpus": dict(Counter(r["evidence_type"] for r in rows)),
            "elapsed_seconds": round(time.perf_counter() - t0, 2),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "existing_prototype_touched": False,
        }
        write_json(config.REPORT_DIR / "qdrant_index_report.json", report)
        print("========== QDRANT RAG V2 INDEX COMPLETE ==========")
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        client.close()


if __name__ == "__main__":
    main()
