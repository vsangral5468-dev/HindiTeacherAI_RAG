import unittest

from src.rag_v2.hybrid_retrieve import reciprocal_rank_fusion


class HybridRetrievalTests(unittest.TestCase):
    def test_fuses_same_stable_chunk_key(self):
        lexical = [{"stable_chunk_key": "chunk-a", "content": "हिंदी"}]
        dense = [{"stable_chunk_key": "chunk-a", "content": "हिंदी"}]
        result = reciprocal_rank_fusion(lexical, dense, 5)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["retrieval_channels"], ["lexical", "dense"])
        self.assertAlmostEqual(result[0]["rrf_score"], 2 / 61)

    def test_keeps_distinct_chunks_and_orders_overlap_first(self):
        lexical = [{"stable_chunk_key": "a"}, {"stable_chunk_key": "b"}]
        dense = [{"stable_chunk_key": "b"}, {"stable_chunk_key": "c"}]
        result = reciprocal_rank_fusion(lexical, dense, 3)
        self.assertEqual([x["stable_chunk_key"] for x in result], ["b", "a", "c"])

    def test_ignores_legacy_points_without_canonical_key(self):
        result = reciprocal_rank_fusion([], [{"record_id": "legacy-only"}], 5)
        self.assertEqual(result, [])

    def test_validates_limit(self):
        with self.assertRaises(ValueError):
            reciprocal_rank_fusion([], [], 0)

    def test_hindi_unicode_is_preserved(self):
        text = "भारत सरकार द्वारा जारी अधिसूचना"
        result = reciprocal_rank_fusion(
            [{"stable_chunk_key": "hi-1", "content": text}], [], 1
        )
        self.assertEqual(result[0]["lexical"]["content"], text)


if __name__ == "__main__":
    unittest.main()
