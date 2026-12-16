import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "phase2e_step19_conflict_audit.py"
spec = importlib.util.spec_from_file_location("step19", SCRIPT)
step19 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(step19)


class Step19AuditTests(unittest.TestCase):
    def test_existing_id_inside_match_list_is_flagged(self):
        evidence = {
            "E1": {"evidence_id": "E1", "page_number": 1, "text": "x"}
        }
        candidate = {
            "candidate_id": "C1",
            "field": "date_candidate",
            "value": "01.12.2026",
            "page": "1",
            "existing_evidence_id": "E1",
            "matched_evidence_ids": ["E1"],
            "match_count": 1,
            "link_status": "CONFLICT_EXISTING_EVIDENCE_ID",
            "reason": "existing ID not found",
        }
        result = step19.audit_candidate(candidate, evidence)
        self.assertTrue(result["existing_id_in_matched_ids"])
        self.assertIn("STATUS_REASON_CONTRADICTS_MATCHED_ID_LIST", result["flags"])
        self.assertIn("EXISTING_ID_RESOLVES_TO_CANDIDATE_PAGE", result["flags"])

    def test_conflict_without_existing_id_in_matches_is_not_contradiction(self):
        evidence = {
            "E1": {"evidence_id": "E1", "page_number": 1, "text": "x"},
            "E2": {"evidence_id": "E2", "page_number": 1, "text": "y"},
        }
        candidate = {
            "candidate_id": "C2",
            "field": "date_candidate",
            "value": "01.12.2026",
            "page": "1",
            "existing_evidence_id": "E1",
            "matched_evidence_ids": ["E2"],
            "match_count": 1,
            "link_status": "CONFLICT_EXISTING_EVIDENCE_ID",
        }
        result = step19.audit_candidate(candidate, evidence)
        self.assertFalse(result["existing_id_in_matched_ids"])
        self.assertNotIn("STATUS_REASON_CONTRADICTS_MATCHED_ID_LIST", result["flags"])

    def test_page_mismatch_is_flagged(self):
        evidence = {
            "E1": {"evidence_id": "E1", "page_number": 2, "text": "x"}
        }
        candidate = {
            "candidate_id": "C3",
            "field": "date_candidate",
            "value": "01.12.2026",
            "page": "1",
            "existing_evidence_id": "",
            "matched_evidence_ids": ["E1"],
            "link_status": "AMBIGUOUS_MULTIPLE_EVIDENCE",
        }
        result = step19.audit_candidate(candidate, evidence)
        self.assertIn("MATCHED_IDS_INCLUDE_OTHER_PAGE_EVIDENCE", result["flags"])

    def test_evidence_index_uses_locator_page_number(self):
        report = {
            "manifest": {
                "pages": [{
                    "page_number": 1,
                    "evidence": [{
                        "evidence_id": "E9",
                        "text": "dated",
                        "locator": {"page_number": 2, "extra": {"bbox": [1, 2, 3, 4]}}
                    }]
                }]
            }
        }
        index = step19.build_evidence_index(report)
        self.assertEqual(index["E9"]["page_number"], 2)
        self.assertEqual(index["E9"]["bbox"], [1, 2, 3, 4])

    def test_recursive_candidate_collection(self):
        data = {"items": [{"candidate_id": "C", "link_status": "X", "matched_evidence_ids": []}]}
        self.assertEqual(len(step19.collect_candidate_records(data)), 1)


if __name__ == "__main__":
    unittest.main()
