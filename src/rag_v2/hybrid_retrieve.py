from __future__ import annotations

import argparse
from typing import Any

from qdrant_client import QdrantClient, models

from . import config
from .lexical_retrieve import run_lexical
from .retrieve import embed_query


def _fusion_key(row: dict[str, Any]) -> str | None:
    """Return a shared identity for lexical and dense copies of the same chunk.

    Prefer the canonical PostgreSQL stable_chunk_key. Older Qdrant payloads do
    not contain it, so fall back to a deterministic identity based on source,
    page, evidence type and exact content hash. This never merges records whose
    source/page/type/content cannot be established.
    """
    canonical = row.get("stable_chunk_key")
    document_id = row.get("document_id")
    page = row.get("page_number")
    if page is None:
        page = row.get("pdf_page_number")
    evidence_type = row.get("evidence_type")
    content = row.get("content")
    if not document_id or page is None or not evidence_type or not isinstance(content, str) or not content.strip():
        return None

    import hashlib
    digest = hashlib.sha256(content.strip().encode("utf-8")).hexdigest()
    chunk_index = row.get("chunk_index")
    if chunk_index is not None:
        return f"content:{document_id}:{int(page)}:{evidence_type}:{chunk_index}:{digest}"
    if isinstance(canonical, str) and canonical.strip():
        return "stable:" + canonical.strip()
    return f"content:{document_id}:{int(page)}:{evidence_type}:{digest}"


def reciprocal_rank_fusion(
    lexical: list[dict[str, Any]],
    dense: list[dict[str, Any]],
    limit: int,
    k: int = 60,
) -> list[dict[str, Any]]:
    """Fuse lexical and dense rankings using stable or verified content identity."""
    if not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50.")
    fused: dict[str, dict[str, Any]] = {}
    for channel, rows in (("lexical", lexical), ("dense", dense)):
        for rank, row in enumerate(rows, 1):
            key = _fusion_key(row)
            if key is None:
                continue
            item = fused.setdefault(key, {
                "stable_chunk_key": row.get("stable_chunk_key"),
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

    lexical = run_lexical(query, limit=limit * 3,
                          document_id=document_id, evidence_type=evidence_type)
    vector = embed_query(query)
    conditions = []
    if document_id:
        conditions.append(models.FieldCondition(key="document_id",
            match=models.MatchValue(value=document_id)))
    if evidence_type:
        conditions.append(models.FieldCondition(key="evidence_type",
            match=models.MatchValue(value=evidence_type)))
    qfilter = models.Filter(must=conditions) if conditions else None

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
            if not stable_key:
                continue
            dense.append({
                "stable_chunk_key": stable_key,
                "dense_score": float(point.score),
                "content": payload.get("content"),
                "record_id": payload.get("record_id"),
                "document_id": payload.get("document_id"),
                "document_filename": payload.get("document_filename"),
                "pdf_page_number": payload.get("pdf_page_number"),
                "evidence_type": payload.get("evidence_type"),
                "region_id": payload.get("region_id"),
            })
    finally:
        client.close()

    fused = reciprocal_rank_fusion(lexical, dense, limit)
    print(f"HYBRID retrieval: lexical={len(lexical)} dense={len(dense)} fused={len(fused)}")
    for i, item in enumerate(fused, 1):
        source = item.get("lexical") or item.get("dense") or {}
        print(f"\n[{i}] RRF={item['rrf_score']:.6f} channels={','.join(item['retrieval_channels'])}")
        print("Document:", source.get("document_title") or source.get("document_filename"))
        print("Page:", source.get("page_number") or source.get("pdf_page_number"))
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
