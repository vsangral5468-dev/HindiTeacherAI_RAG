from __future__ import annotations

import argparse
import json
import math
import urllib.error
import urllib.request
from typing import Any

from qdrant_client import QdrantClient, models

from . import config


def embed_query(text: str) -> list[float]:
    """Create one BGE-M3 query embedding using the configured Ollama endpoint."""
    question = text.strip()
    if not question:
        raise ValueError("Question must not be empty.")

    body = json.dumps(
        {"model": config.EMBED_MODEL, "input": question},
        ensure_ascii=False,
    ).encode("utf-8")

    request = urllib.request.Request(
        config.OLLAMA_EMBED_URL,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        details = exc.read().decode("utf-8", errors="replace")[:1000]
        raise RuntimeError(f"Ollama embedding HTTP {exc.code}: {details}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Could not connect to Ollama embedding endpoint "
            f"{config.OLLAMA_EMBED_URL}: {exc}"
        ) from exc

    vectors = result.get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != 1:
        raise RuntimeError(
            "Ollama query embedding response must contain exactly one vector."
        )

    vector = vectors[0]
    if not isinstance(vector, list) or len(vector) != config.VECTOR_SIZE:
        actual = len(vector) if isinstance(vector, list) else type(vector).__name__
        raise RuntimeError(
            f"Query embedding dimension mismatch: expected "
            f"{config.VECTOR_SIZE}, got {actual}."
        )

    checked_vector: list[float] = []
    for index, value in enumerate(vector):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise RuntimeError(
                f"Query embedding value at index {index} is not numeric."
            )
        number = float(value)
        if not math.isfinite(number):
            raise RuntimeError(
                f"Query embedding value at index {index} is not finite."
            )
        checked_vector.append(number)

    return checked_vector


def run(
    question: str,
    limit: int,
    document_id: str | None,
    evidence_type: str | None,
) -> list[dict[str, Any]]:
    """Retrieve ranked evidence records from the local RAG v2 Qdrant collection."""
    question = question.strip()
    if not question:
        raise ValueError("Question must not be empty.")
    if limit < 1 or limit > 50:
        raise ValueError("limit must be between 1 and 50.")

    if not config.QDRANT_DIR.exists():
        raise FileNotFoundError(
            f"RAG V2 Qdrant store not found: {config.QDRANT_DIR}"
        )

    vector = embed_query(question)

    filter_conditions = []
    if document_id:
        filter_conditions.append(
            models.FieldCondition(
                key="document_id",
                match=models.MatchValue(value=document_id),
            )
        )
    if evidence_type:
        allowed_types = {"native_text", "ocr_text", "visual_description", "visual_ocr_text"}
        if evidence_type not in allowed_types:
            raise ValueError(
                f"Unsupported evidence_type: {evidence_type}. "
                f"Allowed values: {', '.join(sorted(allowed_types))}"
            )
        filter_conditions.append(
            models.FieldCondition(
                key="evidence_type",
                match=models.MatchValue(value=evidence_type),
            )
        )

    query_filter = (
        models.Filter(must=filter_conditions) if filter_conditions else None
    )

    client = QdrantClient(path=str(config.QDRANT_DIR))
    try:
        if not client.collection_exists(config.COLLECTION):
            raise RuntimeError(
                f"Collection {config.COLLECTION} does not exist. "
                "Run the RAG v2 indexer first."
            )

        response = client.query_points(
            collection_name=config.COLLECTION,
            query=vector,
            query_filter=query_filter,
            limit=limit,
            with_payload=True,
        )
        points = response.points

        output: list[dict[str, Any]] = []
        print("========== RAG V2 RETRIEVAL ==========")
        print("Question:", question)
        print("Collection:", config.COLLECTION)
        print("Embedding model:", config.EMBED_MODEL)
        print("Results requested:", limit)
        print("Results returned:", len(points))

        for rank, point in enumerate(points, start=1):
            payload = point.payload or {}

            item: dict[str, Any] = {
                "rank": rank,
                "score": round(float(point.score), 5),
                "record_id": payload.get("record_id"),
                "stable_chunk_key": payload.get("stable_chunk_key"),
                "evidence_type": payload.get("evidence_type"),
                "document_id": payload.get("document_id"),
                "document_title": payload.get("document_title"),
                "document_filename": payload.get("document_filename"),
                "page_number": payload.get("page_number"),
                "pdf_page_number": payload.get("pdf_page_number"),
                "chunk_index": payload.get("chunk_index"),
                "evidence_id": payload.get("evidence_id"),
                "region_id": payload.get("region_id"),
                "content": payload.get("content"),
                "metadata": {
                    key: value
                    for key, value in payload.items()
                    if key not in {
                        "content",
                        "record_id",
                        "evidence_type",
                        "corpus_version",
                    }
                },
            }
            output.append(item)

            print(
                f"\n[{rank}] score={item['score']} "
                f"type={item['evidence_type']}"
            )
            print("Record ID:", item["record_id"])
            print(
                "Source:",
                item["document_title"] or item["document_filename"],
                "| page",
                item["page_number"] or item["pdf_page_number"],
                "| region",
                item["region_id"],
            )
            print("Content:")
            print(item["content"] or "[No content stored in payload]")

        if not output:
            print("No matches.")

        return output
    finally:
        client.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Search RAG V2 native text, OCR, and visual evidence."
    )
    parser.add_argument("question", help="Question to retrieve evidence for")
    parser.add_argument(
        "--limit",
        type=int,
        default=8,
        help="Maximum results to return (1-50; default: 8)",
    )
    parser.add_argument(
        "--document-id",
        help="Restrict retrieval to one document ID",
    )
    parser.add_argument(
        "--evidence-type",
        choices=["native_text", "ocr_text", "visual_description", "visual_ocr_text"],
        help="Restrict retrieval to one evidence type",
    )

    args = parser.parse_args()
    run(
        question=args.question,
        limit=args.limit,
        document_id=args.document_id,
        evidence_type=args.evidence_type,
    )


if __name__ == "__main__":
    main()
