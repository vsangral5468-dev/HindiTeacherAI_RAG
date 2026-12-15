from __future__ import annotations
import hashlib
import unittest
from pathlib import Path
from contextlib import contextmanager
from uuid import UUID

from src.ingestion_v3.contracts import ParsedDocument, EvidenceUnit, SourceLocator
from src.ingestion_v3.government_bridge.contract import build_document_manifest
from src.ingestion_v3.government_bridge.persistence import persist_manifest, PersistenceError


def make_manifest():
    path = Path("phase2e_order.pdf")
    parsed = ParsedDocument(
        "v3", str(path), path.name, hashlib.sha256(b"phase2e source").hexdigest(),
        "application/pdf", "pdf",
        (EvidenceUnit("unit-page-1", "Order text", SourceLocator("pdf_page", page_number=1), "pymupdf", "en"),
         EvidenceUnit("unit-page-2", "More text", SourceLocator("pdf_page", page_number=2), "pymupdf", "en")),
        {},
    )
    return build_document_manifest(parsed, title="Test Order", document_type="government_order", language_code="en")


class FakeStore:
    def __init__(self): self.calls = []
    def upsert_document(self, conn, record):
        self.calls.append(("document", record.copy())); return UUID("11111111-1111-4111-8111-111111111111")
    def upsert_page(self, conn, record):
        self.calls.append(("page", record.copy()))
        return UUID(f"22222222-2222-4222-8222-{int(record['page_number']):012d}")
    def upsert_evidence(self, conn, record):
        self.calls.append(("evidence", record.copy())); return UUID(record["evidence_id"])
    def enqueue_indexing(self, conn, *args):
        self.calls.append(("enqueue", args)); return 77


class FakeCursor:
    def __init__(self, row=None): self.row = row
    def fetchone(self): return self.row


class FakeConnection:
    def __init__(self, existing_outbox=None): self.statements=[]; self.existing_outbox=existing_outbox; self.tx_entered=False; self.tx_exited=False
    @contextmanager
    def transaction(self):
        self.tx_entered=True
        try: yield
        except Exception: self.tx_exited=True; raise
        self.tx_exited=True
    def execute(self, sql, params=None):
        self.statements.append((sql, params))
        if "SELECT outbox_id FROM" in sql: return FakeCursor(self.existing_outbox)
        return FakeCursor(None)


class PersistenceTests(unittest.TestCase):
    def test_default_is_dry_run_and_does_not_touch_connection(self):
        conn=FakeConnection(); store=FakeStore()
        result=persist_manifest(conn, make_manifest(), store=store)
        self.assertTrue(result["dry_run"])
        self.assertFalse(result["database_writes"])
        self.assertFalse(conn.tx_entered)
        self.assertEqual(store.calls, [])

    def test_dry_run_produces_stable_evidence_ids(self):
        manifest=make_manifest()
        a=persist_manifest(None, manifest)
        b=persist_manifest(None, manifest)
        self.assertEqual(a["evidence_ids"], b["evidence_ids"])
        self.assertEqual(len(set(a["evidence_ids"])), 2)

    def test_transaction_writes_document_pages_evidence_and_outbox(self):
        conn=FakeConnection(); store=FakeStore()
        result=persist_manifest(conn, make_manifest(), dry_run=False, store=store)
        self.assertTrue(conn.tx_entered and conn.tx_exited)
        self.assertTrue(result["database_writes"])
        self.assertEqual(result["page_records"], 2)
        evidence=[x[1] for x in store.calls if x[0]=="evidence"]
        self.assertEqual(len(evidence), 2)
        self.assertIsNotNone(evidence[0]["page_id"])
        self.assertIsNotNone(evidence[1]["page_id"])
        self.assertEqual(len([x for x in store.calls if x[0]=="enqueue"]), 1)

    def test_existing_outbox_event_is_not_enqueued_again(self):
        conn=FakeConnection(existing_outbox=(55,)); store=FakeStore()
        result=persist_manifest(conn, make_manifest(), dry_run=False, store=store)
        self.assertEqual(result["outbox_id"], 55)
        self.assertFalse(result["outbox_created"])
        self.assertEqual(len([x for x in store.calls if x[0]=="enqueue"]), 0)

    def test_unpaged_evidence_keeps_null_page_id(self):
        path=Path("rows.csv")
        parsed=ParsedDocument("v3",str(path),path.name,hashlib.sha256(b"csv").hexdigest(),"text/csv","csv",
            (EvidenceUnit("csv-row-1","A,B",SourceLocator("csv_row",row_index=1),"csv_parser","en"),),{})
        manifest=build_document_manifest(parsed,title="Register",document_type="register",language_code="en")
        conn=FakeConnection(); store=FakeStore()
        result=persist_manifest(conn,manifest,dry_run=False,store=store)
        evidence=[x[1] for x in store.calls if x[0]=="evidence"][0]
        self.assertIsNone(evidence["page_id"])
        self.assertIsNone(evidence["page_number"])

    def test_write_mode_requires_connection(self):
        with self.assertRaises(PersistenceError):
            persist_manifest(None, make_manifest(), dry_run=False, store=FakeStore())


if __name__ == "__main__": unittest.main()
