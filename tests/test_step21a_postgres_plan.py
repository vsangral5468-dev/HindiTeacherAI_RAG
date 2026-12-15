import unittest
from scripts.phase2e_step21a_postgres_plan import build_plan, PlanError, EXPECTED_SHA

def fixture():
    sha = EXPECTED_SHA
    page_rows = [{"page_number": n, "page_label": str(n), "extracted_text": f"page {n}", "page_metadata": {}} for n in (1,2,3)]
    evid = []
    for i, (eid, page, text) in enumerate([
        ("e1",1,"Circular No. 28-JK(GAD) of 2026, Dated 01.12.2026"),
        ("e2",1,"Dated 01.12.2026"),("e3",2,"Dated 01.12.2026"),("e4",2,"No. GAD-SERV0KAS/43/2021")
    ] + [(f"e{i}", 3 if i > 16 else 1, f"evidence {i}") for i in range(5,20)], start=1):
        evid.append({"evidence_id":eid,"page_number":page,"evidence_type":"ocr_text","evidence_text":text,
                     "verification_status":"unverified","provenance":{"locator":{"extra":{"bbox":[1,2,3,4]}}}})
    doc = {"stable_key":f"sha256:{sha}","title":"show order.pdf","document_type":"unknown",
           "source_sha256":sha,"source_filename":"show order.pdf","page_count":3,"metadata":{}}
    step9 = {"postgres_records":{"document":doc,"pages":page_rows,"evidence":evid}}
    accepted = {
        "document_type":{"value":"circular","verification_status":"HUMAN_VERIFIED"},
        "document_number":{"value":"28-JK(GAD) of 2026","verification_status":"HUMAN_VERIFIED"},
        "document_date":{"value":"01.12.2026","normalized_iso_date":"2026-12-01","verification_status":"HUMAN_VERIFIED"},
        "file_number":{"value":"GAD-SERV0KAS/43/2021","verification_status":"HUMAN_VERIFIED"},
        "issuing_authority":{"value":"Government of Jammu and Kashmir, General Administration Department (Services)","verification_status":"HUMAN_VERIFIED"},
        "issuing_office":{"value":"Civil Secretariat, Jammu","verification_status":"HUMAN_VERIFIED"},
        "jurisdiction":{"value":"Jammu and Kashmir","verification_status":"HUMAN_VERIFIED"},
        "signatories":{"value":[{"name":"M. Raju","designation":"Commissioner/Secretary","verification_status":"HUMAN_VERIFIED"},{"name":"Mipun Tickoo","designation":"Under Secretary","verification_status":"HUMAN_VERIFIED"}],"verification_status":"HUMAN_VERIFIED"},
    }
    dispositions = [
        {"evidence_id":"e1","page_number":1,"role":"PRIMARY_COMPOSITE_CIRCULAR_NUMBER_AND_DATE_SUPPORT"},
        {"evidence_id":"e2","page_number":1,"role":"REDUNDANT_DATE_SEGMENTATION_NOT_PRIMARY_SUPPORT"},
        {"evidence_id":"e3","page_number":2,"role":"REPEATED_DOCUMENT_DATE"},
        {"evidence_id":"e4","page_number":2,"role":"FILE_NUMBER"},
    ]
    step20a = {"schema":"phase2e-step20a-metadata-acceptance-preview-v1","status":"PREVIEW_READY_REQUIRES_HUMAN_APPROVAL",
               "source_document":{"filename":"show order.pdf","sha256":sha,"source_unchanged":True},
               "accepted_metadata_preview":accepted,"evidence_dispositions":dispositions}
    step20b = {"schema":"phase2e-step20b-acceptance-reconciliation-v1","status":"RECONCILIATION_PASS_WITH_REVIEW_ITEMS",
               "failures":[],"decision":"NOT_COMMITTED_REQUIRES_EXPLICIT_USER_APPROVAL",
               "safety":{"database_connections":False,"database_writes":False,"qdrant_connections":False,"qdrant_writes":False,
                         "ocr_execution":False,"source_report_modification":False,"metadata_committed":False,"explicit_approval_required":True},
               "unresolved_candidates":[{"disposition":"REMAINS_REVIEW_REQUIRED"} for _ in range(9)]}
    return step9, step20a, step20b

class Step21ATests(unittest.TestCase):
    def test_builds_plan_without_write_authorization(self):
        p = build_plan(*fixture())
        self.assertEqual(p["status"], "PLAN_READY_REQUIRES_SCHEMA_PREFLIGHT_AND_EXPLICIT_APPROVAL")
        self.assertFalse(p["safety"]["database_writes"])
        self.assertFalse(p["safety"]["qdrant_writes"])

    def test_maps_eight_fields_and_core_rows(self):
        p = build_plan(*fixture())
        t = p["target_tables"]
        self.assertEqual(t["htdoc.documents"]["row"]["document_type"], "circular")
        self.assertEqual(len(t["htdoc.document_pages"]["rows"]), 3)
        self.assertEqual(len(t["htdoc.evidence_records"]["rows"]), 19)
        self.assertEqual(len(t["htdoc.document_identifiers"]["rows"]), 2)
        self.assertEqual(len(t["htdoc.document_dates"]["rows"]), 1)
        self.assertEqual(len(t["htdoc.document_parties"]["rows"]), 2)

    def test_keeps_ocr_evidence_unverified(self):
        p = build_plan(*fixture())
        rows = p["target_tables"]["htdoc.evidence_records"]["rows"]
        self.assertTrue(all(x["verification_status"] == "unverified" for x in rows))

    def test_does_not_guess_org_or_jurisdiction_ids(self):
        p = build_plan(*fixture())
        row = p["target_tables"]["htdoc.documents"]["row"]
        self.assertIsNone(row["issuing_org_id"])
        self.assertIsNone(row["jurisdiction_id"])
        self.assertEqual(len(p["deferred_resolution"]), 4)

    def test_preserves_nine_unresolved_candidates(self):
        p = build_plan(*fixture())
        self.assertEqual(p["counts"]["unresolved_candidates"], 9)

    def test_rejects_step20b_failure(self):
        a,b,c = fixture()
        c["failures"] = ["bad"]
        with self.assertRaises(PlanError):
            build_plan(a,b,c)

    def test_rejects_source_hash_mismatch(self):
        a,b,c = fixture()
        a["postgres_records"]["document"]["source_sha256"] = "0"*64
        with self.assertRaises(PlanError):
            build_plan(a,b,c)

    def test_rejects_missing_signatory_verification(self):
        a,b,c = fixture()
        b["accepted_metadata_preview"]["signatories"]["value"][0]["verification_status"] = "OCR_DERIVED"
        with self.assertRaises(PlanError):
            build_plan(a,b,c)

if __name__ == "__main__":
    unittest.main()
