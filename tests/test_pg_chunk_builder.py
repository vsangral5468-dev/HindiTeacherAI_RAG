import unittest

from scripts.phase2e_step23_build_pg_chunks import (
    CORPUS_VERSION,
    _stale_update_params,
    build_plan,
)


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

    def test_existing_indexes_are_preserved_when_new_evidence_is_added(self):
        original_rows = [
            ("evidence-a", "document-1", "page-a", "native_text",
             "First evidence remains stable.", 1, "unverified"),
            ("evidence-b", "document-1", "page-b", "native_text",
             "Second evidence remains stable.", 2, "unverified"),
        ]
        original = build_plan(original_rows, 200)
        existing = {
            (row["document_id"], row["stable_chunk_key"]): row["chunk_index"]
            for row in original
        }
        changed_rows = [
            ("evidence-new", "document-1", "page-0", "native_text",
             "New evidence is inserted before the existing rows.", 0, "unverified"),
            *original_rows,
        ]
        rebuilt = build_plan(changed_rows, 200, existing)
        by_key = {row["stable_chunk_key"]: row["chunk_index"] for row in rebuilt}
        for row in original:
            self.assertEqual(by_key[row["stable_chunk_key"]], row["chunk_index"])
        new_row = next(row for row in rebuilt if row["evidence_id"] == "evidence-new")
        self.assertGreater(new_row["chunk_index"], max(row["chunk_index"] for row in original))

    def test_chunk_plan_is_deterministic(self):
        rows = [
            ("evidence-a", "document-1", "page-a", "native_text",
             "Deterministic chunk.", 1, "unverified"),
        ]
        first = build_plan(rows, 200)
        second = build_plan(rows, 200)
        self.assertEqual(first, second)

    def test_language_code_is_preserved_for_hindi_and_english_chunks(self):
        rows = [
            ("evidence-hi", "document-hi", "page-hi", "ocr_text",
             "यह हिंदी पाठ है।", 1, "unverified", "hi"),
            ("evidence-en", "document-en", "page-en", "native_text",
             "This is English text.", 1, "unverified", "en"),
        ]
        plan = build_plan(rows, 200)
        self.assertEqual(
            {row["document_id"]: row["language_code"] for row in plan},
            {"document-hi": "hi", "document-en": "en"},
        )

    def test_language_names_are_normalised_to_language_codes(self):
        rows = [
            ("evidence-hi", "document-hi", "page-hi", "ocr_text",
             "यह हिंदी पाठ है।", 1, "unverified", "Hindi"),
        ]
        plan = build_plan(rows, 200)
        self.assertEqual(plan[0]["language_code"], "hi")

    def test_stale_update_parameters_follow_sql_placeholder_order(self):
        self.assertEqual(
            _stale_update_params("document-1", ["chunk-a"]),
            (CORPUS_VERSION, CORPUS_VERSION, ["chunk-a"], "document-1", "document-1"),
        )
        self.assertEqual(
            _stale_update_params(None, ["chunk-a"]),
            (CORPUS_VERSION, CORPUS_VERSION, ["chunk-a"]),
        )

    def test_rejects_too_small_chunk_size(self):
        with self.assertRaises(ValueError):
            build_plan([], 199)


if __name__ == "__main__":
    unittest.main()
