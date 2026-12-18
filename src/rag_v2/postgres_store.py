from __future__ import annotations

import hashlib
import json
import os
import uuid
from typing import Any, Mapping


_NAMESPACE = uuid.UUID("b5a2a76b-cb36-4b5f-9f34-4dce13d84c17")


def _uuid(value: str | uuid.UUID | None) -> uuid.UUID | None:
    if value is None or value == "":
        return None
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


def _required_text(record: Mapping[str, Any], key: str) -> str:
    value = record[key]
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} must be a non-empty string")
    return value.strip()


def _jsonb(value: dict[str, Any] | list[Any] | None):
    from psycopg.types.json import Jsonb

    if value is None:
        value = {}
    if not isinstance(value, (dict, list)):
        raise TypeError(f"Expected dict or list for JSONB, got {type(value).__name__}")
    return Jsonb(value)


def _stable_id(kind: str, *parts: Any) -> uuid.UUID:
    """Deterministic child-row UUID for safe retries when caller supplies no ID."""
    payload = json.dumps(
        [kind, *parts], ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    )
    return uuid.uuid5(_NAMESPACE, payload)


def connect():
    """Connect only to the dedicated HindiTeacherAI database."""
    import psycopg

    return psycopg.connect(
        host=os.environ.get("HINDI_TEACHER_PGHOST", "127.0.0.1"),
        port=int(os.environ.get("HINDI_TEACHER_PGPORT", "5432")),
        dbname=os.environ.get("HINDI_TEACHER_PGDATABASE", "hindi_teacher_ai"),
        user=os.environ.get("HINDI_TEACHER_PGUSER", "postgres"),
        password=os.environ.get("HINDI_TEACHER_PGPASSWORD") or os.environ.get("PGPASSWORD"),
        connect_timeout=10,
        application_name="HindiTeacherAI_RAG",
    )


def content_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def upsert_document(conn, record: dict[str, Any]) -> uuid.UUID:
    stable_key = _required_text(record, "stable_key")
    title = _required_text(record, "title")
    sql = """
    INSERT INTO htdoc.documents (
        stable_key, title, title_local, document_type, language_code,
        language_codes, issuing_org_id, jurisdiction_id, issuing_office,
        subject, abstract_text, source_uri, source_filename, source_sha256,
        mime_type, page_count, publication_status, effective_status,
        metadata, search_text
    ) VALUES (
        %(stable_key)s, %(title)s, %(title_local)s, %(document_type)s, %(language_code)s,
        %(language_codes)s, %(issuing_org_id)s, %(jurisdiction_id)s, %(issuing_office)s,
        %(subject)s, %(abstract_text)s, %(source_uri)s, %(source_filename)s, %(source_sha256)s,
        %(mime_type)s, %(page_count)s, %(publication_status)s, %(effective_status)s,
        %(metadata)s, %(search_text)s
    )
    ON CONFLICT (stable_key) DO UPDATE SET
        title = EXCLUDED.title, title_local = EXCLUDED.title_local,
        document_type = EXCLUDED.document_type, language_code = EXCLUDED.language_code,
        language_codes = EXCLUDED.language_codes, issuing_org_id = EXCLUDED.issuing_org_id,
        jurisdiction_id = EXCLUDED.jurisdiction_id, issuing_office = EXCLUDED.issuing_office,
        subject = EXCLUDED.subject, abstract_text = EXCLUDED.abstract_text,
        source_uri = EXCLUDED.source_uri, source_filename = EXCLUDED.source_filename,
        source_sha256 = EXCLUDED.source_sha256, mime_type = EXCLUDED.mime_type,
        page_count = EXCLUDED.page_count, publication_status = EXCLUDED.publication_status,
        effective_status = EXCLUDED.effective_status, metadata = EXCLUDED.metadata,
        search_text = EXCLUDED.search_text
    RETURNING document_id
    """
    params = {
        "stable_key": stable_key, "title": title,
        "title_local": _jsonb(record.get("title_local")),
        "document_type": record.get("document_type") or "unknown",
        "language_code": record.get("language_code") or "und",
        "language_codes": record.get("language_codes") or ["und"],
        "issuing_org_id": _uuid(record.get("issuing_org_id")),
        "jurisdiction_id": _uuid(record.get("jurisdiction_id")),
        "issuing_office": record.get("issuing_office"),
        "subject": record.get("subject"), "abstract_text": record.get("abstract_text"),
        "source_uri": record.get("source_uri"), "source_filename": record.get("source_filename"),
        "source_sha256": record.get("source_sha256"), "mime_type": record.get("mime_type"),
        "page_count": record.get("page_count"),
        "publication_status": record.get("publication_status") or "unknown",
        "effective_status": record.get("effective_status") or "unknown",
        "metadata": _jsonb(record.get("metadata")), "search_text": record.get("search_text") or "",
    }
    return conn.execute(sql, params).fetchone()[0]


