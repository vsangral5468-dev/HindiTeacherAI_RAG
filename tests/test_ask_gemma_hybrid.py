import json
import tempfile
import unittest
from pathlib import Path

from src.rag_v2.ask_gemma import (
    build_messages,
    normalise_retrieval_results,
    save_report,
    validate_generated_answer,
)


class HybridGemmaIntegrationTests(unittest.TestCase):
    def test_hybrid_result_becomes_citable_source_with_provenance(self):
        rows = [{
            "stable_chunk_key": "stable-001",
            "rrf_score": 0.03,
            "retrieval_channels": ["lexical", "dense"],
            "lexical": {
                "content": "भारत की राजधानी नई दिल्ली है।",
                "document_id": "doc-1",
                "document_filename": "भारत.pdf",
                "page_number": 4,
                "evidence_type": "native_text",
                "language_code": "hi",
                "verification_status": "unverified",
            },
            "dense": {"content": "भारत की राजधानी नई दिल्ली है।"},
        }]
        evidence = normalise_retrieval_results(rows)
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0]["source_id"], "S1")
        self.assertEqual(evidence[0]["document_filename"], "भारत.pdf")
        self.assertEqual(evidence[0]["pdf_page_number"], 4)
        self.assertEqual(evidence[0]["language_code"], "hi")
        self.assertEqual(evidence[0]["stable_chunk_key"], "stable-001")

    def test_visual_region_id_is_recovered_from_field_path(self):
        rows = [{
            "stable_chunk_key": "visual-001",
            "rrf_score": 0.02,
            "retrieval_channels": ["dense"],
            "dense": {
                "content": "चित्र में जल चक्र दिखाया गया है।",
                "document_filename": "Science.pdf",
                "page_number": 9,
                "evidence_type": "visual_description",
                "field_path": "visual_region:r-09",
                "provenance": {},
            },
        }]
        evidence = normalise_retrieval_results(rows)
        self.assertEqual(evidence[0]["region_id"], "r-09")

    def test_generation_prompt_requires_exact_run_local_source_ids(self):
        messages = build_messages(
            "जल चक्र क्या है?",
            "[S1 | Science.pdf | PDF page 9]\nजल चक्र का चित्र।",
        )
        self.assertIn("Every factual sentence", messages[0]["content"])
        self.assertIn("[S1]", messages[0]["content"])

    def test_unknown_citation_is_a_hard_failure(self):
        evidence = [{
            "source_id": "S1",
            "document_filename": "Science.pdf",
            "pdf_page_number": 9,
            "content": "जल चक्र में पानी वाष्प बनता है।",
        }]
        result = validate_generated_answer(evidence, "पानी वाष्प बनता है। [S99]")
        self.assertEqual(result["overall_status"], "FAIL")

    def test_paraphrase_is_review_not_false_semantic_approval(self):
        evidence = [{
            "source_id": "S1",
            "document_filename": "Science.pdf",
            "pdf_page_number": 9,
            "content": "जल गर्म होकर वाष्प बनता है।",
        }]
        result = validate_generated_answer(evidence, "गर्मी से पानी वाष्प बन जाता है। [S1]")
        self.assertEqual(result["overall_status"], "REVIEW_REQUIRED")
        self.assertFalse(result["semantic_entailment_verified"])

    def test_provenance_pass_never_claims_semantic_answer_approval(self):
        evidence = [{
            "source_id": "S1",
            "document_filename": "Science.pdf",
            "pdf_page_number": 9,
            "content": "जल गर्म होकर वाष्प बनता है।",
        }]
        answer = "“जल गर्म होकर वाष्प बनता है।” [S1]"
        validation = validate_generated_answer(evidence, answer)
        with tempfile.TemporaryDirectory() as folder:
            report_path = Path(folder) / "answer.json"
            saved, validation_path = save_report(
                report_path, "जल चक्र?", "gemma3:4b",
                answer, evidence, validation,
            )
            report = json.loads(saved.read_text(encoding="utf-8"))
            self.assertTrue(report["provenance_checks_passed"])
            self.assertFalse(report["answer_approved"])
            self.assertEqual(
                report["answer_release_status"],
                "PROVENANCE_ONLY_NOT_APPROVED",
            )
            self.assertTrue(validation_path.is_file())

    def test_exact_quote_can_pass_provenance_gate(self):
        evidence = [{
            "source_id": "S1",
            "document_filename": "Science.pdf",
            "pdf_page_number": 9,
            "content": "जल गर्म होकर वाष्प बनता है।",
        }]
        result = validate_generated_answer(evidence, "“जल गर्म होकर वाष्प बनता है।” [S1]")
        self.assertEqual(result["overall_status"], "PROVENANCE_CHECKS_PASSED")


if __name__ == "__main__":
    unittest.main()
