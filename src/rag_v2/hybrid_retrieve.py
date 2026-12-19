from __future__ import annotations

import argparse
from typing import Any

from qdrant_client import QdrantClient, models

from . import config
from .lexical_retrieve import run_lexical
from .retrieve import embed_query


def _fusion_key(row: dict[str, Any]) -> str | None:
    """Use only the canonical PostgreSQL key to identify the same chunk.

    Content/page fallbacks are deliberately forbidden: two distinct evidence
    records can contain identical text on the same page. Step 23 creates the
    canonical stable_chunk_key and Step 24 copies it unchanged into Qdrant.
    """
    canonical = row.get("stable_chunk_key")
    if isinstance(canonical, str) and canonical.strip():
        return "stable:" + canonical.strip()
    return None


def reciprocal_rank_fusion(
    lexical: list[dict[str, Any]],
    dense: list[dict[str, Any]],
    limit: int,
    k: int = 60,
) -> list[dict[str, Any]]:
    """Fuse PostgreSQL and Qdrant rankings by canonical chunk identity."""
    if not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50.")
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ValueError("k must be a positive integer.")
    fused: dict[str, dict[str, Any]] = {}
    for channel, rows in (("lexical", lexical), ("dense", dense)):
        for rank, row in enumerate(rows, 1):
            key = _fusion_key(row)
            if key is None:
                continue
            item = fused.setdefault(key, {
                "stable_chunk_key": row["stable_chunk_key"].strip(),
                "fusion_key": key,
                "rrf_score": 0.0,
                "retrieval_channels": [],
                "lexical": None,
                "dense": None,
            })
            item["rrf_score"] += 1.0 / (k + rank)
            if channel not in item["retrieval_channels"]:
                item["retrieval_channels"].append(channel)
            item[channel] = row
    ranked = sorted(fused.values(), key=lambda x: (-x["rrf_score"], x["fusion_key"]))
    return ranked[:limit]


def build_qdrant_filter(document_id: str | None = None, evidence_type: str | None = None):
    """Restrict dense retrieval to the same published corpus as PostgreSQL."""
    conditions = [models.FieldCondition(
        key="corpus_version", match=models.MatchValue(value=config.CORPUS_VERSION)
    )]
    if document_id:
        conditions.append(models.FieldCondition(
            key="document_id", match=models.MatchValue(value=document_id)
        ))
    if evidence_type:
        conditions.append(models.FieldCondition(
            key="evidence_type", match=models.MatchValue(value=evidence_type)
        ))
    return models.Filter(must=conditions)


def run(
    question: str,
    limit: int = 8,
    document_id: str | None = None,
    evidence_type: str | None = None,
) -> list[dict[str, Any]]:
    query = question.strip()
    if not query:
        raise ValueError("Question must not be empty.")
    if not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50.")

    lexical = run_lexical(query, limit=min(limit * 3, 50),
                          document_id=document_id, evidence_type=evidence_type)
    vector = embed_query(query)
    qfilter = build_qdrant_filter(document_id, evidence_type)

    if not config.QDRANT_DIR.exists():
        raise FileNotFoundError(f"RAG V2 Qdrant store not found: {config.QDRANT_DIR}")
    client = QdrantClient(path=str(config.QDRANT_DIR))
    try:
        if not client.collection_exists(config.COLLECTION):
            raise RuntimeError(f"Qdrant collection {config.COLLECTION} does not exist.")
        response = client.query_points(collection_name=config.COLLECTION, query=vector,
                                       query_filter=qfilter, limit=limit * 3,
                                       with_payload=True)
        dense = []
        for point in response.points:
            payload = point.payload or {}
            stable_key = payload.get("stable_chunk_key")
            if not isinstance(stable_key, str) or not stable_key.strip():
                continue
            dense.append({
                "stable_chunk_key": stable_key,
                "dense_score": float(point.score),
                "content": payload.get("content"),
                "document_id": payload.get("document_id"),
                "document_title": payload.get("document_title"),
                "document_filename": payload.get("document_filename"),
                "page_number": payload.get("page_number"),
                "page_id": payload.get("page_id"),
                "evidence_id": payload.get("evidence_id"),
                "chunk_index": payload.get("chunk_index"),
                "evidence_type": payload.get("evidence_type"),
                "language_code": payload.get("language_code"),
                "corpus_version": payload.get("corpus_version"),
            })
    finally:
        client.close()

    fused = reciprocal_rank_fusion(lexical, dense, limit)
    print(f"HYBRID retrieval: lexical={len(lexical)} dense={len(dense)} fused={len(fused)}")
    for i, item in enumerate(fused, 1):
        source = item.get("lexical") or item.get("dense") or {}
        print(f"\n[{i}] RRF={item['rrf_score']:.6f} channels={','.join(item['retrieval_channels'])}")
        print("Document:", source.get("document_title") or source.get("document_filename"))
        print("Page:", source.get("page_number"))
        print("Type:", source.get("evidence_type"))
        print(source.get("content") or "[No chunk text]")
    return fused


def main() -> None:
    parser = argparse.ArgumentParser(description="Hybrid PostgreSQL + Qdrant RAG V2 retrieval.")
    parser.add_argument("question")
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument("--document-id")
    parser.add_argument("--evidence-type")
    args = parser.parse_args()
    run(args.question, args.limit, args.document_id, args.evidence_type)


if __name__ == "__main__":
    main()