def upsert_page(conn, record: dict[str, Any]) -> uuid.UUID:
    sql = """
    INSERT INTO htdoc.document_pages (
        document_id, page_number, page_label, native_text, extracted_text,
        text_language, extraction_method, page_sha256, page_metadata
    ) VALUES (
        %(document_id)s, %(page_number)s, %(page_label)s, %(native_text)s, %(extracted_text)s,
        %(text_language)s, %(extraction_method)s, %(page_sha256)s, %(page_metadata)s
    )
    ON CONFLICT (document_id, page_number) DO UPDATE SET
        page_label = EXCLUDED.page_label, native_text = EXCLUDED.native_text,
        extracted_text = EXCLUDED.extracted_text, text_language = EXCLUDED.text_language,
        extraction_method = EXCLUDED.extraction_method, page_sha256 = EXCLUDED.page_sha256,
        page_metadata = EXCLUDED.page_metadata
    RETURNING page_id
    """
    row = conn.execute(sql, {
        "document_id": _uuid(record["document_id"]), "page_number": int(record["page_number"]),
        "page_label": record.get("page_label"), "native_text": record.get("native_text"),
        "extracted_text": record.get("extracted_text"),
        "text_language": record.get("text_language") or "und",
        "extraction_method": record.get("extraction_method") or "unknown",
        "page_sha256": record.get("page_sha256"), "page_metadata": _jsonb(record.get("page_metadata")),
    }).fetchone()
    return row[0]


def upsert_evidence(conn, record: dict[str, Any]) -> uuid.UUID:
    evidence_id = _uuid(record.get("evidence_id")) or uuid.uuid4()
    sql = """
    INSERT INTO htdoc.evidence_records (
        evidence_id, document_id, page_id, evidence_type, field_path,
        evidence_text, page_number, bbox, source_model, confidence,
        verification_status, provenance
    ) VALUES (
        %(evidence_id)s, %(document_id)s, %(page_id)s, %(evidence_type)s, %(field_path)s,
        %(evidence_text)s, %(page_number)s, %(bbox)s, %(source_model)s, %(confidence)s,
        %(verification_status)s, %(provenance)s
    )
    ON CONFLICT (evidence_id) DO UPDATE SET
        document_id = EXCLUDED.document_id, page_id = EXCLUDED.page_id,
        evidence_type = EXCLUDED.evidence_type, field_path = EXCLUDED.field_path,
        evidence_text = EXCLUDED.evidence_text, page_number = EXCLUDED.page_number,
        bbox = EXCLUDED.bbox, source_model = EXCLUDED.source_model,
        confidence = EXCLUDED.confidence, verification_status = EXCLUDED.verification_status,
        provenance = EXCLUDED.provenance
    RETURNING evidence_id
    """
    return conn.execute(sql, {
        "evidence_id": evidence_id, "document_id": _uuid(record["document_id"]),
        "page_id": _uuid(record.get("page_id")), "evidence_type": _required_text(record, "evidence_type"),
        "field_path": record.get("field_path"), "evidence_text": _required_text(record, "evidence_text"),
        "page_number": record.get("page_number"),
        "bbox": _jsonb(record.get("bbox")) if record.get("bbox") is not None else None,
        "source_model": record.get("source_model"), "confidence": record.get("confidence"),
        "verification_status": record.get("verification_status") or "unverified",
        "provenance": _jsonb(record.get("provenance")),
    }).fetchone()[0]


