from __future__ import annotations

import argparse
import hashlib
import re
from typing import Any

from src.rag_v2.postgres_store import connect, content_sha256, upsert_chunk

CORPUS_VERSION = "rag-v2.1-hybrid-pilot"


def split_text(text: str, max_chars: int) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if max_chars < 200:
        raise ValueError("max_chars must be at least 200.")
    parts = [x.strip() for x in re.split(r"(?<=[.!?।॥])\s+|\n+", text) if x.strip()]
    chunks: list[str] = []
    current = ""
    for part in parts or [text]:
        while len(part) > max_chars:
            cut = part.rfind(" ", 0, max_chars + 1)
            if cut < max_chars // 2:
                cut = max_chars
            head, part = part[:cut].strip(), part[cut:].strip()
            if head:
                if current:
                    chunks.append(current)
                    current = ""
                chunks.append(head)
        if not part:
            continue
        candidate = f"{current} {part}".strip()
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                chunks.append(current)
            current = part
    if current:
        chunks.append(current)
    return chunks


def make_key(document_id: str, evidence_id: str, part_index: int, text: str) -> str:
    raw = "|".join((document_id, evidence_id, str(part_index), content_sha256(text), CORPUS_VERSION))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_plan(rows: list[tuple], max_chars: int) -> list[dict[str, Any]]:
    """Create deterministic chunk rows with a document-wide unique chunk_index.

    part_index is local to one evidence record and participates in stable identity.
    chunk_index is unique within a document/corpus version to satisfy the database
    UNIQUE(document_id, chunk_index, corpus_version) constraint.
    """
    if max_chars < 200:
        raise ValueError("max_chars must be at least 200.")
    plan: list[dict[str, Any]] = []
    next_chunk_index: dict[str, int] = {}
    for row in rows:
        evidence_id, doc_id, page_id, kind, text, page_number, verification = row
        document_id = str(doc_id)
        parts = split_text(text or "", max_chars)
        for part_index, chunk_text in enumerate(parts):
            chunk_index = next_chunk_index.get(document_id, 0)
            next_chunk_index[document_id] = chunk_index + 1
            stable_key = make_key(document_id, str(evidence_id), part_index, chunk_text)
            plan.append({
                "stable_chunk_key": stable_key, "document_id": document_id,
                "page_id": str(page_id) if page_id else None,
                "evidence_id": str(evidence_id), "chunk_index": chunk_index,
                "part_index": part_index, "evidence_type": kind, "language_code": "und",
                "chunk_text": chunk_text, "chunk_sha256": content_sha256(chunk_text),
                "qdrant_point_id": None, "corpus_version": CORPUS_VERSION,
                "indexing_status": "pending", "source_page_number": page_number,
                "verification_status": verification,
            })
    return plan


def build(document_id: str | None, max_chars: int, apply: bool) -> dict[str, Any]:
    if max_chars < 200:
        raise ValueError("max_chars must be at least 200.")
    conn = connect()
    try:
        where = "WHERE (e.document_id::text = %s OR d.stable_key = %s)" if document_id else ""
        params = (document_id, document_id) if document_id else ()
        rows = conn.execute(f"""
            SELECT e.evidence_id, e.document_id, e.page_id, e.evidence_type,
                   e.evidence_text, COALESCE(p.page_number, e.page_number),
                   e.verification_status
            FROM htdoc.evidence_records e
            JOIN htdoc.documents d ON d.document_id = e.document_id
            LEFT JOIN htdoc.document_pages p ON p.page_id = e.page_id
            {where}
            ORDER BY e.document_id, COALESCE(p.page_number, e.page_number, 0), e.evidence_id
        """, params).fetchall()
        plan = build_plan(rows, max_chars)
        if apply:
            with conn.transaction():
                for record in plan:
                    upsert_chunk(conn, record)
        return {
            "status": "APPLIED" if apply else "DRY_RUN",
            "document_filter": document_id,
            "evidence_records": len(rows),
            "chunks_planned": len(plan),
            "chunks_persisted": len(plan) if apply else 0,
            "corpus_version": CORPUS_VERSION,
            "qdrant_writes": False,
            "chunk_indexes_unique_per_document": len({
                (r["document_id"], r["chunk_index"]) for r in plan
            }) == len(plan),
            "verification_statuses": sorted({r["verification_status"] for r in plan}),
        }
    finally:
        conn.close()


def main() -> None:
    ap = argparse.ArgumentParser(description="Build deterministic PostgreSQL chunks from evidence records.")
    ap.add_argument("--document-id")
    ap.add_argument("--max-chars", type=int, default=1400)
    ap.add_argument("--apply", action="store_true", help="Persist planned chunks to PostgreSQL.")
    args = ap.parse_args()
    result = build(args.document_id, args.max_chars, args.apply)
    import json
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
