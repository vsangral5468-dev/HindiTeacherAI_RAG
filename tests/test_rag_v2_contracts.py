import unittest

from src.rag_v2.common import detect_language, sha256_text, split_long_text, stable_id
from src.rag_v2.build_text_corpus import group_fragments, make_fragments


class RagV2ContractsTests(unittest.TestCase):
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

    def test_make_fragments_uses_page_text_only_as_fallback(self):
        page = {
            "content": {
                "blocks": [{"text": "Block text", "block_id": "b1"}],
                "text": "Duplicate page text",
            }
        }
        fragments = make_fragments(page, 100)
        self.assertEqual([item["text"] for item in fragments], ["Block text"])
        self.assertEqual(fragments[0]["block_id"], "b1")

    def test_make_fragments_preserves_hindi_and_splits_long_blocks(self):
        text = "भारत सरकार द्वारा जारी अधिसूचना " * 8
        fragments = make_fragments(
            {"content": {"blocks": [{"text": text, "block_id": "hindi-1"}]}},
            48,
        )
        self.assertGreater(len(fragments), 1)
        self.assertIn("भारत", "".join(item["text"] for item in fragments))
        self.assertTrue(all(len(item["text"]) <= 48 for item in fragments))

    def test_invalid_chunk_limits_are_rejected(self):
        for value in (0, -1, True):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    make_fragments({"content": {}}, value)
                with self.assertRaises(ValueError):
                    group_fragments([], value)

    def test_non_dictionary_blocks_are_ignored_safely(self):
        page = {
            "content": {
                "blocks": [None, "bad block", {"text": "Valid block"}],
                "text": "Fallback should not duplicate valid block",
            }
        }
        fragments = make_fragments(page, 100)
        self.assertEqual([item["text"] for item in fragments], ["Valid block"])

    def test_language_detection_uses_document_identity(self):
        self.assertEqual(detect_language("DOC_HINDI_001", "sample"), "hi")
        self.assertEqual(detect_language("DOC_CHEMISTRY_001", "Atom"), "en")

    def test_text_hash_is_stable(self):
        self.assertEqual(sha256_text("RAG"), sha256_text("RAG"))


if __name__ == "__main__":
    unittest.main()
