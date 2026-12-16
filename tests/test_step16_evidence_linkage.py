import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.phase2e_step16_evidence_linkage import link_candidates, extract_evidence

class Step16Tests(unittest.TestCase):
    def cand(self, value, page="1", evidence_id=""):
        return {"candidate_id":"c1","collection":"identifier_candidates","field":"go_number",
                "value":value,"page":page,"evidence_id":evidence_id,"raw_candidate_json":"{}"}
    def test_exact_same_page_links(self):
        c={"candidates":[self.cand("Order No. 12/2026")]}
        o={"pages":[{"page_number":1,"evidence_units":[
            {"evidence_id":"ev1","text":"Government Order No. 12/2026 dated today"}]}]}
        r=link_candidates(c,o)
        self.assertEqual(r["evidence_links"][0]["linked_evidence_id"],"ev1")
        self.assertEqual(r["evidence_links"][0]["link_status"],"LINKED_EXACT_TEXT")
    def test_no_cross_page_link(self):
        c={"candidates":[self.cand("Order No. 12/2026","1")]}
        o={"pages":[{"page_number":2,"evidence_units":[{"evidence_id":"ev1","text":"Order No. 12/2026"}]}]}
        r=link_candidates(c,o)
        self.assertEqual(r["evidence_links"][0]["link_status"],"NO_MATCH_REVIEW_REQUIRED")
    def test_ambiguous_multiple_ids_not_linked(self):
        c={"candidates":[self.cand("12/2026")]}
        o={"units":[
            {"evidence_id":"ev1","page_number":1,"text":"Order 12/2026"},
            {"evidence_id":"ev2","page_number":1,"text":"Reference 12/2026"}]}
        r=link_candidates(c,o)
        self.assertEqual(r["evidence_links"][0]["link_status"],"AMBIGUOUS_MULTIPLE_EVIDENCE")
        self.assertEqual(r["evidence_links"][0]["linked_evidence_id"],"")
    def test_existing_id_conflict_flagged(self):
        c={"candidates":[self.cand("Order No. 12/2026","1","ev-old")]}
        o={"units":[{"evidence_id":"ev-new","page_number":1,"text":"Order No. 12/2026"}]}
        r=link_candidates(c,o)
        self.assertEqual(r["evidence_links"][0]["link_status"],"CONFLICT_EXISTING_EVIDENCE_ID")
    def test_existing_id_inside_multiple_match_set_is_ambiguous_not_conflict(self):
        c={"candidates":[self.cand("01.12.2026","1","ev-existing")]}
        o={"pages":[{"page_number":1,"evidence":[
            {"evidence_id":"ev-existing","text":"Circular No. 28-JK(GAD) of 2026, Dated: 01.12.2026."},
            {"evidence_id":"ev-duplicate","text":"Dated: 01.12.2026."}
        ]}]}
        r=link_candidates(c,o)
        row=r["evidence_links"][0]
        self.assertEqual(row["link_status"],"EXISTING_ID_IN_AMBIGUOUS_MATCH_SET")
        self.assertIn("ev-existing", row["matched_evidence_ids"])
        self.assertEqual(row["linked_evidence_id"],"")
        self.assertEqual(row["review_status"],"REVIEW_REQUIRED")
        self.assertEqual(r["linked_count"],0)

    def test_existing_id_absent_from_matches_remains_conflict(self):
        c={"candidates":[self.cand("Order No. 12/2026","1","ev-old")]}
        o={"units":[
            {"evidence_id":"ev-new1","page_number":1,"text":"Order No. 12/2026"},
            {"evidence_id":"ev-new2","page_number":1,"text":"Order No. 12/2026"}
        ]}
        r=link_candidates(c,o)
        self.assertEqual(r["evidence_links"][0]["link_status"],"CONFLICT_EXISTING_EVIDENCE_ID")

    def test_all_candidates_remain_review_required(self):
        c={"candidates":[self.cand("Order No. 12/2026")]}
        o={"units":[{"evidence_id":"ev1","page_number":1,"text":"Order No. 12/2026"}]}
        r=link_candidates(c,o)
        self.assertEqual(r["evidence_links"][0]["review_status"],"REVIEW_REQUIRED")
        self.assertFalse(r["automatic_metadata_acceptance"])
        self.assertFalse(r["database_writes"])

if __name__=="__main__":
    unittest.main()
