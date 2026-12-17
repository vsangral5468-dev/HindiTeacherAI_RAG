import unittest
from pathlib import Path

from scripts.phase2e_step22b_import_visual_evidence import (
    _record_to_evidence,
    _stable_evidence_id,
    _visual_text,
)


class VisualEvidenceImportTests(unittest.TestCase):
    def test_visual_description_preserves_figure_labels_and_relationships(self):
        record = {
            "document_id": "sha256:abc",
            "source_pdf_sha256": "abc",
            "pdf_page_number": 4,
            "region_id": "r-01",
            "crop_sha256": "def",
            "model": "qwen3.5-9b",
            "prompt_version": "v1",
            "visual": {
                "visual_summary": "A water cycle diagram.",
                "objects": ["cloud", "river"],
                "observed_labels": ["evaporation"],
                "relationships": ["water rises from river to cloud"],
                "scientific_explanation": "Heat drives evaporation.",
                "uncertainties": ["small label unclear"],
            },
            "page_context": "Chapter on water.",
        }
        row = _record_to_evidence(record, "visual_description", Path("visual.json"))
        self.assertEqual(row["evidence_type"], "visual_description")
        self.assertIn("evaporation", row["evidence_text"])
        self.assertIn("water rises", row["evidence_text"])
        self.assertEqual(row["verification_status"], "unverified")
        self.assertEqual(row["provenance"]["vision_model"], "qwen3.5-9b")

    def test_visual_ocr_is_kept_as_separate_evidence_type(self):
        record = {
            "document_id": "sha256:abc",
            "source_pdf_sha256": "abc",
            "pdf_page_number": 2,
            "region_id": "r-02",
            "crop_sha256": "ghi",
            "engine": "Bodhan IndicOCR",
            "recognized_text": "भारत सरकार",
            "raw_result": {"blocks": [{"text": "भारत सरकार", "conf": 0.91}]},
            "ocr_may_be_needed": True,
        }
        row = _record_to_evidence(record, "visual_ocr_text", Path("region.ocr.json"))
        self.assertEqual(row["evidence_type"], "visual_ocr_text")
        self.assertEqual(row["evidence_text"], "भारत सरकार")
        self.assertEqual(row["confidence"], 0.91)

    def test_evidence_ids_are_deterministic_and_type_specific(self):
        first = _stable_evidence_id("doc", "visual_description", 1, "r1", "hash")
        second = _stable_evidence_id("doc", "visual_description", 1, "r1", "hash")
        ocr = _stable_evidence_id("doc", "visual_ocr_text", 1, "r1", "hash")
        self.assertEqual(first, second)
        self.assertNotEqual(first, ocr)

    def test_visual_summary_is_required(self):
        with self.assertRaises(ValueError):
            _visual_text({"visual": {}})


if __name__ == "__main__":
    unittest.main()
