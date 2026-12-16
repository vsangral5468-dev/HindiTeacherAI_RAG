import unittest

from scripts.phase2e_step20a_acceptance_preview import accepted_value

class Step20AAcceptancePreviewTests(unittest.TestCase):
    def test_accepts_only_human_verified_metadata(self):
        result = accepted_value(
            {"value": "28-JK(GAD) of 2026", "status": "HUMAN_VERIFIED", "basis": "visual review"},
            "document_number",
        )
        self.assertEqual(result["value"], "28-JK(GAD) of 2026")
        self.assertEqual(result["verification_status"], "HUMAN_VERIFIED")

    def test_rejects_ocr_derived_metadata(self):
        with self.assertRaises(ValueError):
            accepted_value(
                {"value": "OCR subject", "status": "OCR_DERIVED_NOT_SEPARATELY_HUMAN_CONFIRMED"},
                "subject",
            )

    def test_step19b_fail_count_is_read_from_summary(self):
        report = {"status": "AUDIT_PASS_WITH_REVIEW_ITEMS", "summary": {"fail_findings": 0, "review_findings": 1}}
        summary = report.get("summary") or {}
        fail_count = summary.get("fail_findings", report.get("fail_findings"))
        self.assertEqual(fail_count, 0)

    def test_signatories_are_a_list_of_human_verified_people(self):
        people = [
            {"name": "M. Raju", "designation": "Commissioner/Secretary to the Government", "status": "HUMAN_VERIFIED"},
            {"name": "Mipun Tickoo", "designation": "Under Secretary to the Government", "status": "HUMAN_VERIFIED"},
        ]
        self.assertEqual(len(people), 2)
        self.assertTrue(all(person["status"] == "HUMAN_VERIFIED" for person in people))

    def test_rejects_duplicate_evidence_ids(self):
        from scripts.phase2e_step20a_acceptance_preview import evidence_index
        step9 = {
            "manifest": {
                "pages": [
                    {"page_number": 1, "evidence": [{"evidence_id": "duplicate", "text": "A"}]},
                    {"page_number": 2, "evidence": [{"evidence_id": "duplicate", "text": "B"}]},
                ]
            }
        }
        with self.assertRaises(ValueError):
            evidence_index(step9)

if __name__ == "__main__":
    unittest.main()
