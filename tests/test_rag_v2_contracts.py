import unittest

from src.rag_v2.common import detect_language, sha256_text, split_long_text, stable_id
from src.rag_v2.build_text_corpus import group_fragments


class RagV2ContractTests(unittest.TestCase):
    def test_stable_id_is_deterministic(self):
        self.assertEqual(stable_id("text", "DOC_1", 1), stable_id("text", "DOC_1", 1))
        self.assertEqual(len(stable_id("text", "DOC_1", 1)), 32)

    def test_long_block_is_split_without_losing_words(self):
        source = " ".join(f"word{i}" for i in range(80))
        pieces = split_long_text(source, 48)
        self.assertGreater(len(pieces), 1)
        self.assertEqual(" ".join(pieces), source)
        self.assertTrue(all(len(piece) <= 48 for piece in pieces))

    def test_grouping_preserves_fragment_order_and_provenance(self):
        fragments = [
            {"text": "First paragraph.", "block_id": "b1", "block_order": 1, "bbox": [0, 0, 1, 1], "confidence": None},
            {"text": "Second paragraph.", "block_id": "b2", "block_order": 2, "bbox": [0, 1, 1, 2], "confidence": None},
        ]
        groups = group_fragments(fragments, 40)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["text"], "First paragraph.\nSecond paragraph.")
        self.assertEqual(groups[0]["block_ids"], ["b1", "b2"])

    def test_language_detection_uses_document_identity(self):
        self.assertEqual(detect_language("DOC_HINDI_001", "sample"), "hi")
        self.assertEqual(detect_language("DOC_CHEMISTRY_001", "Atom"), "en")

    def test_text_hash_is_stable(self):
        self.assertEqual(sha256_text("RAG"), sha256_text("RAG"))


if __name__ == "__main__":
    unittest.main()
