from __future__ import annotations

from typing import Any

from .postgres_store import connect


_ALLOWED_EVIDENCE_TYPES = {
    "native_text", "ocr_text", "visual_ocr_text",
    "visual_description", "manual_annotation", "external_reference",
}


def run_lexical(
    question: str,
    limit: int = 8,
    document_id: str | None = None,
    evidence_type: str | None = None,
) -> list[dict[str, Any]]:
    """PostgreSQL lexical retrieval over persisted chunks, with source provenance."""
    query = question.strip()
    if not query:
        raise ValueError("Question must not be empty.")
    if not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50.")
    if evidence_type and evidence_type not in _ALLOWED_EVIDENCE_TYPES:
        raise ValueError(f"Unsupported evidence_type: {evidence_type}")

    clauses = ["c.search_vector @@ websearch_to_tsquery('simple', %s)"]
    params: list[Any] = [query]
    if document_id:
        clauses.append("c.document_id = %s")
        params.append(document_id)
    if evidence_type:
        clauses.append("c.evidence_type = %s")
        params.append(evidence_type)
    params.append(limit)

    sql = f"""
        SELECT c.stable_chunk_key, c.chunk_id, c.document_id, c.page_id,
               c.evidence_id, c.chunk_index, c.evidence_type, c.language_code,
               c.chunk_text, c.corpus_version,
               d.title AS document_title, d.source_filename,
               COALESCE(p.page_number, e.page_number) AS page_number,
               e.field_path, e.source_model, e.confidence,
               e.verification_status, e.provenance,
               ts_rank_cd(c.search_vector,
                   websearch_to_tsquery('simple', %s)) AS lexical_score
        FROM htrag.rag_chunks c
        JOIN htdoc.documents d ON d.document_id = c.document_id
        LEFT JOIN htdoc.document_pages p ON p.page_id = c.page_id
        LEFT JOIN htdoc.evidence_records e ON e.evidence_id = c.evidence_id
        WHERE {" AND ".join(clauses)}
        ORDER BY lexical_score DESC, c.stable_chunk_key
        LIMIT %s
    """
    # First query parameter is used by ts_rank_cd; WHERE query follows.
    params = [query] + params
    conn = connect()
    try:
        rows = conn.execute(sql, params).fetchall()
        names = [column.name for column in conn.execute(
            "SELECT * FROM htrag.rag_chunks LIMIT 0"
        ).description]
        # Query rows are tuples under the default psycopg row factory.
        return [dict(zip(
            ["stable_chunk_key","chunk_id","document_id","page_id","evidence_id",
             "chunk_index","evidence_type","language_code","content","corpus_version",
             "document_title","document_filename","page_number","field_path",
             "source_model","confidence","verification_status","provenance","lexical_score"],
            row
        )) for row in rows]
    finally:
        conn.close()
