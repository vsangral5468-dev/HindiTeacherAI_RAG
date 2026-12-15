import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from phase2e_step15_metadata_review import build_review

class Step15MetadataReviewTests(unittest.TestCase):
    def test_candidates_default_to_review_required(self):
        data = {"date_candidates": [{"value": "01.12.2026", "page_number": 1}]}
        result = build_review(data)
        self.assertEqual(result["candidate_count"], 1)
        self.assertEqual(result["candidates"][0]["review_status"], "REVIEW_REQUIRED")
        self.assertFalse(result["automatic_acceptance"])

    def test_duplicate_values_grouped(self):
        data = {"identifier_candidates": [
            {"field": "government_order_number", "value": "GO 12/2026", "page": 1},
            {"field": "government_order_number", "value": "GO 12/2026", "page": 2},
        ]}
        result = build_review(data)
        self.assertEqual(result["duplicate_group_count"], 1)
        self.assertEqual(result["duplicate_groups"][0]["occurrences"], 2)

    def test_date_candidates_separated(self):
        data = {"date_candidates": [{"value": "01.12.2026", "page": 1}]}
        result = build_review(data)
        self.assertEqual(result["date_candidate_count"], 1)

    def test_provenance_retained(self):
        data = {"identifier_candidates": [{
            "field": "circular_number", "value": "ABC/1/2026",
            "page_number": 2, "evidence_id": "ev-123",
            "provenance": {"method": "regex"}
        }]}
        row = build_review(data)["candidates"][0]
        self.assertEqual(row["page"], "2")
        self.assertEqual(row["evidence_id"], "ev-123")
        self.assertIn("regex", row["provenance"])

    def test_no_database_or_qdrant_writes(self):
        result = build_review({"subject_candidates": [{"value": "Test subject"}]})
        self.assertFalse(result["database_writes"])
        self.assertFalse(result["qdrant_writes"])
        self.assertFalse(result["ocr_executed"])

if __name__ == "__main__":
    unittest.main()
