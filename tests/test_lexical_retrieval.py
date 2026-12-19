import unittest
from unittest.mock import patch

from src.rag_v2 import config
from src.rag_v2.lexical_retrieve import run_lexical


class _Cursor:
    def fetchall(self):
        return []


class _Connection:
    def __init__(self):
        self.sql = None
        self.params = None
        self.closed = False

    def execute(self, sql, params):
        self.sql = sql
        self.params = tuple(params)
        return _Cursor()

    def close(self):
        self.closed = True


class LexicalPublicationFilterTests(unittest.TestCase):
    def test_only_indexed_chunks_from_current_corpus_are_searched(self):
        conn = _Connection()
        with patch("src.rag_v2.lexical_retrieve.connect", return_value=conn):
            self.assertEqual(run_lexical("  अधिसूचना  ", limit=7), [])
        self.assertIn("c.indexing_status = 'indexed'", conn.sql)
        self.assertIn("c.corpus_version = %s", conn.sql)
        self.assertEqual(
            conn.params,
            ("अधिसूचना", "अधिसूचना", config.CORPUS_VERSION, 7),
        )
        self.assertTrue(conn.closed)

    def test_document_and_evidence_filters_keep_parameter_order(self):
        conn = _Connection()
        with patch("src.rag_v2.lexical_retrieve.connect", return_value=conn):
            run_lexical("notice", document_id="doc-1", evidence_type="ocr_text")
        self.assertEqual(
            conn.params,
            ("notice", "notice", config.CORPUS_VERSION, "doc-1", "ocr_text", 8),
        )

    def test_invalid_evidence_type_is_rejected_before_connect(self):
        with patch("src.rag_v2.lexical_retrieve.connect") as connect:
            with self.assertRaises(ValueError):
                run_lexical("notice", evidence_type="unknown")
        connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
