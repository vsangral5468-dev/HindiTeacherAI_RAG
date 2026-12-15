import unittest

from scripts.phase2e_step14_metadata_candidates import extract_candidates


def sample_report(text):
    evidence = {
        "evidence_id": "00000000-0000-4000-8000-000000000001",
        "text": text,
    }
    return {
        "source": {"path": "synthetic.pdf", "sha256": "abc", "unchanged": True},
        "manifest": {
            "document": {
                "stable_key": "sha256:synthetic",
                "title": "Synthetic order",
                "document_type": "unknown",
                "language_code": "und",
            },
            "pages": [{
                "page_number": 1,
                "page_text": text,
                "evidence": [evidence],
            }],
        },
    }


class Step14MetadataCandidateTests(unittest.TestCase):
    def test_english_order_number_subject_and_date(self):
        report = sample_report(
            "GOVERNMENT OF INDIA\n"
            "Government Order No. 42/2026\n"
            "Date: 08/12/2026\n"
            "Subject: Appointment of committee\n"
            "Government Order"
        )
        result = extract_candidates(report)
        candidates = result["candidate_metadata"]
        identifiers = candidates["identifier_candidates"]
        self.assertTrue(any("42/2026" in x["candidate_value"] for x in identifiers))
        self.assertTrue(candidates["date_candidates"])
        self.assertTrue(candidates["subject_candidates"])
        self.assertTrue(candidates["jurisdiction_candidates"])
        self.assertTrue(all(x["review_status"] == "unconfirmed" for x in identifiers))

    def test_hindi_identifier_and_date(self):
        report = sample_report("शासनादेश संख्या १२३/२०२६\nदिनांक ०८/१२/२०२६\nभारत सरकार")
        result = extract_candidates(report)
        candidates = result["candidate_metadata"]
        self.assertTrue(any(x["field"].endswith("government_order_hindi")
                            for x in candidates["identifier_candidates"]))
        self.assertTrue(candidates["date_candidates"])
        self.assertEqual(candidates["language_profile"]["candidate_language"], "hi")

    def test_language_is_candidate_only_and_original_metadata_not_mutated(self):
        report = sample_report("भारत सरकार शासनादेश संख्या १२३/२०२६")
        result = extract_candidates(report)
        self.assertEqual(result["document_identity"]["existing_language_code"], "und")
        self.assertEqual(result["candidate_metadata"]["language_profile"]["review_status"], "unconfirmed")

    def test_no_metadata_is_auto_confirmed_or_written(self):
        result = extract_candidates(sample_report("Some unlabelled text only"))
        self.assertTrue(result["summary"]["all_candidates_unconfirmed"])
        self.assertFalse(result["execution"]["postgresql_written"])
        self.assertFalse(result["execution"]["qdrant_written"])
        self.assertFalse(result["execution"]["ocr_executed"])

    def test_document_type_candidate_is_not_authoritative(self):
        result = extract_candidates(sample_report("NOTIFICATION No. 7/2026"))
        items = result["candidate_metadata"]["document_type_candidates"]
        self.assertTrue(any(x["candidate_value"] == "notification" for x in items))
        self.assertTrue(all(x["review_status"] == "unconfirmed" for x in items))


if __name__ == "__main__":
    unittest.main()
