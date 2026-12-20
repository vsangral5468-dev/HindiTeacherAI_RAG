from __future__ import annotations

import argparse
import hashlib
import re
from typing import Any

from src.rag_v2 import config
from src.rag_v2.postgres_store import connect, content_sha256, upsert_chunk

CORPUS_VERSION = config.CORPUS_VERSION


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


def _normalise_language_code(value: Any) -> str:
    raw = str(value or "und").strip().replace("_", "-").lower()
    names = {
        "hindi": "hi", "english": "en", "sanskrit": "sa", "urdu": "ur",
        "bengali": "bn", "tamil": "ta", "telugu": "te", "marathi": "mr",
        "gujarati": "gu", "punjabi": "pa", "kannada": "kn",
        "malayalam": "ml", "odia": "or", "oriya": "or", "assamese": "as",
    }
    raw = names.get(raw, raw)
    return raw if re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9]{2,8})*", raw) else "und"


def build_plan(
    rows: list[tuple],
    max_chars: int,
    existing_indexes: dict[tuple[str, str], int] | None = None,
) -> list[dict[str, Any]]:
    """Build chunks while retaining assigned indexes for unchanged stable keys.

    New keys receive monotonically increasing per-document indexes. This avoids
    re-numbering existing rows when evidence is added or changed, which would
    violate UNIQUE(document_id, chunk_index, corpus_version).
    """
    if max_chars < 200:
        raise ValueError("max_chars must be at least 200.")
    existing_indexes = existing_indexes or {}
    next_chunk_index: dict[str, int] = {}
    for (document_id, _stable_key), chunk_index in existing_indexes.items():
        next_chunk_index[document_id] = max(
            next_chunk_index.get(document_id, 0), int(chunk_index) + 1
        )

    plan: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    used_indexes: set[tuple[str, int]] = set()
    for row in rows:
        evidence_id, doc_id, page_id, kind, text, page_number, verification = row[:7]
        language_code = _normalise_language_code(row[7] if len(row) > 7 else "und")
        document_id = str(doc_id)
        for part_index, chunk_text in enumerate(split_text(text or "", max_chars)):
            stable_key = make_key(document_id, str(evidence_id), part_index, chunk_text)
            if stable_key in seen_keys:
                raise RuntimeError(f"Duplicate planned stable_chunk_key: {stable_key}")
            seen_keys.add(stable_key)
            existing_key = (document_id, stable_key)
            if existing_key in existing_indexes:
                chunk_index = int(existing_indexes[existing_key])
            else:
                chunk_index = next_chunk_index.get(document_id, 0)
                next_chunk_index[document_id] = chunk_index + 1
            index_key = (document_id, chunk_index)
            if index_key in used_indexes:
                raise RuntimeError(
                    f"Duplicate chunk_index {chunk_index} planned for document {document_id}"
                )
            used_indexes.add(index_key)
            plan.append({
                "stable_chunk_key": stable_key, "document_id": document_id,
                "page_id": str(page_id) if page_id else None,
                "evidence_id": str(evidence_id), "chunk_index": chunk_index,
                "part_index": part_index, "evidence_type": kind, "language_code": language_code,
                "chunk_text": chunk_text, "chunk_sha256": content_sha256(chunk_text),
                "qdrant_point_id": None, "corpus_version": CORPUS_VERSION,
                "indexing_status": "pending", "source_page_number": page_number,
                "verification_status": verification,
            })
    return plan


def _stale_update_params(
    document_id: str | None, stable_keys: list[str]
) -> tuple[Any, ...]:
    # Placeholder order follows SQL: corpus, corpus, key array, document ID, stable key.
    if document_id:
        return (CORPUS_VERSION, CORPUS_VERSION, stable_keys, document_id, document_id)
    return (CORPUS_VERSION, CORPUS_VERSION, stable_keys)