def upsert_chunk(conn, record: dict[str, Any]) -> uuid.UUID:
    chunk_text = _required_text(record, "chunk_text")
    digest = record.get("chunk_sha256") or content_sha256(chunk_text)
    sql = """
    INSERT INTO htrag.rag_chunks (
        stable_chunk_key, document_id, page_id, evidence_id, chunk_index,
        evidence_type, language_code, chunk_text, chunk_sha256,
        qdrant_point_id, corpus_version, indexing_status
    ) VALUES (
        %(stable_chunk_key)s, %(document_id)s, %(page_id)s, %(evidence_id)s, %(chunk_index)s,
        %(evidence_type)s, %(language_code)s, %(chunk_text)s, %(chunk_sha256)s,
        %(qdrant_point_id)s, %(corpus_version)s, %(indexing_status)s
    )
    ON CONFLICT (stable_chunk_key) DO UPDATE SET
        document_id = EXCLUDED.document_id, page_id = EXCLUDED.page_id,
        evidence_id = EXCLUDED.evidence_id, chunk_index = EXCLUDED.chunk_index,
        evidence_type = EXCLUDED.evidence_type, language_code = EXCLUDED.language_code,
        chunk_text = EXCLUDED.chunk_text, chunk_sha256 = EXCLUDED.chunk_sha256,
        qdrant_point_id = CASE
            WHEN htrag.rag_chunks.chunk_sha256 = EXCLUDED.chunk_sha256
             AND htrag.rag_chunks.indexing_status = 'indexed'
            THEN htrag.rag_chunks.qdrant_point_id
            ELSE EXCLUDED.qdrant_point_id
        END,
        corpus_version = EXCLUDED.corpus_version,
        indexing_status = CASE
            WHEN htrag.rag_chunks.chunk_sha256 = EXCLUDED.chunk_sha256
             AND htrag.rag_chunks.indexing_status = 'indexed'
            THEN 'indexed'
            ELSE EXCLUDED.indexing_status
        END,
        indexing_error = NULL, updated_at = now()
    RETURNING chunk_id
    """
    return conn.execute(sql, {
        "stable_chunk_key": _required_text(record, "stable_chunk_key"),
        "document_id": _uuid(record["document_id"]), "page_id": _uuid(record.get("page_id")),
        "evidence_id": _uuid(record.get("evidence_id")), "chunk_index": int(record["chunk_index"]),
        "evidence_type": _required_text(record, "evidence_type"),
        "language_code": record.get("language_code") or "und", "chunk_text": chunk_text,
        "chunk_sha256": digest, "qdrant_point_id": _uuid(record.get("qdrant_point_id")),
        "corpus_version": _required_text(record, "corpus_version"),
        "indexing_status": record.get("indexing_status") or "pending",
    }).fetchone()[0]


def upsert_contact(conn, record: dict[str, Any]) -> uuid.UUID:
    document_id = _uuid(record["document_id"])
    contact_type = _required_text(record, "contact_type")
    contact_value = _required_text(record, "contact_value")
    normalized = record.get("normalized_value")
    evidence_id = _uuid(record.get("evidence_id"))
    contact_id = _uuid(record.get("contact_id")) or _stable_id(
        "contact", document_id, contact_type, normalized or contact_value,
        record.get("context_label"), evidence_id
    )
    sql = """
    INSERT INTO htdoc.document_contacts (
        contact_id, document_id, contact_type, contact_value, normalized_value,
        context_label, evidence_id, confidence
    ) VALUES (
        %(contact_id)s, %(document_id)s, %(contact_type)s, %(contact_value)s, %(normalized_value)s,
        %(context_label)s, %(evidence_id)s, %(confidence)s
    )
    ON CONFLICT (contact_id) DO UPDATE SET
        document_id = EXCLUDED.document_id, contact_type = EXCLUDED.contact_type,
        contact_value = EXCLUDED.contact_value, normalized_value = EXCLUDED.normalized_value,
        context_label = EXCLUDED.context_label, evidence_id = EXCLUDED.evidence_id,
        confidence = EXCLUDED.confidence
    RETURNING contact_id
    """
    return conn.execute(sql, {
        "contact_id": contact_id, "document_id": document_id, "contact_type": contact_type,
        "contact_value": contact_value, "normalized_value": normalized,
        "context_label": record.get("context_label"), "evidence_id": evidence_id,
        "confidence": record.get("confidence"),
    }).fetchone()[0]


def upsert_date(conn, record: dict[str, Any]) -> uuid.UUID:
    document_id = _uuid(record["document_id"])
    date_type = _required_text(record, "date_type")
    date_value = record.get("date_value")
    date_text = record.get("date_text")
    if date_value is None and not (isinstance(date_text, str) and date_text.strip()):
        raise ValueError("At least one of date_value or date_text is required")
    evidence_id = _uuid(record.get("evidence_id"))
    calendar_system = record.get("calendar_system") or "gregorian"
    date_id = _uuid(record.get("document_date_id")) or _stable_id(
        "date", document_id, date_type, date_value, date_text, calendar_system, evidence_id
    )
    sql = """
    INSERT INTO htdoc.document_dates (
        document_date_id, document_id, date_type, date_value, date_text,
        calendar_system, evidence_id, confidence
    ) VALUES (
        %(document_date_id)s, %(document_id)s, %(date_type)s, %(date_value)s,
        %(date_text)s, %(calendar_system)s, %(evidence_id)s, %(confidence)s
    )
    ON CONFLICT (document_date_id) DO UPDATE SET
        document_id = EXCLUDED.document_id, date_type = EXCLUDED.date_type,
        date_value = EXCLUDED.date_value, date_text = EXCLUDED.date_text,
        calendar_system = EXCLUDED.calendar_system, evidence_id = EXCLUDED.evidence_id,
        confidence = EXCLUDED.confidence
    RETURNING document_date_id
    """
    return conn.execute(sql, {
        "document_date_id": date_id, "document_id": document_id, "date_type": date_type,
        "date_value": date_value, "date_text": date_text, "calendar_system": calendar_system,
        "evidence_id": evidence_id, "confidence": record.get("confidence"),
    }).fetchone()[0]


