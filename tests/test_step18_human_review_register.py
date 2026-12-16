import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import phase2e_step18_human_review_register as step18

def sample():
    return {
        "schema": "phase2e-step17-resolution-investigation-v1",
        "investigations": [
            {
                "candidate_id": f"c{i}", "field": "identifier", "candidate_value": f"GO {i}",
                "page_number": 1, "link_status": "NO_MATCH_REVIEW_REQUIRED",
                "diagnostic_hypothesis": "NO_SUPPORTING_TEXT_FOUND",
                "existing_or_matched_evidence_ids": [], "top_evidence_leads": [],
                "reason": "No supporting text found."
            } for i in range(1, 10)
        ]
    }

class Step18Tests(unittest.TestCase):
    def test_nine_rows_created_pending(self):
        rows = step18.build_register(sample())
        self.assertEqual(len(rows), 9)
        self.assertTrue(all(r["review_status"] == "PENDING_HUMAN_REVIEW" for r in rows))

    def test_no_automatic_decisions(self):
        rows = step18.build_register(sample())
        self.assertTrue(all(r["human_decision"] == "" for r in rows))
        self.assertTrue(all(r["final_evidence_id"] == "" for r in rows))

    def test_recommended_action(self):
        data = sample()
        data["investigations"][0]["diagnostic_hypothesis"] = "EVIDENCE_ID_CONFLICT"
        row = step18.build_register(data)[0]
        self.assertIn("INSPECT_BOTH_REFERENCES", row["recommended_review_action"])

    def test_reject_wrong_schema(self):
        with self.assertRaises(ValueError):
            step18.build_register({"schema": "wrong", "investigations": []})

    def test_reject_wrong_count(self):
        data = sample()
        data["investigations"].pop()
        with self.assertRaises(ValueError):
            step18.build_register(data)

    def test_reject_duplicate_case(self):
        data = sample()
        data["investigations"][1] = dict(data["investigations"][0])
        with self.assertRaises(ValueError):
            step18.build_register(data)

if __name__ == "__main__":
    unittest.main()
