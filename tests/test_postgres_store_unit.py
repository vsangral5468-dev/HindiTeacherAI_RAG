import unittest
from unittest.mock import Mock

from src.rag_v2.postgres_store import content_sha256, upsert_document


class PostgresStoreUnitTests(unittest.TestCase):
    def test_content_sha256_is_stable(self):
        self.assertEqual(content_sha256("abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")

    def test_upsert_document_requires_stable_key(self):
        with self.assertRaises(KeyError):
            upsert_document(Mock(), {"title": "Missing key"})

    def test_upsert_document_rejects_blank_values(self):
        with self.assertRaises(ValueError):
            upsert_document(Mock(), {"stable_key": "  ", "title": "Title"})
        with self.assertRaises(ValueError):
            upsert_document(Mock(), {"stable_key": "key", "title": "  "})


if __name__ == "__main__":
    unittest.main()
