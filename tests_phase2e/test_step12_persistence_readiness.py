"""Phase 2E Step 12 persistence readiness tests.

These tests use the existing Step 9 dry-run manifest and in-memory fake
connection/store objects. They NEVER connect to PostgreSQL or Qdrant.

Run from the HindiTeacherAI_RAG project root:
  python -m unittest tests_phase2e.test_step12_persistence_readiness -v
"""
from __future__ import annotations

import json
import uuid
import unittest
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from src.ingestion_v3.government_bridge.postgres_mapping import manifest_to_postgres_records
from src.ingestion_v3.government_bridge.persistence import (
    PersistenceError,
    persist_manifest,
    _stable_evidence_id,
)
from src.rag_v2 import postgres_store


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORT = ROOT / "data" / "processed" / "phase2e_step9_ocr_report.json"


class Cursor:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class FakeConnection:
    """In-memory transaction boundary; does not implement or execute SQL."""

    def __init__(self, existing_outbox=None):
        self.existing_outbox = existing_outbox
        self.transaction_committed = False
        self.transaction_rolled_back = False
        self.transaction_entered = False
        self.statements = []

    @contextmanager
    def transaction(self):
        self.transaction_entered = True
        try:
            yield self
        except Exception:
            self.transaction_rolled_back = True
            raise
        else:
            self.transaction_committed = True

    def execute(self, sql, params=None):
        self.statements.append((sql, params))
        if "pg_advisory_xact_lock" in sql:
            return Cursor((None,))
        if "SELECT outbox_id FROM htrag.indexing_outbox" in sql:
            return Cursor(self.existing_outbox)
        raise AssertionError("Unexpected SQL in fake connection")


class FakeStore:
    def __init__(self, fail_on_evidence=False):
        self.document_id = uuid.UUID("10000000-0000-4000-8000-000000000001")
        self.page_ids = {}
        self.evidence_records = []
        self.outbox_calls = []
        self.fail_on_evidence = fail_on_evidence

    def upsert_document(self, conn, record):
        assert record["stable_key"] and record["title"]
        return self.document_id

    def upsert_page(self, conn, record):
        number = int(record["page_number"])
        page_id = uuid.uuid5(self.document_id, f"page:{number}")
        self.page_ids[number] = page_id
        return page_id

    def upsert_evidence(self, conn, record):
        if self.fail_on_evidence:
            raise RuntimeError("simulated evidence persistence failure")
        self.evidence_records.append(dict(record))
        return uuid.UUID(str(record["evidence_id"]))

    def enqueue_indexing(self, conn, entity_type, entity_id, operation, payload):
        self.outbox_calls.append((entity_type, entity_id, operation, payload))
        return 987


def load_manifest():
    if not DEFAULT_REPORT.is_file():
        raise FileNotFoundError(
            f"Step 9 report not found: {DEFAULT_REPORT}. "
            "Run from the project with data/processed/phase2e_step9_ocr_report.json present."
        )
    report = json.loads(DEFAULT_REPORT.read_text(encoding="utf-8"))
    if not isinstance(report.get("manifest"), dict):
        raise ValueError("Step 9 report has no manifest object")
    return report["manifest"]


