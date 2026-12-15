import unittest
from scripts.phase2e_step21a1_postgres_plan import build_plan, PlanError, EXPECTED_SHA

def fixture():
    sha=EXPECTED_SHA
    pages=[{"page_number":n,"page_label":str(n),"extracted_text":f"page {n}","page_metadata":{}} for n in (1,2,3)]
    evid=[]
    source=[
      ("e1",1,"Circular No. 28-JK(GAD) of 2026, Dated 01.12.2026"),
      ("e2",1,"Dated 01.12.2026"),("e3",2,"Dated 01.12.2026"),("e4",2,"No. GAD-SERV0KAS/43/2021")]
    source += [(f"e{i}",3 if i>16 else 1,f"evidence {i}") for i in range(5,20)]
    for eid,pn,txt in source:
        evid.append({"evidence_id":eid,"page_number":pn,"evidence_type":"ocr_text","evidence_text":txt,
          "verification_status":"unverified","provenance":{"locator":{"extra":{"bbox":[1,2,3,4]}}}})
    doc={"stable_key":f"sha256:{sha}","title":"show order.pdf","document_type":"unknown",
      "source_sha256":sha,"source_filename":"show order.pdf","page_count":3,"metadata":{}}
    step9={"postgres_records":{"document":doc,"pages":pages,"evidence":evid}}
    accepted={
      "document_type":{"value":"circular","verification_status":"HUMAN_VERIFIED"},
      "document_number":{"value":"28-JK(GAD) of 2026","verification_status":"HUMAN_VERIFIED"},
      "document_date":{"value":"01.12.2026","normalized_iso_date":"2026-12-01","verification_status":"HUMAN_VERIFIED"},
      "file_number":{"value":"GAD-SERV0KAS/43/2021","verification_status":"HUMAN_VERIFIED"},
      "issuing_authority":{"value":"Government of Jammu and Kashmir, General Administration Department (Services)","verification_status":"HUMAN_VERIFIED"},
      "issuing_office":{"value":"Civil Secretariat, Jammu","verification_status":"HUMAN_VERIFIED"},
      "jurisdiction":{"value":"Jammu and Kashmir","verification_status":"HUMAN_VERIFIED"},
      "signatories":{"value":[
        {"name":"M. Raju","designation":"Commissioner/Secretary","verification_status":"HUMAN_VERIFIED"},
        {"name":"Mipun Tickoo","designation":"Under Secretary","verification_status":"HUMAN_VERIFIED"}],
        "verification_status":"HUMAN_VERIFIED"}}
    dispositions=[
      {"evidence_id":"e1","page_number":1,"role":"PRIMARY_COMPOSITE_CIRCULAR_NUMBER_AND_DATE_SUPPORT"},
      {"evidence_id":"e2","page_number":1,"role":"REDUNDANT_DATE_SEGMENTATION_NOT_PRIMARY_SUPPORT"},
      {"evidence_id":"e3","page_number":2,"role":"REPEATED_DOCUMENT_DATE"},
      {"evidence_id":"e4","page_number":2,"role":"FILE_NUMBER"}]
    a={"schema":"phase2e-step20a-metadata-acceptance-preview-v1","status":"PREVIEW_READY_REQUIRES_HUMAN_APPROVAL",
       "source_document":{"filename":"show order.pdf","sha256":sha,"source_unchanged":True},
       "accepted_metadata_preview":accepted,"evidence_dispositions":dispositions}
    b={"schema":"phase2e-step20b-acceptance-reconciliation-v1","status":"RECONCILIATION_PASS_WITH_REVIEW_ITEMS",
       "failures":[],"decision":"NOT_COMMITTED_REQUIRES_EXPLICIT_USER_APPROVAL",
       "safety":{"database_connections":False,"database_writes":False,"qdrant_connections":False,
        "qdrant_writes":False,"ocr_execution":False,"source_report_modification":False,
        "metadata_committed":False,"explicit_approval_required":True},
       "unresolved_candidates":[{"disposition":"REMAINS_REVIEW_REQUIRED"} for _ in range(9)]}
    return step9,a,b

class Step21A1Tests(unittest.TestCase):
    def test_all_evidence_rows_have_required_document_fk_resolution(self):
        p=build_plan(*fixture())
        rows=p["target_tables"]["htdoc.evidence_records"]["rows"]
        self.assertEqual(len(rows),19)
        self.assertTrue(all(r["document_id"]=="RESOLVE_FROM_UPSERTED_DOCUMENT" for r in rows))
    def test_all_evidence_rows_resolve_page_fk_by_page_number(self):
        p=build_plan(*fixture())
        self.assertTrue(all(r["page_id_resolution"]=="RESOLVE_FROM_INSERTED_DOCUMENT_PAGE_BY_PAGE_NUMBER"
                            for r in p["target_tables"]["htdoc.evidence_records"]["rows"]))
    def test_keeps_all_ocr_evidence_unverified(self):
        p=build_plan(*fixture())
        self.assertTrue(all(r["verification_status"]=="unverified"
                            for r in p["target_tables"]["htdoc.evidence_records"]["rows"]))
    def test_never_authorizes_writes(self):
        p=build_plan(*fixture())
        self.assertFalse(p["safety"]["database_writes"])
        self.assertFalse(p["safety"]["qdrant_writes"])
        self.assertEqual(p["decision"],"NO_DATABASE_WRITE_AUTHORIZED")
    def test_rejects_nonhuman_verified_signatory(self):
        a,b,c=fixture()
        a_sign=b["accepted_metadata_preview"]["signatories"]["value"][0]
        a_sign["verification_status"]="OCR_DERIVED"
        with self.assertRaises(PlanError): build_plan(a,b,c)
    def test_rejects_step20b_failures(self):
        a,b,c=fixture(); c["failures"]=["failure"]
        with self.assertRaises(PlanError): build_plan(a,b,c)
    def test_rejects_wrong_source_sha(self):
        a,b,c=fixture(); a["postgres_records"]["document"]["source_sha256"]="0"*64
        with self.assertRaises(PlanError): build_plan(a,b,c)
    def test_preserves_unresolved_candidates(self):
        p=build_plan(*fixture())
        self.assertEqual(p["counts"]["unresolved_candidates"],9)
if __name__=="__main__": unittest.main()
