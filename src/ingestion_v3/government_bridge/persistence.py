"""Transactional PostgreSQL persistence for Phase 2E government manifests.

Dry-run is the default. No Qdrant operations are performed here.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any, Mapping

from .postgres_mapping import manifest_to_postgres_records

_NAMESPACE = uuid.UUID("b5a2a76b-cb36-4b5f-9f34-4dce13d84c17")


class PersistenceError(RuntimeError):
    """Raised when a mapped manifest cannot be persisted safely."""


def _stable_evidence_id(document_key: str, evidence: Mapping[str, Any]) -> uuid.UUID:
    existing = evidence.get("evidence_id")
    if existing:
        try:
            return uuid.UUID(str(existing))
        except (ValueError, TypeError, AttributeError) as exc:
            raise PersistenceError("evidence_id must be a UUID when supplied") from exc
    provenance = evidence.get("provenance") or {}
    identity = {
        "document_key": document_key,
        "unit_id": provenance.get("unit_id"),
        "text_sha256": provenance.get("text_sha256"),
        "page_number": evidence.get("page_number"),
        "field_path": evidence.get("field_path"),
    }
    if not identity["unit_id"]:
        raise PersistenceError("Evidence without evidence_id requires provenance.unit_id")
    payload = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return uuid.uuid5(_NAMESPACE, payload)


def _outbox_lock_key(document_id: uuid.UUID, source_sha256: str) -> int:
    digest = hashlib.sha256(f"document:{document_id}:{source_sha256}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def _enqueue_document_event_once(conn, store, document_id: uuid.UUID, source_sha256: str | None) -> tuple[int | None, bool]:
    """Deduplicate the same document-content event without a schema migration.

    A transaction-scoped advisory lock serializes concurrent attempts for the
    same document/content hash. The existing outbox columns entity_type,
    entity_id, operation and JSONB payload are used; no new column is assumed.
    """
    if not source_sha256:
        raise PersistenceError("source_sha256 is required for idempotent outbox events")
    lock_key = _outbox_lock_key(document_id, source_sha256)
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (lock_key,))
    event_payload = {"source_sha256": source_sha256, "event_key": f"document:{document_id}:{source_sha256}"}
    row = conn.execute(
        """SELECT outbox_id FROM htrag.indexing_outbox
           WHERE entity_type = %s AND entity_id = %s AND operation = %s
             AND payload @> %s::jsonb
           ORDER BY outbox_id LIMIT 1""",
        ("document", document_id, "upsert", json.dumps({"source_sha256": source_sha256})),
    ).fetchone()
    if row:
        return row[0], False
    return store.enqueue_indexing(conn, "document", document_id, "upsert", event_payload), True


def persist_manifest(
    conn,
    manifest: Mapping[str, Any],
    *,
    source_uri: str | None = None,
    dry_run: bool = True,
    store=None,
) -> dict[str, Any]:
    """Persist document, pages, evidence and outbox event atomically.

    The default is dry-run: it maps and validates records but never touches the
    connection. Set dry_run=False only after reviewing the returned plan.
    """
    mapped = manifest_to_postgres_records(manifest, source_uri=source_uri)
    doc = mapped["document"]
    evidence_ids = [str(_stable_evidence_id(doc["stable_key"], e)) for e in mapped["evidence"]]
    plan = {
        "stable_key": doc["stable_key"],
        "source_sha256": doc.get("source_sha256"),
        "document_records": 1,
        "page_records": len(mapped["pages"]),
        "evidence_records": len(mapped["evidence"]),
        "unpaged_evidence_records": mapped["summary"]["unpaged_evidence_records"],
        "evidence_ids": evidence_ids,
        "dry_run": bool(dry_run),
        "database_writes": False,
        "qdrant_writes": False,
    }
    if dry_run:
        return plan
    if store is None:
        from src.rag_v2 import postgres_store as store
    if conn is None or not hasattr(conn, "transaction"):
        raise PersistenceError("A psycopg connection with transaction() is required")
    if not doc.get("source_sha256"):
        raise PersistenceError("Document source_sha256 is required before persistence")

    with conn.transaction():
        document_id = store.upsert_document(conn, doc)
        page_ids: dict[int, uuid.UUID] = {}
        for page in mapped["pages"]:
            page_record = dict(page)
            page_record["document_id"] = document_id
            page_id = store.upsert_page(conn, page_record)
            number = int(page_record["page_number"])
            if number in page_ids and page_ids[number] != page_id:
                raise PersistenceError(f"Conflicting database page IDs for page {number}")
            page_ids[number] = page_id

        for index, evidence in enumerate(mapped["evidence"]):
            record = dict(evidence)
            record["document_id"] = document_id
            record["evidence_id"] = evidence_ids[index]
            number = record.get("page_number")
            if number is not None:
                if int(number) not in page_ids:
                    raise PersistenceError(f"Evidence refers to missing page {number}")
                record["page_id"] = page_ids[int(number)]
            else:
                record["page_id"] = None
            store.upsert_evidence(conn, record)

        outbox_id, outbox_created = _enqueue_document_event_once(
            conn, store, document_id, doc["source_sha256"]
        )

    plan.update({
        "document_id": str(document_id),
        "page_ids": {str(k): str(v) for k, v in page_ids.items()},
        "outbox_id": outbox_id,
        "outbox_created": outbox_created,
        "dry_run": False,
        "database_writes": True,
    })
    return plan
