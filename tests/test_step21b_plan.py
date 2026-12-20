import json, unittest
from pathlib import Path
from src.step21b_persistence import validate_plan, EXPECTED_SHA

ROOT=Path(__file__).parents[1]
PLAN=ROOT/"data"/"processed"/"phase2e_step21a1_postgres_persistence_plan.json"
if not PLAN.exists():
    PLAN=ROOT/"phase2e_step21a1_postgres_persistence_plan.json"

@unittest.skipUnless(PLAN.is_file(), "requires local generated Step21A.1 persistence plan")
class TestStep21B(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan=json.loads(PLAN.read_text(encoding="utf-8-sig"))

    def test_valid_plan(self):
        validate_plan(self.plan)
        self.assertEqual(self.plan["source_document"]["sha256"],EXPECTED_SHA)

    def test_all_evidence_fk_markers_and_status(self):
        rows=self.plan["target_tables"]["htdoc.evidence_records"]["rows"]
        self.assertEqual(len(rows),19)
        for r in rows:
            self.assertEqual(r["document_id"],"RESOLVE_FROM_UPSERTED_DOCUMENT")
            self.assertEqual(r["page_id_resolution"],"RESOLVE_FROM_INSERTED_DOCUMENT_PAGE_BY_PAGE_NUMBER")
            self.assertEqual(r["verification_status"],"unverified")

    def test_pages_are_1_to_3(self):
        self.assertEqual([x["page_number"] for x in self.plan["target_tables"]["htdoc.document_pages"]["rows"]],[1,2,3])

    def test_subject_and_registry_ids_not_promoted(self):
        r=self.plan["target_tables"]["htdoc.documents"]["row"]
        self.assertIsNone(r["subject"])
        self.assertIsNone(r["issuing_org_id"])
        self.assertIsNone(r["jurisdiction_id"])

    def test_nine_unresolved_candidates_preserved(self):
        m=self.plan["target_tables"]["htdoc.documents"]["row"]["metadata"]["review_controls"]
        self.assertEqual(m["unresolved_candidate_count"],9)

    def test_wrong_sha_rejected(self):
        p=json.loads(json.dumps(self.plan)); p["source_document"]["sha256"]="0"*64
        with self.assertRaises(ValueError): validate_plan(p)

    def test_wrong_decision_rejected(self):
        p=json.loads(json.dumps(self.plan)); p["decision"]="WRITE_AUTHORIZED"
        with self.assertRaises(ValueError): validate_plan(p)

    def test_missing_document_fk_marker_rejected(self):
        p=json.loads(json.dumps(self.plan)); p["target_tables"]["htdoc.evidence_records"]["rows"][0]["document_id"]=None
        with self.assertRaises(ValueError): validate_plan(p)

    def test_missing_page_fk_marker_rejected(self):
        p=json.loads(json.dumps(self.plan)); p["target_tables"]["htdoc.evidence_records"]["rows"][0]["page_id_resolution"]=None
        with self.assertRaises(ValueError): validate_plan(p)

    def test_human_verified_ocr_rejected(self):
        p=json.loads(json.dumps(self.plan)); p["target_tables"]["htdoc.evidence_records"]["rows"][0]["verification_status"]="human_verified"
        with self.assertRaises(ValueError): validate_plan(p)

if __name__=="__main__": unittest.main()