def upsert_identifier(conn, record: dict[str, Any]) -> uuid.UUID:
    sql = """
    INSERT INTO htdoc.document_identifiers (
        document_id, identifier_type, identifier_value, normalized_value,
        issuing_authority, evidence_id
    ) VALUES (
        %(document_id)s, %(identifier_type)s, %(identifier_value)s, %(normalized_value)s,
        %(issuing_authority)s, %(evidence_id)s
    )
    ON CONFLICT (identifier_type, normalized_value, document_id) DO UPDATE SET
        identifier_value = EXCLUDED.identifier_value,
        issuing_authority = EXCLUDED.issuing_authority, evidence_id = EXCLUDED.evidence_id
    RETURNING identifier_id
    """
    return conn.execute(sql, {
        "document_id": _uuid(record["document_id"]),
        "identifier_type": _required_text(record, "identifier_type"),
        "identifier_value": _required_text(record, "identifier_value"),
        "normalized_value": _required_text(record, "normalized_value"),
        "issuing_authority": record.get("issuing_authority"),
        "evidence_id": _uuid(record.get("evidence_id")),
    }).fetchone()[0]


def upsert_party(conn, record: dict[str, Any]) -> uuid.UUID:
    document_id = _uuid(record["document_id"])
    person_name = _required_text(record, "person_name")
    role = record.get("role") or "unknown"
    organization_id = _uuid(record.get("organization_id"))
    jurisdiction_id = _uuid(record.get("jurisdiction_id"))
    evidence_id = _uuid(record.get("evidence_id"))
    designation = record.get("designation")
    party_id = _uuid(record.get("party_id")) or _stable_id(
        "party", document_id, person_name, role, designation,
        organization_id, jurisdiction_id, evidence_id
    )
    sql = """
    INSERT INTO htdoc.document_parties (
        party_id, document_id, person_name, role, designation,
        organization_id, jurisdiction_id, evidence_id, party_metadata
    ) VALUES (
        %(party_id)s, %(document_id)s, %(person_name)s, %(role)s, %(designation)s,
        %(organization_id)s, %(jurisdiction_id)s, %(evidence_id)s, %(party_metadata)s
    )
    ON CONFLICT (party_id) DO UPDATE SET
        document_id = EXCLUDED.document_id, person_name = EXCLUDED.person_name,
        role = EXCLUDED.role, designation = EXCLUDED.designation,
        organization_id = EXCLUDED.organization_id, jurisdiction_id = EXCLUDED.jurisdiction_id,
        evidence_id = EXCLUDED.evidence_id, party_metadata = EXCLUDED.party_metadata
    RETURNING party_id
    """
    return conn.execute(sql, {
        "party_id": party_id, "document_id": document_id, "person_name": person_name,
        "role": role, "designation": designation, "organization_id": organization_id,
        "jurisdiction_id": jurisdiction_id, "evidence_id": evidence_id,
        "party_metadata": _jsonb(record.get("party_metadata")),
    }).fetchone()[0]


def upsert_relationship(conn, record: dict[str, Any]) -> uuid.UUID:
    source_id = _uuid(record["source_document_id"])
    target_id = _uuid(record["target_document_id"])
    if source_id == target_id:
        raise ValueError("A document cannot have a relationship to itself")
    sql = """
    INSERT INTO htdoc.document_relationships (
        source_document_id, target_document_id, relationship_type, evidence_id, notes
    ) VALUES (
        %(source_document_id)s, %(target_document_id)s, %(relationship_type)s,
        %(evidence_id)s, %(notes)s
    )
    ON CONFLICT (source_document_id, target_document_id, relationship_type) DO UPDATE SET
        evidence_id = EXCLUDED.evidence_id, notes = EXCLUDED.notes
    RETURNING relationship_id
    """
    return conn.execute(sql, {
        "source_document_id": source_id, "target_document_id": target_id,
        "relationship_type": _required_text(record, "relationship_type"),
        "evidence_id": _uuid(record.get("evidence_id")), "notes": record.get("notes"),
    }).fetchone()[0]


