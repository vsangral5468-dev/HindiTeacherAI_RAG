import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.phase2e_step15_metadata_review import build_review

class Step15Tests(unittest.TestCase):
    def sample(self):
        return {"candidate_metadata": {
            "document_type_candidates":[{"type":"Circular","page_number":1}],
            "jurisdiction_candidates":[{"text":"Jammu and Kashmir","page_number":1}],
            "issuing_authority_candidates":[{"authority":"GAD","page_number":1,"evidence_id":"ev-a"}],
            "identifier_candidates":[{"field":"identifier:government_order_number","value":"28-JK(GAD) of 2026","page_number":1}],
            "date_candidates":[{"date_text":"01.12.2026","page_number":1}],
            "subject_candidates":[{"subject_text":"Pendency review","page_number":1}],
        }}
    def test_all_29_entries_accounted_for(self):
        d=self.sample()
        m=d["candidate_metadata"]
        m["date_candidates"]=[{"date_text":f"01.12.202{i}","page_number":1} for i in range(15)]
        m["document_type_candidates"]=[{"type":f"type{i}"} for i in range(4)]
        m["jurisdiction_candidates"]=[{"text":f"jur{i}"} for i in range(2)]
        m["issuing_authority_candidates"]=[{"authority":f"auth{i}"} for i in range(2)]
        m["identifier_candidates"]=[{"value":f"id{i}"} for i in range(4)]
        m["subject_candidates"]=[{"subject_text":f"sub{i}"} for i in range(2)]
        r=build_review(d)
        self.assertEqual(r["candidate_count"],29)
        self.assertEqual(r["status"],"REVIEW_PACKAGE_CREATED")
    def test_missing_evidence_stays_review_required(self):
        r=build_review(self.sample())
        row=next(x for x in r["candidates"] if x["collection"]=="identifier_candidates")
        self.assertEqual(row["review_status"],"REVIEW_REQUIRED")
        self.assertIn("Evidence ID missing",row["review_note"])
    def test_source_fields_not_discarded(self):
        r=build_review(self.sample())
        row=next(x for x in r["candidates"] if x["collection"]=="date_candidates")
        self.assertIn("date_text=01.12.2026",row["value"])
    def test_duplicate_grouping_does_not_remove_rows(self):
        d=self.sample()
        d["candidate_metadata"]["date_candidates"]=[{"date_text":"01.12.2026"},{"date_text":"01.12.2026"}]
        r=build_review(d)
        self.assertEqual(len([x for x in r["candidates"] if x["collection"]=="date_candidates"]),2)
        self.assertGreaterEqual(r["duplicate_group_count"],1)
    def test_missing_collection_fails_closed(self):
        d=self.sample(); del d["candidate_metadata"]["date_candidates"]
        r=build_review(d)
        self.assertEqual(r["status"],"REVIEW_PACKAGE_INCOMPLETE")
        self.assertIn("date_candidates",r["missing_collections"])
        self.assertFalse(r["automatic_acceptance"])

if __name__=="__main__":
    unittest.main()
