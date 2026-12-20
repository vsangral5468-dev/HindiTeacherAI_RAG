import unittest

from src.rag_v2.hybrid_retrieve import reciprocal_rank_fusion


class HybridRetrievalTests(unittest.TestCase):
    def test_fuses_same_stable_chunk_key_without_optional_metadata(self):
        lexical = [{"stable_chunk_key": "chunk-a", "content": "हिंदी"}]
        dense = [{"stable_chunk_key": "chunk-a", "content": "हिंदी"}]
        result = reciprocal_rank_fusion(lexical, dense, 5)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["retrieval_channels"], ["lexical", "dense"])
        self.assertAlmostEqual(result[0]["rrf_score"], 2 / 61)
        self.assertEqual(result[0]["normalized_provenance"]["conflicts"], [])

    def test_keeps_distinct_chunks_and_orders_overlap_first(self):
        lexical = [{"stable_chunk_key": "a"}, {"stable_chunk_key": "b"}]
        dense = [{"stable_chunk_key": "b"}, {"stable_chunk_key": "c"}]
        result = reciprocal_rank_fusion(lexical, dense, 3)
        self.assertEqual([x["stable_chunk_key"] for x in result], ["b", "a", "c"])

    def test_ignores_rows_without_canonical_key(self):
        result = reciprocal_rank_fusion(
            [{"record_id": "legacy-text", "content": "same"}],
            [{"record_id": "legacy-vector", "content": "same"}],
            5,
        )
        self.assertEqual(result, [])

    def test_identical_text_with_different_stable_keys_is_not_merged(self):
        lexical = [{"stable_chunk_key": "evidence-a", "content": "भारत"}]
        dense = [{"stable_chunk_key": "evidence-b", "content": "भारत"}]
        result = reciprocal_rank_fusion(lexical, dense, 5)
        self.assertEqual(len(result), 2)
        self.assertEqual(
            {row["stable_chunk_key"] for row in result},
            {"evidence-a", "evidence-b"},
        )

    def test_validates_limit_and_rrf_constant(self):
        with self.assertRaises(ValueError):
            reciprocal_rank_fusion([], [], 0)
        with self.assertRaises(ValueError):
            reciprocal_rank_fusion([], [], 1, k=0)

    def test_hindi_unicode_is_preserved(self):
        text = "भारत सरकार द्वारा जारी अधिसूचना"
        result = reciprocal_rank_fusion(
            [{"stable_chunk_key": "hi-1", "content": text}], [], 1
        )
        self.assertEqual(result[0]["lexical"]["content"], text)

    def test_lexical_only_has_score_rank_and_normalized_provenance(self):
        lexical = [{
            "stable_chunk_key": "lex-1",
            "lexical_score": 0.875,
            "document_id": "doc-1",
            "page_id": "page-2",
            "evidence_id": "ev-3",
            "page_number": 2,
            "evidence_type": "ocr_text",
            "language_code": "hi",
        }]
        result = reciprocal_rank_fusion(lexical, [], 5)[0]
        self.assertEqual(result["channel_scores"], {"lexical": 0.875, "dense": None})
        self.assertEqual(result["channel_ranks"], {"lexical": 1, "dense": None})
        self.assertEqual(result["normalized_provenance"], {
            "document_id": ["doc-1"],
            "page_id": ["page-2"],
            "evidence_id": ["ev-3"],
            "page_number": [2],
            "evidence_type": ["ocr_text"],
            "language_code": ["hi"],
            "conflicts": [],
        })

    def test_dense_only_has_score_rank_and_normalized_provenance(self):
        dense = [{
            "stable_chunk_key": "dense-1",
            "dense_score": 0.923,
            "document_id": "doc-2",
            "page_id": "page-4",
            "evidence_id": "ev-5",
            "pdf_page_number": 4,
            "evidence_type": "visual_description",
            "language_code": "hi",
        }]
        result = reciprocal_rank_fusion([], dense, 5)[0]
        self.assertEqual(result["channel_scores"], {"lexical": None, "dense": 0.923})
        self.assertEqual(result["channel_ranks"], {"lexical": None, "dense": 1})
        self.assertEqual(result["normalized_provenance"]["page_number"], [4])
        self.assertEqual(result["normalized_provenance"]["evidence_type"], ["visual_description"])

    def test_both_channels_retain_scores_ranks_and_original_records(self):
        lexical = {
            "stable_chunk_key": "shared",
            "lexical_score": 0.4,
            "document_id": "doc-1",
        }
        dense = {
            "stable_chunk_key": "shared",
            "dense_score": 0.9,
            "document_id": "doc-1",
        }
        result = reciprocal_rank_fusion(
            [lexical, {"stable_chunk_key": "other", "lexical_score": 0.2}],
            [{"stable_chunk_key": "shared", "dense_score": 0.9}, dense],
            5,
        )
        shared = next(row for row in result if row["stable_chunk_key"] == "shared")
        self.assertEqual(shared["channel_scores"], {"lexical": 0.4, "dense": 0.9})
        self.assertEqual(shared["channel_ranks"], {"lexical": 1, "dense": 2})
        self.assertIs(shared["lexical"], lexical)
        self.assertIs(shared["dense"], dense)

    def test_missing_provenance_is_empty_and_does_not_raise(self):
        result = reciprocal_rank_fusion(
            [{"stable_chunk_key": "no-meta", "content": "सामग्री"}],
            [{"stable_chunk_key": "no-meta", "content": "सामग्री"}],
            1,
        )[0]
        provenance = result["normalized_provenance"]
        for field in (
            "document_id", "page_id", "evidence_id", "page_number",
            "evidence_type", "language_code",
        ):
            self.assertEqual(provenance[field], [])
        self.assertEqual(provenance["conflicts"], [])

    def test_conflicting_provenance_preserves_both_values_and_sources(self):
        lexical = {
            "stable_chunk_key": "conflict",
            "document_id": "postgres-doc",
            "page_number": 7,
            "language_code": "hi",
        }
        dense = {
            "stable_chunk_key": "conflict",
            "document_id": "qdrant-doc",
            "page_number": 8,
            "language_code": "en",
        }
        result = reciprocal_rank_fusion([lexical], [dense], 1)[0]
        provenance = result["normalized_provenance"]
        self.assertEqual(provenance["document_id"], ["postgres-doc", "qdrant-doc"])
        self.assertEqual(provenance["page_number"], [7, 8])
        self.assertEqual(provenance["language_code"], ["hi", "en"])
        self.assertEqual(
            {item["field"] for item in provenance["conflicts"]},
            {"document_id", "page_number", "language_code"},
        )
        document_conflict = next(
            item for item in provenance["conflicts"]
            if item["field"] == "document_id"
        )
        self.assertEqual(document_conflict["sources"], {
            "lexical": "postgres-doc",
            "dense": "qdrant-doc",
        })
        self.assertEqual(result["lexical"], lexical)
        self.assertEqual(result["dense"], dense)


if __name__ == "__main__":
    unittest.main()
