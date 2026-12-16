import unittest

from citation_quality_validator_v2 import extract_answer_claims, evaluate_claim, check_answer_report_pair


class CitationQualityValidatorV2Tests(unittest.TestCase):
    def test_accepts_parenthetical_source_id_used_by_gemma(self):
        claims, _ = extract_answer_claims("The passage describes the reaction. (S3)")
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0]["citation_ids"], ["S3"])

    def test_accepts_bracket_source_id(self):
        claims, _ = extract_answer_claims("Mass is conserved in the reaction. [S10]")
        self.assertEqual(claims[0]["citation_ids"], ["S10"])

    def test_accepts_multiple_sources_in_one_marker(self):
        claims, _ = extract_answer_claims("The evidence supports the result. [S3, S10]")
        self.assertEqual(claims[0]["citation_ids"], ["S10", "S3"])

    def test_flags_wrong_source_candidate_when_uncited_source_supports(self):
        claim = {"claim_id": "C1", "claim_text": "Claim", "citation_ids": ["S8"], "factual_candidate": True}
        scores = [
            {"source_id": "S8", "entailment": 0.12, "neutral": 0.80, "contradiction": 0.08},
            {"source_id": "S10", "entailment": 0.91, "neutral": 0.06, "contradiction": 0.03},
        ]
        result = evaluate_claim(claim, scores, {"S8", "S10"})
        self.assertEqual(result["verdict"], "WRONG_SOURCE_CANDIDATE")
        self.assertEqual(result["best_uncited_alternative"]["source_id"], "S10")

    def test_accepts_supported_cited_source_even_if_another_source_also_supports(self):
        claim = {"claim_id": "C1", "claim_text": "Claim", "citation_ids": ["S10"], "factual_candidate": True}
        scores = [
            {"source_id": "S10", "entailment": 0.88, "neutral": 0.08, "contradiction": 0.04},
            {"source_id": "S8", "entailment": 0.83, "neutral": 0.12, "contradiction": 0.05},
        ]
        result = evaluate_claim(claim, scores, {"S8", "S10"})
        self.assertEqual(result["verdict"], "SUPPORTED")

    def test_flags_unknown_source_id(self):
        claim = {"claim_id": "C1", "claim_text": "Claim", "citation_ids": ["S99"], "factual_candidate": True}
        result = evaluate_claim(claim, [], {"S1", "S10"})
        self.assertEqual(result["verdict"], "INVALID_SOURCE_ID")

    def test_preflight_detects_answer_report_page_mapping_mismatch(self):
        answer = "CITATION KEY\nSourceID : S3\nPage : 5\nFilename : 9. Atomic Foundations of Matter.pdf\nContent : example text\n"
        evidence = [{"source_id": "S3", "pdf_page_number": 11, "document_filename": "9. Atomic Foundations of Matter.pdf", "content": "text"}]
        result = check_answer_report_pair(answer, evidence)
        self.assertEqual(result["status"], "INPUT_PAIR_MISMATCH")
        self.assertEqual(result["mismatches"][0]["reason"], "PAGE_MAPPING_MISMATCH")

    def test_preflight_accepts_matching_source_key(self):
        answer = "CITATION KEY\nSourceID : S10\nPage : 5\nFilename : 9. Atomic Foundations of Matter.pdf\nContent : example text\n"
        evidence = [{"source_id": "S10", "pdf_page_number": 5, "document_filename": "9. Atomic Foundations of Matter.pdf", "content": "text"}]
        result = check_answer_report_pair(answer, evidence)
        self.assertEqual(result["status"], "SOURCE_KEY_MATCHED_REPORT")


if __name__ == "__main__":
    unittest.main(verbosity=2)
