-- Migration 002: chunk-level lexical retrieval for hybrid RAG.
-- Additive: does not alter migration 001 or delete existing rows/indexes.
BEGIN;

ALTER TABLE htrag.rag_chunks
    ADD COLUMN IF NOT EXISTS search_vector tsvector
    GENERATED ALWAYS AS (to_tsvector('simple', coalesce(chunk_text, ''))) STORED;

CREATE INDEX IF NOT EXISTS ix_rag_chunks_search_vector
    ON htrag.rag_chunks USING gin(search_vector);

CREATE INDEX IF NOT EXISTS ix_rag_chunks_evidence_type
    ON htrag.rag_chunks(evidence_type);

CREATE INDEX IF NOT EXISTS ix_rag_chunks_language
    ON htrag.rag_chunks(language_code);

INSERT INTO htdoc.schema_migrations(migration_id, description, checksum_sha256)
VALUES ('002_chunk_lexical_search',
        'Add chunk-level PostgreSQL full-text search for hybrid retrieval',
        'GENERATED_BY_APPLY_SCRIPT')
ON CONFLICT (migration_id) DO NOTHING;

COMMIT;
