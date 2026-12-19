import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from citation_validator import validate_answer  # noqa: E402


class CitationValidatorTests(unittest.TestCase):
    def setUp(self):
        self.report = {
            "evidence": [
                {
                    "source_id": "S8",
                    "document_filename": "9. Atomic Foundations of Matter.pdf",
                    "pdf_page_number": 4,
                    "content": (
                        "Let us consider the reaction between sodium sulfate and barium chloride "
                        "to further verify this law. Activity 9.3: group activity."
                    ),
                },
                {
                    "source_id": "S10",
                    "document_filename": "9. Atomic Foundations of Matter.pdf",
                    "pdf_page_number": 5,
                    "content": (
                        "Example 9.1: In a group activity, students place 4.0 g of calcium carbonate "
                        "with 2.92 g of hydrochloric acid in a closed container. Total mass of reactants: "
                        "6.92 g. Total mass of products: 6.92 g. Mass of reactants = Mass of products. "
                        "Hence, the Law of Conservation of Mass is obeyed."
                    ),
                },
                {
                    "source_id": "S3",
                    "document_filename": "9. Atomic Foundations of Matter.pdf",
                    "pdf_page_number": 11,
                    "content": (
                        "The atomic number of sodium is 11. Its valence shell contains only one electron. "
                        "When sodium atom loses its valence electron, it becomes a positively charged "
                        "sodium cation, represented as Na+."
                    ),
                },
            ]
        }

    def test_correct_exact_quote_in_correct_source(self):
        answer = 'The example concludes: “Mass of reactants = Mass of products.” [S10]'
        result = validate_answer(self.report, answer)
        statuses = [c["status"] for u in result["units"] for c in u["checks"]]
        self.assertIn("PASS_QUOTE_MATCH", statuses)
        self.assertNotIn("FAIL_QUOTE_NOT_FOUND", statuses)

    def test_wrong_source_for_calcium_carbonate_example_is_flagged(self):
        answer = 'The calcium carbonate and hydrochloric acid example is in [S8].'
        result = validate_answer(self.report, answer)
        statuses = [c["status"] for u in result["units"] for c in u["checks"]]
        self.assertIn("REVIEW_LOW_TOPIC_OVERLAP", statuses)

    def test_quote_wrongly_attributed_to_s8_fails(self):
        answer = '“Mass of reactants = Mass of products.” [S8]'
        result = validate_answer(self.report, answer)
        statuses = [c["status"] for u in result["units"] for c in u["checks"]]
        self.assertIn("FAIL_QUOTE_NOT_FOUND", statuses)
        self.assertEqual(result["overall_status"], "FAIL")

    def test_missing_source_id_fails(self):
        answer = 'The sodium atom loses one electron. [S99]'
        result = validate_answer(self.report, answer)
        statuses = [c["status"] for u in result["units"] for c in u["checks"]]
        self.assertIn("FAIL_UNKNOWN_SOURCE", statuses)

    def test_uncited_hindi_factual_sentence_requires_review(self):
        result = validate_answer(
            self.report,
            "पानी गर्म होकर वाष्प बनता है और बादल बनते हैं।"
        )
        statuses = [
            check["status"]
            for unit in result["units"]
            for check in unit["checks"]
        ]
        self.assertIn("REVIEW_MISSING_CITATION", statuses)
        self.assertEqual(result["overall_status"], "REVIEW_REQUIRED")

    def test_hindi_sentence_boundaries_keep_citations_with_their_claim(self):
        result = validate_answer(
            self.report,
            "पानी गर्म होकर वाष्प बनता है। [S3] बादल वर्षा करते हैं।"
        )
        self.assertEqual(len(result["units"]), 2)
        self.assertEqual(result["units"][0]["citation_ids"], ["S3"])
        self.assertEqual(result["units"][1]["citation_ids"], [])
        statuses = [
            check["status"]
            for unit in result["units"]
            for check in unit["checks"]
        ]
        self.assertIn("REVIEW_MISSING_CITATION", statuses)

    def test_paraphrase_is_not_declared_semantically_verified(self):
        answer = 'Sodium loses one electron and forms Na+. [S3]'
        result = validate_answer(self.report, answer)
        self.assertFalse(result["semantic_entailment_verified"])
        statuses = [c["status"] for u in result["units"] for c in u["checks"]]
        self.assertIn("REVIEW_PARAPHRASE", statuses)


if __name__ == "__main__":
    unittest.main(verbosity=2)
