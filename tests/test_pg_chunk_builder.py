import unittest

from scripts.phase2e_step23_build_pg_chunks import build_plan


class PostgreSQLChunkPlanTests(unittest.TestCase):
    def test_chunk_indexes_are_unique_across_evidence_in_same_document(self):
        rows = [
            ("evidence-a", "document-1", "page-a", "native_text",
             "पहला पाठ। दूसरा पाठ।", 1, "unverified"),
            ("evidence-b", "document-1", "page-a", "visual_ocr_text",
             "चित्र का पाठ।", 1, "unverified"),
            ("evidence-c", "document-1", "page-b", "visual_description",
             "चित्र में नदी और पहाड़ हैं।", 2, "unverified"),
        ]
        plan = build_plan(rows, 200)
        indexes = [row["chunk_index"] for row in plan]
        self.assertEqual(indexes, list(range(len(plan))))
        self.assertEqual(len(indexes), len(set(indexes)))
        self.assertEqual(len({row["stable_chunk_key"] for row in plan}), len(plan))

    def test_chunk_indexes_restart_for_a_different_document(self):
        rows = [
            ("evidence-a", "document-1", "page-a", "native_text",
             "पहला दस्तावेज़।", 1, "unverified"),
            ("evidence-b", "document-2", "page-b", "native_text",
             "दूसरा दस्तावेज़।", 1, "unverified"),
        ]
        plan = build_plan(rows, 200)
        self.assertEqual(
            [(row["document_id"], row["chunk_index"]) for row in plan],
            [("document-1", 0), ("document-2", 0)],
        )

    def test_chunk_plan_is_deterministic(self):
        rows = [
            ("evidence-a", "document-1", "page-a", "native_text",
             "Deterministic chunk.", 1, "unverified"),
        ]
        first = build_plan(rows, 200)
        second = build_plan(rows, 200)
        self.assertEqual(first, second)

    def test_rejects_too_small_chunk_size(self):
        with self.assertRaises(ValueError):
            build_plan([], 199)


if __name__ == "__main__":
    unittest.main()
