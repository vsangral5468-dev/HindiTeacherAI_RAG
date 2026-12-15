import unittest
import uuid
from unittest.mock import Mock, patch

from src.rag_v2 import postgres_store as store


class Cursor:
    def __init__(self, value=None):
        self.value = value or uuid.uuid4()
    def fetchone(self):
        return (self.value,)


class PostgresStoreV2Tests(unittest.TestCase):
    def setUp(self):
        self.conn = Mock()
        self.conn.execute.return_value = Cursor()

    def test_sha256(self):
        self.assertEqual(
            store.content_sha256("abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        )

    def test_document_requires_identity(self):
        with self.assertRaises(KeyError):
            store.upsert_document(self.conn, {"title": "x"})
        with self.assertRaises(ValueError):
            store.upsert_document(self.conn, {"stable_key": " ", "title": "x"})

    @patch.object(store, "_jsonb", side_effect=lambda x: x if x is not None else {})
    def test_document_uses_real_conflict_key(self, _):
        store.upsert_document(self.conn, {"stable_key": "doc-1", "title": "Order"})
        sql = self.conn.execute.call_args.args[0]
        self.assertIn("ON CONFLICT (stable_key)", sql)
        self.assertIn("RETURNING document_id", sql)

    @patch.object(store, "_jsonb", side_effect=lambda x: x if x is not None else {})
    def test_page_uses_document_page_unique_key(self, _):
        store.upsert_page(self.conn, {"document_id": str(uuid.uuid4()), "page_number": 1})
        self.assertIn("ON CONFLICT (document_id, page_number)", self.conn.execute.call_args.args[0])

    def test_evidence_updates_parent_document(self):
        with patch.object(store, "_jsonb", side_effect=lambda x: x if x is not None else {}):
            store.upsert_evidence(self.conn, {
                "document_id": str(uuid.uuid4()), "evidence_type": "native_text", "evidence_text": "x"
            })
        self.assertIn("document_id = EXCLUDED.document_id", self.conn.execute.call_args.args[0])

    def test_chunk_uses_stable_key_and_hashes_text(self):
        store.upsert_chunk(self.conn, {
            "stable_chunk_key": "chunk-1", "document_id": str(uuid.uuid4()),
            "chunk_index": 0, "evidence_type": "native_text", "chunk_text": "hello",
            "corpus_version": "v1",
        })
        sql, params = self.conn.execute.call_args.args
        self.assertIn("ON CONFLICT (stable_chunk_key)", sql)
        self.assertEqual(params["chunk_sha256"], store.content_sha256("hello"))

    @patch.object(store, "_jsonb", side_effect=lambda x: x if x is not None else {})
    def test_contact_has_deterministic_retry_id(self, _):
        rec = {"document_id": str(uuid.uuid4()), "contact_type": "phone", "contact_value": "123"}
        a = store.upsert_contact(self.conn, rec)
        first_params = self.conn.execute.call_args.args[1]
        b = store.upsert_contact(self.conn, rec)
        second_params = self.conn.execute.call_args.args[1]
        self.assertEqual(first_params["contact_id"], second_params["contact_id"])

    @patch.object(store, "_jsonb", side_effect=lambda x: x if x is not None else {})
    def test_date_requires_value_or_text(self, _):
        with self.assertRaises(ValueError):
            store.upsert_date(self.conn, {"document_id": str(uuid.uuid4()), "date_type": "order_date"})

    @patch.object(store, "_jsonb", side_effect=lambda x: x if x is not None else {})
    def test_identifier_uses_schema_unique_key(self, _):
        store.upsert_identifier(self.conn, {
            "document_id": str(uuid.uuid4()), "identifier_type": "file_no",
            "identifier_value": "A/1", "normalized_value": "a1",
        })
        self.assertIn(
            "ON CONFLICT (identifier_type, normalized_value, document_id)",
            self.conn.execute.call_args.args[0],
        )

    @patch.object(store, "_jsonb", side_effect=lambda x: x if x is not None else {})
    def test_party_has_deterministic_id(self, _):
        rec = {"document_id": str(uuid.uuid4()), "person_name": "Officer"}
        store.upsert_party(self.conn, rec)
        a = self.conn.execute.call_args.args[1]["party_id"]
        store.upsert_party(self.conn, rec)
        b = self.conn.execute.call_args.args[1]["party_id"]
        self.assertEqual(a, b)

    def test_relationship_rejects_self_link(self):
        doc_id = str(uuid.uuid4())
        with self.assertRaises(ValueError):
            store.upsert_relationship(self.conn, {
                "source_document_id": doc_id, "target_document_id": doc_id,
                "relationship_type": "refers_to",
            })

    @patch.object(store, "_jsonb", side_effect=lambda x: x if x is not None else {})
    def test_organization_and_jurisdiction_use_primary_key_upserts(self, _):
        store.upsert_organization(self.conn, {"official_name": "Dept"})
        self.assertIn("ON CONFLICT (organization_id)", self.conn.execute.call_args.args[0])
        store.upsert_jurisdiction(self.conn, {"name": "India", "jurisdiction_type": "country"})
        self.assertIn("ON CONFLICT (jurisdiction_id)", self.conn.execute.call_args.args[0])

    @patch.object(store, "_jsonb", side_effect=lambda x: x if x is not None else {})
    def test_outbox_only_accepts_supported_operations(self, _):
        with self.assertRaises(ValueError):
            store.enqueue_indexing(self.conn, "document", str(uuid.uuid4()), "update")
        store.enqueue_indexing(self.conn, "document", str(uuid.uuid4()), "upsert")
        self.assertIn("RETURNING outbox_id", self.conn.execute.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