def build(document_id: str | None, max_chars: int, apply: bool) -> dict[str, Any]:
    if max_chars < 200:
        raise ValueError("max_chars must be at least 200.")

    conn = connect()
    try:
        document_filter = (
            "WHERE (e.document_id::text = %s OR d.stable_key = %s)"
            if document_id else ""
        )
        params = (document_id, document_id) if document_id else ()

        existing_filter = (
            "AND (c.document_id::text = %s OR d.stable_key = %s)"
            if document_id else ""
        )
        existing_params = (
            (CORPUS_VERSION, document_id, document_id)
            if document_id else (CORPUS_VERSION,)
        )

        stale_filter = (
            """AND c.document_id IN (
                   SELECT document_id FROM htdoc.documents
                   WHERE document_id::text = %s OR stable_key = %s
               )"""
            if document_id else ""
        )

        plan: list[dict[str, Any]] = []
        stale_count = 0

        # All reads and writes share one outer transaction. This avoids the
        # implicit-transaction/savepoint rollback that affected the earlier
        # Step 22B importer.
        with conn.transaction():
            rows = conn.execute(f"""
                SELECT e.evidence_id, e.document_id, e.page_id, e.evidence_type,
                       e.evidence_text, COALESCE(p.page_number, e.page_number),
                       e.verification_status,
                       COALESCE(
                           NULLIF(p.text_language, 'und'),
                           NULLIF(d.language_code, 'und'),
                           NULLIF(d.language_codes[1], 'und'),
                           NULLIF(e.provenance->>'language_code', 'und'),
                           'und'
                       ) AS language_code
                FROM htdoc.evidence_records e
                JOIN htdoc.documents d ON d.document_id = e.document_id
                LEFT JOIN htdoc.document_pages p ON p.page_id = e.page_id
                {document_filter}
                ORDER BY e.document_id, COALESCE(p.page_number, e.page_number, 0), e.evidence_id
            """, params).fetchall()

            existing_rows = conn.execute(f"""
                SELECT c.document_id, c.stable_chunk_key, c.chunk_index
                FROM htrag.rag_chunks c
                JOIN htdoc.documents d ON d.document_id = c.document_id
                WHERE c.corpus_version = %s {existing_filter}
            """, existing_params).fetchall()
            existing_indexes = {
                (str(doc_id), str(stable_key)): int(chunk_index)
                for doc_id, stable_key, chunk_index in existing_rows
            }
            plan = build_plan(rows, max_chars, existing_indexes)
            stable_keys = [record["stable_chunk_key"] for record in plan]

            if apply:
                for record in plan:
                    upsert_chunk(conn, record)

                stale_params = _stale_update_params(document_id, stable_keys)
                cursor = conn.execute(f"""
                    UPDATE htrag.rag_chunks c
                    SET indexing_status = 'stale', updated_at = now()
                    WHERE c.indexing_status <> 'deleted'
                      AND (
                          c.corpus_version <> %s
                          OR (
                              c.corpus_version = %s
                              AND NOT (c.stable_chunk_key = ANY(%s))
                          )
                      )
                      {stale_filter}
                """, stale_params)
                stale_count = cursor.rowcount

        # The transaction has committed. Independently verify every planned
        # stable key and its core linkage/content before reporting persistence.
        verified_keys: set[str] = set()
        if apply and plan:
            expected_by_key = {r["stable_chunk_key"]: r for r in plan}
            verified_rows = conn.execute("""
                SELECT stable_chunk_key, document_id::text, evidence_id::text,
                       chunk_sha256, indexing_status, corpus_version
                FROM htrag.rag_chunks
                WHERE stable_chunk_key = ANY(%s)
            """, (list(expected_by_key),)).fetchall()

            for key, actual_document_id, actual_evidence_id, digest, status, corpus in verified_rows:
                expected = expected_by_key.get(str(key))
                if expected is None:
                    raise RuntimeError(f"Unexpected chunk returned during verification: {key}")
                if (
                    str(actual_document_id) != expected["document_id"]
                    or str(actual_evidence_id) != expected["evidence_id"]
                    or str(digest).strip() != expected["chunk_sha256"]
                    or corpus != CORPUS_VERSION
                    or status not in {"pending", "indexed"}
                ):
                    raise RuntimeError(
                        f"Post-commit chunk verification mismatch for stable key {key}."
                    )
                verified_keys.add(str(key))

            if verified_keys != set(expected_by_key):
                missing = sorted(set(expected_by_key) - verified_keys)
                raise RuntimeError(
                    f"Post-commit verification failed: {len(missing)} planned chunks are missing."
                )

        return {
            "status": "APPLIED" if apply else "DRY_RUN",
            "document_filter": document_id,
            "evidence_records": len(rows),
            "chunks_planned": len(plan),
            "chunks_upserted": len(plan) if apply else 0,
            "chunks_persisted": len(verified_keys),
            "verified_chunks": len(verified_keys),
            "post_commit_verification": "passed" if apply else "not_run_dry_run",
            "stale_chunks_marked": stale_count,
            "corpus_version": CORPUS_VERSION,
            "qdrant_writes": False,
            "existing_chunk_indexes_preserved": True,
            "chunk_indexes_unique_per_document": len({
                (r["document_id"], r["chunk_index"]) for r in plan
            }) == len(plan),
            "verification_statuses": sorted({r["verification_status"] for r in plan}),
            "language_codes": sorted({r["language_code"] for r in plan}),
        }
    finally:
        conn.close()

def main() -> None:
    ap = argparse.ArgumentParser(description="Build deterministic PostgreSQL chunks from evidence records.")
    ap.add_argument("--document-id")
    ap.add_argument("--max-chars", type=int, default=1400)
    ap.add_argument("--apply", action="store_true", help="Persist planned chunks to PostgreSQL.")
    args = ap.parse_args()
    import json
    result = build(args.document_id, args.max_chars, args.apply)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
