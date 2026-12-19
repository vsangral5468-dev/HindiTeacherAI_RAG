import unittest

from src.rag_v2 import config
from src.rag_v2.hybrid_retrieve import build_qdrant_filter


class HybridCorpusFilterTests(unittest.TestCase):
    def test_dense_search_always_filters_to_current_corpus_version(self):
        query_filter = build_qdrant_filter()
        conditions = {condition.key: condition.match.value for condition in query_filter.must}
        self.assertEqual(conditions, {"corpus_version": config.CORPUS_VERSION})

    def test_dense_search_combines_corpus_document_and_evidence_filters(self):
        query_filter = build_qdrant_filter("doc-1", "ocr_text")
        conditions = {condition.key: condition.match.value for condition in query_filter.must}
        self.assertEqual(conditions, {
            "corpus_version": config.CORPUS_VERSION,
            "document_id": "doc-1",
            "evidence_type": "ocr_text",
        })


if __name__ == "__main__":
    unittest.main()
