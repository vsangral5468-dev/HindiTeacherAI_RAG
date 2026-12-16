import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import phase2e_step17_resolution_investigation as step17

class Step17Tests(unittest.TestCase):
    def test_normalization_and_tokens(self):
        self.assertEqual(step17.norm("Order No. 12/2024"), "order no 12 2024")
        self.assertIn("2024", step17.tokens("Order No. 12/2024"))

    def test_candidate_extraction(self):
        obj = {"candidates": [{"candidate_id": "c1", "field": "date", "value": "12-01-2024", "link_status": "NO_MATCH_REVIEW_REQUIRED"}]}
        self.assertEqual(len(step17.extract_candidates(obj)), 1)

    def test_evidence_extraction(self):
        obj = {"pages": [{"evidence": [{"evidence_id": "e1", "text": "Government order dated 12 January 2024"}]}]}
        self.assertEqual(len(step17.extract_evidence(obj)), 1)

    def test_conflict_never_changes_id(self):
        c = {"candidate_id": "c1", "field": "identifier", "value": "GO 12", "link_status": "CONFLICT_EXISTING_EVIDENCE_ID", "evidence_id": "old"}
        e = [{"evidence_id": "new", "text": "GO 12", "page_number": 1}]
        r = step17.diagnostic(c, e)
        self.assertEqual(r["diagnostic_hypothesis"], "EVIDENCE_ID_CONFLICT")
        self.assertEqual(r["existing_or_matched_evidence_ids"], ["old"])
        self.assertFalse(r["evidence_id_changed"])

    def test_ambiguous_remains_human_review(self):
        c = {"candidate_id": "c2", "field": "date", "value": "12 January 2024", "link_status": "AMBIGUOUS_MULTIPLE_EVIDENCE"}
        e = [{"evidence_id": "e1", "text": "12 January 2024", "page_number": 1}]
        r = step17.diagnostic(c, e)
        self.assertEqual(r["diagnostic_hypothesis"], "AMBIGUOUS_MATCH")
        self.assertEqual(r["decision"], "HUMAN_REVIEW_REQUIRED")
        self.assertFalse(r["metadata_accepted"])

    def test_no_match_is_not_claimed_absent(self):
        c = {"candidate_id": "c3", "field": "subject", "value": "unrelated phrase", "link_status": "NO_MATCH_REVIEW_REQUIRED", "page_number": 2}
        e = [{"evidence_id": "e1", "text": "completely different content", "page_number": 2}]
        r = step17.diagnostic(c, e)
        self.assertEqual(r["diagnostic_hypothesis"], "NO_SUPPORTING_TEXT_FOUND")
        self.assertIn("does not prove", r["reason"])

    def test_exactly_unresolved_filter(self):
        obj = {"candidates": [
            {"candidate_id":"1","field":"x","value":"a","link_status":"LINKED_EXACT_TEXT"},
            {"candidate_id":"2","field":"x","value":"b","link_status":"NO_MATCH_REVIEW_REQUIRED"}
        ]}
        c = step17.extract_candidates(obj)
        u = [x for x in c if step17.status_of(x) not in step17.LINKED_STATUSES]
        self.assertEqual(len(u), 1)

    def test_step9_manifest_page_number_is_inherited_by_evidence(self):
        obj = {"manifest": {"pages": [{
            "page_number": 1,
            "evidence": [{
                "evidence_id": "e-page1",
                "text": "Circular dated 01.12.2026",
                "locator": {"page_number": 1}
            }]
        }]}}
        evidence = step17.extract_evidence(obj)
        self.assertEqual(len(evidence), 1)
        self.assertEqual(step17.page_of(evidence[0]), 1)

    def test_candidate_diagnostics_do_not_mix_other_pages(self):
        obj = {"manifest": {"pages": [
            {"page_number": 1, "evidence": [{"evidence_id":"e1","text":"Date 01.12.2026","locator":{"page_number":1}}]},
            {"page_number": 2, "evidence": [{"evidence_id":"e2","text":"Date 01.12.2026","locator":{"page_number":2}}]}
        ]}}
        evidence = step17.extract_evidence(obj)
        candidate = {"candidate_id":"c1","field":"date","value":"01.12.2026","page":"1","link_status":"NO_MATCH_REVIEW_REQUIRED"}
        result = step17.diagnostic(candidate, evidence)
        self.assertEqual([x["evidence_id"] for x in result["top_evidence_leads"]], ["e1"])
        self.assertEqual(result["top_evidence_leads"][0]["page_number"], 1)

    def test_recursive_nested_evidence(self):
        obj = {"result": {"data": [{"record_id":"e9","content":"abc","page":{"number":3}}]}}
        e = step17.extract_evidence(obj)
        self.assertEqual(len(e), 1)
        self.assertEqual(step17.page_of(e[0]), 3)

if __name__ == "__main__":
    unittest.main()
