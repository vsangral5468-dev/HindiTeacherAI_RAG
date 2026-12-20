import unittest

from src.rag_v2.verify import hybrid_readiness


class HybridReadinessTests(unittest.TestCase):
    def setUp(self):
        self.postgres = {
            "connected": True,
            "indexed_chunks": 4,
            "pending_chunks": 0,
            "failed_chunks": 0,
            "stale_chunks": 0,
        }
        self.qdrant = {
            "exists": True,
            "vector_size_matches": True,
            "canonical_points_match": True,
        }

    def test_ready_requires_all_canonical_points_to_match(self):
        self.assertTrue(hybrid_readiness(self.postgres, self.qdrant))

    def test_extra_legacy_points_do_not_substitute_for_missing_canonical_points(self):
        qdrant = {**self.qdrant, "canonical_points_match": False,
                  "points_count": 1000, "missing_canonical_points": 1}
        self.assertFalse(hybrid_readiness(self.postgres, qdrant))

    def test_vector_dimension_mismatch_blocks_readiness(self):
        qdrant = {**self.qdrant, "vector_size_matches": False}
        self.assertFalse(hybrid_readiness(self.postgres, qdrant))

    def test_pending_failed_or_stale_chunks_block_readiness(self):
        for field in ("pending_chunks", "failed_chunks", "stale_chunks"):
            with self.subTest(field=field):
                postgres = {**self.postgres, field: 1}
                self.assertFalse(hybrid_readiness(postgres, self.qdrant))

    def test_zero_indexed_chunks_is_not_ready(self):
        postgres = {**self.postgres, "indexed_chunks": 0}
        self.assertFalse(hybrid_readiness(postgres, self.qdrant))

    def test_missing_database_or_collection_blocks_readiness(self):
        self.assertFalse(hybrid_readiness({**self.postgres, "connected": False}, self.qdrant))
        self.assertFalse(hybrid_readiness(self.postgres, {**self.qdrant, "exists": False}))


if __name__ == "__main__":
    unittest.main()