def upsert_organization(conn, record: dict[str, Any]) -> uuid.UUID:
    official_name = _required_text(record, "official_name")
    parent_id = _uuid(record.get("parent_id"))
    jurisdiction_id = _uuid(record.get("jurisdiction_id"))
    organization_type = record.get("organization_type") or "other"
    organization_id = _uuid(record.get("organization_id")) or _stable_id(
        "organization", parent_id, jurisdiction_id, organization_type, official_name
    )
    sql = """
    INSERT INTO htdoc.organizations (
        organization_id, parent_id, jurisdiction_id, organization_type,
        official_name, short_name, names_local, website, valid_from, valid_to
    ) VALUES (
        %(organization_id)s, %(parent_id)s, %(jurisdiction_id)s, %(organization_type)s,
        %(official_name)s, %(short_name)s, %(names_local)s, %(website)s, %(valid_from)s, %(valid_to)s
    )
    ON CONFLICT (organization_id) DO UPDATE SET
        parent_id = EXCLUDED.parent_id, jurisdiction_id = EXCLUDED.jurisdiction_id,
        organization_type = EXCLUDED.organization_type, official_name = EXCLUDED.official_name,
        short_name = EXCLUDED.short_name, names_local = EXCLUDED.names_local,
        website = EXCLUDED.website, valid_from = EXCLUDED.valid_from, valid_to = EXCLUDED.valid_to
    RETURNING organization_id
    """
    return conn.execute(sql, {
        "organization_id": organization_id, "parent_id": parent_id,
        "jurisdiction_id": jurisdiction_id, "organization_type": organization_type,
        "official_name": official_name, "short_name": record.get("short_name"),
        "names_local": _jsonb(record.get("names_local")), "website": record.get("website"),
        "valid_from": record.get("valid_from"), "valid_to": record.get("valid_to"),
    }).fetchone()[0]


def upsert_jurisdiction(conn, record: dict[str, Any]) -> uuid.UUID:
    name = _required_text(record, "name")
    parent_id = _uuid(record.get("parent_id"))
    jurisdiction_type = _required_text(record, "jurisdiction_type")
    code = record.get("code")
    jurisdiction_id = _uuid(record.get("jurisdiction_id")) or _stable_id(
        "jurisdiction", parent_id, jurisdiction_type, code, name
    )
    sql = """
    INSERT INTO htdoc.jurisdictions (
        jurisdiction_id, parent_id, jurisdiction_type, code, name, name_local,
        country_code, valid_from, valid_to, source_note
    ) VALUES (
        %(jurisdiction_id)s, %(parent_id)s, %(jurisdiction_type)s, %(code)s, %(name)s,
        %(name_local)s, %(country_code)s, %(valid_from)s, %(valid_to)s, %(source_note)s
    )
    ON CONFLICT (jurisdiction_id) DO UPDATE SET
        parent_id = EXCLUDED.parent_id, jurisdiction_type = EXCLUDED.jurisdiction_type,
        code = EXCLUDED.code, name = EXCLUDED.name, name_local = EXCLUDED.name_local,
        country_code = EXCLUDED.country_code, valid_from = EXCLUDED.valid_from,
        valid_to = EXCLUDED.valid_to, source_note = EXCLUDED.source_note
    RETURNING jurisdiction_id
    """
    return conn.execute(sql, {
        "jurisdiction_id": jurisdiction_id, "parent_id": parent_id,
        "jurisdiction_type": jurisdiction_type, "code": code, "name": name,
        "name_local": _jsonb(record.get("name_local")),
        "country_code": record.get("country_code") or "IN",
        "valid_from": record.get("valid_from"), "valid_to": record.get("valid_to"),
        "source_note": record.get("source_note"),
    }).fetchone()[0]


def enqueue_indexing(
    conn, entity_type: str, entity_id: str | uuid.UUID, operation: str = "upsert",
    payload: dict[str, Any] | list[Any] | None = None
) -> int:
    if not isinstance(entity_type, str) or not entity_type.strip():
        raise ValueError("entity_type must be a non-empty string")
    if operation not in {"upsert", "delete"}:
        raise ValueError("operation must be 'upsert' or 'delete'")
    sql = """
    INSERT INTO htrag.indexing_outbox (entity_type, entity_id, operation, payload)
    VALUES (%(entity_type)s, %(entity_id)s, %(operation)s, %(payload)s)
    RETURNING outbox_id
    """
    return conn.execute(sql, {
        "entity_type": entity_type.strip(), "entity_id": _uuid(entity_id),
        "operation": operation, "payload": _jsonb(payload),
    }).fetchone()[0]
