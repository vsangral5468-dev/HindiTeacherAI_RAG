import unittest
from scripts.phase2e_step20b_acceptance_reconciliation import reconcile

def sample():
    ids = [
        ("e1", 1, "PRIMARY_COMPOSITE_CIRCULAR_NUMBER_AND_DATE_SUPPORT"),
        ("e2", 1, "REDUNDANT_DATE_SEGMENTATION_NOT_PRIMARY_SUPPORT"),
        ("e3", 2, "REPEATED_DOCUMENT_DATE"),
        ("e4", 2, "FILE_NUMBER"),
    ]
    return {
        "schema": "phase2e-step20a-metadata-acceptance-preview-v1",
        "status": "PREVIEW_READY_REQUIRES_HUMAN_APPROVAL",
        "source_document": {"filename": "show order.pdf", "sha256": "a"*64, "source_unchanged": True},
        "accepted_metadata_preview": {
            "document_type": {"value":"circular","verification_status":"HUMAN_VERIFIED","supporting_evidence_ids":[]},
            "document_number": {"value":"28-JK(GAD) of 2026","verification_status":"HUMAN_VERIFIED","supporting_evidence_ids":["e1"]},
            "document_date": {"value":"01.12.2026","verification_status":"HUMAN_VERIFIED","supporting_evidence_ids":["e1","e3"]},
            "file_number": {"value":"GAD-SERV0KAS/43/2021","verification_status":"HUMAN_VERIFIED","supporting_evidence_ids":["e4"]},
            "issuing_authority": {"value":"Government of Jammu and Kashmir","verification_status":"HUMAN_VERIFIED","supporting_evidence_ids":[]},
            "issuing_office": {"value":"Civil Secretariat, Jammu","verification_status":"HUMAN_VERIFIED","supporting_evidence_ids":[]},
            "jurisdiction": {"value":"Jammu and Kashmir","verification_status":"HUMAN_VERIFIED","supporting_evidence_ids":[]},
            "signatories": {"value":[{"name":"M. Raju","designation":"Secretary","verification_status":"HUMAN_VERIFIED"}],"verification_status":"HUMAN_VERIFIED","supporting_evidence_ids":[]},
        },
        "evidence_dispositions": [{"evidence_id":i,"page_number":p,"role":r} for i,p,r in ids],
        "unresolved_candidates":[{"disposition":"REMAINS_REVIEW_REQUIRED","link_status":"NO_MATCH_REVIEW_REQUIRED"} for _ in range(9)],
        "counts":{"step9_evidence_records":19,"step16b_candidates":29,"step16b_unresolved_candidates":9,"step18_human_verified_fields":8,"step18_evidence_dispositions_reconciled":4},
        "excluded_metadata":{"subject":{"status":"OCR_DERIVED_NOT_SEPARATELY_HUMAN_CONFIRMED"},"referenced_document":{"is_current_document_identifier":False}},
        "persistence":{"database_writes":False,"qdrant_writes":False,"metadata_committed":False,"approval_required":True},
        "lineage":{"step9_sha256":"b"*64,"step16b_sha256":"c"*64,"step18_sha256":"d"*64,"step19b_sha256":"e"*64,"step19b_status":"AUDIT_PASS_WITH_REVIEW_ITEMS","step19b_review_findings":1},
    }

class Step20BTests(unittest.TestCase):
    def test_valid_preview_reconciles_without_committing(self):
        result = reconcile(sample())
        self.assertEqual(result["status"], "RECONCILIATION_PASS_WITH_REVIEW_ITEMS")
        self.assertFalse(result["safety"]["database_writes"])
        self.assertEqual(len(result["unresolved_candidates"]), 9)

    def test_rejects_non_human_verified_field(self):
        data = sample()
        data["accepted_metadata_preview"]["document_date"]["verification_status"] = "OCR_DERIVED"
        self.assertEqual(reconcile(data)["status"], "RECONCILIATION_FAIL")

    def test_rejects_evidence_id_not_in_dispositions(self):
        data = sample()
        data["accepted_metadata_preview"]["document_number"]["supporting_evidence_ids"] = ["missing"]
        self.assertEqual(reconcile(data)["status"], "RECONCILIATION_FAIL")

    def test_rejects_changed_source(self):
        data = sample()
        data["source_document"]["source_unchanged"] = False
        self.assertEqual(reconcile(data)["status"], "RECONCILIATION_FAIL")

    def test_rejects_missing_unresolved_candidate(self):
        data = sample()
        data["unresolved_candidates"].pop()
        self.assertEqual(reconcile(data)["status"], "RECONCILIATION_FAIL")

    def test_rejects_any_persistence_flag_enabled(self):
        data = sample()
        data["persistence"]["database_writes"] = True
        self.assertEqual(reconcile(data)["status"], "RECONCILIATION_FAIL")

    def test_requires_human_verified_signatories(self):
        data = sample()
        data["accepted_metadata_preview"]["signatories"]["value"][0]["verification_status"] = "OCR_DERIVED"
        self.assertEqual(reconcile(data)["status"], "RECONCILIATION_FAIL")

if __name__ == "__main__":
    unittest.main()
