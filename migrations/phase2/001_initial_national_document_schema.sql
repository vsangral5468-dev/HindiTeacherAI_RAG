-- HindiTeacherAI_RAG PostgreSQL foundation
-- Migration: 001_initial_national_document_schema
-- PostgreSQL 16+. Additive only. Does not modify existing databases.
-- Apply to the dedicated hindi_teacher_ai database only.

BEGIN;

CREATE SCHEMA IF NOT EXISTS htdoc;
CREATE SCHEMA IF NOT EXISTS htrag;

CREATE TABLE IF NOT EXISTS htdoc.schema_migrations (
    migration_id       text PRIMARY KEY,
    description        text NOT NULL,
    checksum_sha256    char(64) NOT NULL,
    applied_at         timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS htdoc.jurisdictions (
    jurisdiction_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    parent_id         uuid REFERENCES htdoc.jurisdictions(jurisdiction_id),
    jurisdiction_type text NOT NULL CHECK (jurisdiction_type IN
        ('country','state','union_territory','district','division','subdivision',
         'block','tehsil','municipality','panchayat','village','other')),
    code              text,
    name              text NOT NULL,
    name_local        jsonb NOT NULL DEFAULT '{}'::jsonb,
    country_code      char(2) NOT NULL DEFAULT 'IN',
    valid_from        date,
    valid_to          date,
    source_note       text,
    created_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (parent_id, jurisdiction_type, code, name),
    CHECK (valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from)
);

CREATE INDEX IF NOT EXISTS ix_jurisdictions_parent ON htdoc.jurisdictions(parent_id);
CREATE INDEX IF NOT EXISTS ix_jurisdictions_name ON htdoc.jurisdictions(name);

CREATE TABLE IF NOT EXISTS htdoc.organizations (
    organization_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    parent_id         uuid REFERENCES htdoc.organizations(organization_id),
    jurisdiction_id   uuid REFERENCES htdoc.jurisdictions(jurisdiction_id),
    organization_type text NOT NULL DEFAULT 'other',
    official_name     text NOT NULL,
    short_name        text,
    names_local       jsonb NOT NULL DEFAULT '{}'::jsonb,
    website           text,
    valid_from        date,
    valid_to          date,
    created_at        timestamptz NOT NULL DEFAULT now(),
    CHECK (valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from)
);
CREATE INDEX IF NOT EXISTS ix_organizations_parent ON htdoc.organizations(parent_id);
CREATE INDEX IF NOT EXISTS ix_organizations_jurisdiction ON htdoc.organizations(jurisdiction_id);
CREATE INDEX IF NOT EXISTS ix_organizations_name ON htdoc.organizations(official_name);

CREATE TABLE IF NOT EXISTS htdoc.documents (
    document_id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    stable_key           text NOT NULL UNIQUE,
    title                text NOT NULL,
    title_local          jsonb NOT NULL DEFAULT '{}'::jsonb,
    document_type        text NOT NULL DEFAULT 'unknown',
    language_code        text NOT NULL DEFAULT 'und',
    language_codes       text[] NOT NULL DEFAULT ARRAY['und']::text[],
    issuing_org_id       uuid REFERENCES htdoc.organizations(organization_id),
    jurisdiction_id      uuid REFERENCES htdoc.jurisdictions(jurisdiction_id),
    issuing_office       text,
    subject              text,
    abstract_text        text,
    source_uri           text,
    source_filename      text,
    source_sha256        char(64),
    mime_type            text,
    page_count           integer CHECK (page_count IS NULL OR page_count >= 0),
    publication_status   text NOT NULL DEFAULT 'unknown'
                         CHECK (publication_status IN ('unknown','draft','issued','withdrawn','superseded','archived')),
    effective_status     text NOT NULL DEFAULT 'unknown'
                         CHECK (effective_status IN ('unknown','not_yet_effective','effective','expired','repealed')),
    metadata             jsonb NOT NULL DEFAULT '{}'::jsonb,
    search_text          text NOT NULL DEFAULT '',
    search_vector        tsvector NOT NULL DEFAULT ''::tsvector,
    created_at           timestamptz NOT NULL DEFAULT now(),
    updated_at           timestamptz NOT NULL DEFAULT now(),
    CHECK (source_sha256 IS NULL OR source_sha256 ~ '^[0-9a-fA-F]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_documents_issuing_org ON htdoc.documents(issuing_org_id);
CREATE INDEX IF NOT EXISTS ix_documents_jurisdiction ON htdoc.documents(jurisdiction_id);
CREATE INDEX IF NOT EXISTS ix_documents_type ON htdoc.documents(document_type);
CREATE INDEX IF NOT EXISTS ix_documents_language ON htdoc.documents(language_code);
CREATE INDEX IF NOT EXISTS ix_documents_created ON htdoc.documents(created_at);
CREATE INDEX IF NOT EXISTS ix_documents_metadata_gin ON htdoc.documents USING gin(metadata);
CREATE INDEX IF NOT EXISTS ix_documents_search_vector ON htdoc.documents USING gin(search_vector);
CREATE INDEX IF NOT EXISTS ix_documents_source_sha ON htdoc.documents(source_sha256);

CREATE OR REPLACE FUNCTION htdoc.documents_search_vector_update()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.search_vector :=
        to_tsvector('simple',
            coalesce(NEW.title, '') || ' ' ||
            coalesce(NEW.subject, '') || ' ' ||
            coalesce(NEW.abstract_text, '') || ' ' ||
            coalesce(NEW.search_text, ''));
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_documents_search_vector ON htdoc.documents;
CREATE TRIGGER trg_documents_search_vector
BEFORE INSERT OR UPDATE OF title, subject, abstract_text, search_text
ON htdoc.documents
FOR EACH ROW EXECUTE FUNCTION htdoc.documents_search_vector_update();

CREATE TABLE IF NOT EXISTS htdoc.document_pages (
    page_id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id        uuid NOT NULL REFERENCES htdoc.documents(document_id) ON DELETE CASCADE,
    page_number        integer NOT NULL CHECK (page_number > 0),
    page_label         text,
    native_text        text,
    extracted_text     text,
    text_language      text NOT NULL DEFAULT 'und',
    extraction_method  text NOT NULL DEFAULT 'unknown',
    page_sha256        char(64),
    page_metadata      jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at         timestamptz NOT NULL DEFAULT now(),
    UNIQUE(document_id, page_number)
);
CREATE INDEX IF NOT EXISTS ix_document_pages_doc ON htdoc.document_pages(document_id);

CREATE TABLE IF NOT EXISTS htdoc.evidence_records (
    evidence_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id        uuid NOT NULL REFERENCES htdoc.documents(document_id) ON DELETE CASCADE,
    page_id            uuid REFERENCES htdoc.document_pages(page_id) ON DELETE SET NULL,
    evidence_type      text NOT NULL CHECK (evidence_type IN
        ('native_text','ocr_text','visual_ocr_text','visual_description','manual_annotation','external_reference')),
    field_path         text,
    evidence_text      text NOT NULL,
    page_number        integer,
    bbox               jsonb,
    source_model       text,
    confidence         numeric(5,4) CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
    verification_status text NOT NULL DEFAULT 'unverified'
                        CHECK (verification_status IN ('unverified','machine_checked','human_verified','rejected')),
    provenance         jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_evidence_document ON htdoc.evidence_records(document_id);
CREATE INDEX IF NOT EXISTS ix_evidence_page ON htdoc.evidence_records(page_id);
CREATE INDEX IF NOT EXISTS ix_evidence_field ON htdoc.evidence_records(field_path);

CREATE TABLE IF NOT EXISTS htdoc.document_identifiers (
    identifier_id      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id        uuid NOT NULL REFERENCES htdoc.documents(document_id) ON DELETE CASCADE,
    identifier_type   text NOT NULL,
    identifier_value  text NOT NULL,
    normalized_value  text NOT NULL,
    issuing_authority text,
    evidence_id       uuid REFERENCES htdoc.evidence_records(evidence_id) ON DELETE SET NULL,
    created_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE(identifier_type, normalized_value, document_id)
);
CREATE INDEX IF NOT EXISTS ix_doc_identifiers_exact ON htdoc.document_identifiers(identifier_type, normalized_value);
CREATE INDEX IF NOT EXISTS ix_doc_identifiers_value ON htdoc.document_identifiers(normalized_value);

CREATE TABLE IF NOT EXISTS htdoc.document_dates (
    document_date_id  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id       uuid NOT NULL REFERENCES htdoc.documents(document_id) ON DELETE CASCADE,
    date_type         text NOT NULL,
    date_value        date,
    date_text         text,
    calendar_system   text NOT NULL DEFAULT 'gregorian',
    evidence_id       uuid REFERENCES htdoc.evidence_records(evidence_id) ON DELETE SET NULL,
    confidence        numeric(5,4) CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
    created_at        timestamptz NOT NULL DEFAULT now(),
    CHECK (date_value IS NOT NULL OR date_text IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS ix_document_dates_value ON htdoc.document_dates(date_type, date_value);
CREATE INDEX IF NOT EXISTS ix_document_dates_doc ON htdoc.document_dates(document_id);

CREATE TABLE IF NOT EXISTS htdoc.document_parties (
    party_id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id       uuid NOT NULL REFERENCES htdoc.documents(document_id) ON DELETE CASCADE,
    person_name       text NOT NULL,
    role              text NOT NULL DEFAULT 'unknown',
    designation       text,
    organization_id   uuid REFERENCES htdoc.organizations(organization_id),
    jurisdiction_id   uuid REFERENCES htdoc.jurisdictions(jurisdiction_id),
    evidence_id       uuid REFERENCES htdoc.evidence_records(evidence_id) ON DELETE SET NULL,
    party_metadata    jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS ix_document_parties_doc ON htdoc.document_parties(document_id);
CREATE INDEX IF NOT EXISTS ix_document_parties_name ON htdoc.document_parties(person_name);

CREATE TABLE IF NOT EXISTS htdoc.document_contacts (
    contact_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id       uuid NOT NULL REFERENCES htdoc.documents(document_id) ON DELETE CASCADE,
    contact_type      text NOT NULL CHECK (contact_type IN ('email','phone','fax','website','postal_address','other')),
    contact_value     text NOT NULL,
    normalized_value text,
    context_label     text,
    evidence_id       uuid REFERENCES htdoc.evidence_records(evidence_id) ON DELETE SET NULL,
    confidence        numeric(5,4) CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1)
);
CREATE INDEX IF NOT EXISTS ix_document_contacts_doc ON htdoc.document_contacts(document_id);
CREATE INDEX IF NOT EXISTS ix_document_contacts_value ON htdoc.document_contacts(normalized_value);

CREATE TABLE IF NOT EXISTS htdoc.document_relationships (
    relationship_id  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source_document_id uuid NOT NULL REFERENCES htdoc.documents(document_id) ON DELETE CASCADE,
    target_document_id uuid NOT NULL REFERENCES htdoc.documents(document_id) ON DELETE RESTRICT,
    relationship_type text NOT NULL CHECK (relationship_type IN
        ('supersedes','superseded_by','amends','amended_by','refers_to','implements',
         'repeals','repealed_by','clarifies','related_to','other')),
    evidence_id       uuid REFERENCES htdoc.evidence_records(evidence_id) ON DELETE SET NULL,
    notes             text,
    created_at        timestamptz NOT NULL DEFAULT now(),
    CHECK (source_document_id <> target_document_id),
    UNIQUE(source_document_id, target_document_id, relationship_type)
);
CREATE INDEX IF NOT EXISTS ix_doc_rel_source ON htdoc.document_relationships(source_document_id);
CREATE INDEX IF NOT EXISTS ix_doc_rel_target ON htdoc.document_relationships(target_document_id);

CREATE TABLE IF NOT EXISTS htrag.rag_chunks (
    chunk_id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    stable_chunk_key   text NOT NULL UNIQUE,
    document_id        uuid NOT NULL REFERENCES htdoc.documents(document_id) ON DELETE CASCADE,
    page_id            uuid REFERENCES htdoc.document_pages(page_id) ON DELETE SET NULL,
    evidence_id        uuid REFERENCES htdoc.evidence_records(evidence_id) ON DELETE SET NULL,
    chunk_index        integer NOT NULL CHECK (chunk_index >= 0),
    evidence_type      text NOT NULL,
    language_code      text NOT NULL DEFAULT 'und',
    chunk_text         text NOT NULL,
    chunk_sha256       char(64) NOT NULL,
    qdrant_point_id    uuid,
    corpus_version     text NOT NULL,
    indexing_status    text NOT NULL DEFAULT 'pending'
                       CHECK (indexing_status IN ('pending','indexed','failed','stale','deleted')),
    indexing_error     text,
    created_at         timestamptz NOT NULL DEFAULT now(),
    updated_at         timestamptz NOT NULL DEFAULT now(),
    UNIQUE(document_id, chunk_index, corpus_version)
);
CREATE INDEX IF NOT EXISTS ix_rag_chunks_doc ON htrag.rag_chunks(document_id);
CREATE INDEX IF NOT EXISTS ix_rag_chunks_status ON htrag.rag_chunks(indexing_status);
CREATE INDEX IF NOT EXISTS ix_rag_chunks_qdrant ON htrag.rag_chunks(qdrant_point_id);

CREATE TABLE IF NOT EXISTS htrag.indexing_outbox (
    outbox_id          bigserial PRIMARY KEY,
    entity_type        text NOT NULL,
    entity_id          uuid NOT NULL,
    operation          text NOT NULL CHECK (operation IN ('upsert','delete')),
    payload            jsonb NOT NULL DEFAULT '{}'::jsonb,
    status             text NOT NULL DEFAULT 'pending'
                       CHECK (status IN ('pending','processing','completed','failed')),
    attempts           integer NOT NULL DEFAULT 0,
    last_error         text,
    created_at         timestamptz NOT NULL DEFAULT now(),
    processed_at       timestamptz
);
CREATE INDEX IF NOT EXISTS ix_indexing_outbox_pending
    ON htrag.indexing_outbox(status, created_at) WHERE status IN ('pending','failed');

-- Optional fuzzy matching extension. The migration succeeds if unavailable.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'pg_trgm') THEN
        CREATE EXTENSION IF NOT EXISTS pg_trgm;
    END IF;
END $$;

INSERT INTO htdoc.schema_migrations(migration_id, description, checksum_sha256)
VALUES (
    '001_initial_national_document_schema',
    'Initial national multilingual government document schema',
    'GENERATED_BY_APPLY_SCRIPT'
)
ON CONFLICT (migration_id) DO NOTHING;

COMMIT;