class Step12PersistenceReadinessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = load_manifest()
        cls.mapped = manifest_to_postgres_records(cls.manifest)

    def test_dry_run_plan_never_touches_connection(self):
        # None is deliberate: any attempt to access a DB connection would fail.
        plan = persist_manifest(None, self.manifest, dry_run=True)
        self.assertTrue(plan["dry_run"])
        self.assertFalse(plan["database_writes"])
        self.assertFalse(plan["qdrant_writes"])
        self.assertEqual(plan["document_records"], 1)
        self.assertEqual(plan["page_records"], len(self.mapped["pages"]))
        self.assertEqual(plan["evidence_records"], len(self.mapped["evidence"]))

    def test_store_contract_required_fields_are_present(self):
        doc_required = {
            "stable_key", "title", "title_local", "document_type", "language_code",
            "language_codes", "issuing_org_id", "jurisdiction_id", "issuing_office",
            "subject", "abstract_text", "source_uri", "source_filename", "source_sha256",
            "mime_type", "page_count", "publication_status", "effective_status",
            "metadata", "search_text",
        }
        page_required = {
            "page_number", "page_label", "native_text", "extracted_text",
            "text_language", "extraction_method", "page_sha256", "page_metadata",
        }
        evidence_required = {
            "evidence_id", "page_id", "evidence_type", "field_path", "evidence_text",
            "page_number", "bbox", "source_model", "confidence",
            "verification_status", "provenance",
        }
        self.assertTrue(doc_required.issubset(self.mapped["document"]))
        for page in self.mapped["pages"]:
            self.assertTrue(page_required.issubset(page))
        for evidence in self.mapped["evidence"]:
            self.assertTrue(evidence_required.issubset(evidence))

        # Ensure the concrete store functions expected by the coordinator exist.
        for name in ("upsert_document", "upsert_page", "upsert_evidence", "enqueue_indexing"):
            self.assertTrue(callable(getattr(postgres_store, name)))

    def test_evidence_ids_are_valid_and_stable_across_replays(self):
        first = persist_manifest(None, self.manifest, dry_run=True)
        second = persist_manifest(None, self.manifest, dry_run=True)
        self.assertEqual(first["evidence_ids"], second["evidence_ids"])
        for evidence_id in first["evidence_ids"]:
            uuid.UUID(evidence_id)

    def test_fake_transaction_resolves_page_ids_and_links_evidence(self):
        conn = FakeConnection()
        store = FakeStore()
        result = persist_manifest(conn, self.manifest, dry_run=False, store=store)

        self.assertTrue(conn.transaction_entered)
        self.assertTrue(conn.transaction_committed)
        self.assertFalse(conn.transaction_rolled_back)
        self.assertEqual(len(store.evidence_records), len(self.mapped["evidence"]))
        self.assertEqual(len(store.page_ids), len(self.mapped["pages"]))
        for evidence in store.evidence_records:
            page_number = evidence["page_number"]
            if page_number is not None:
                self.assertEqual(evidence["page_id"], store.page_ids[int(page_number)])
        self.assertTrue(result["database_writes"])
        self.assertFalse(result["qdrant_writes"])
        self.assertTrue(result["outbox_created"])
        self.assertEqual(len(store.outbox_calls), 1)

    def test_existing_outbox_event_is_not_enqueued_twice(self):
        conn = FakeConnection(existing_outbox=(456,))
        store = FakeStore()
        result = persist_manifest(conn, self.manifest, dry_run=False, store=store)
        self.assertEqual(result["outbox_id"], 456)
        self.assertFalse(result["outbox_created"])
        self.assertEqual(store.outbox_calls, [])

    def test_simulated_failure_rolls_back_transaction(self):
        conn = FakeConnection()
        store = FakeStore(fail_on_evidence=True)
        with self.assertRaisesRegex(RuntimeError, "simulated evidence"):
            persist_manifest(conn, self.manifest, dry_run=False, store=store)
        self.assertTrue(conn.transaction_entered)
        self.assertTrue(conn.transaction_rolled_back)
        self.assertFalse(conn.transaction_committed)
        self.assertEqual(store.outbox_calls, [])

    def test_low_confidence_ocr_is_preserved_as_unverified(self):
        evidence = self.mapped["evidence"]
        low = [x for x in evidence if x.get("confidence") is not None and x["confidence"] < 0.70]
        self.assertEqual(len(low), 8)
        self.assertEqual(len([x for x in evidence if x["verification_status"] == "unverified"]), 19)

    def test_bbox_and_search_text_survive_into_persistence_plan_inputs(self):
        self.assertEqual(sum(x.get("bbox") is not None for x in self.mapped["evidence"]), 19)
        self.assertGreater(len(self.mapped["document"]["search_text"]), 0)
        self.assertEqual(len(self.mapped["evidence"]), 19)

    def test_stable_evidence_id_rejects_non_uuid_explicit_id(self):
        with self.assertRaises(PersistenceError):
            _stable_evidence_id("test-doc", {"evidence_id": "not-a-uuid"})


if __name__ == "__main__":
    unittest.main()
