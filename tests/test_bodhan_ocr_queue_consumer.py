from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

RENDER_FIRST_ROOT = Path(__file__).resolve().parents[1] / "src" / "render_first_v2"
sys.path.insert(0, str(RENDER_FIRST_ROOT))

import ocr_visual_regions  # noqa: E402


class BodhanOCRQueueConsumerTests(unittest.TestCase):
    def _fixture(self, root: Path):
        source = root / "source.pdf"
        source.write_bytes(b"source-pdf")
        source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
        crop = root / "crop.png"
        crop.write_bytes(b"region-crop")
        crop_sha = hashlib.sha256(crop.read_bytes()).hexdigest()
        analysis = root / "analysis.json"
        analysis_data = {
            "document_id": "DOC_TEST",
            "pdf_page_number": 1,
            "source_pdf_sha256": source_sha,
            "region_id": "region-001",
            "region_sequence": 1,
            "analysis_id": "analysis-001",
            "crop_sha256": crop_sha,
            "geometry": {"bbox_crop_points": [1, 2, 100, 120]},
            "text_association": {"inside_text": ""},
        }
        analysis.write_text(json.dumps(analysis_data), encoding="utf-8")
        analysis_sha = hashlib.sha256(analysis.read_bytes()).hexdigest()
        queue = root / "ocr_jobs.jsonl"
        row = {
            "job_id": "DOC_TEST:p0001:rregion-001:ocr",
            "document_id": "DOC_TEST",
            "document_filename": "test.pdf",
            "source_pdf_sha256": source_sha,
            "pdf_page_number": 1,
            "region_id": "region-001",
            "candidate_visual_role": "raster_visual_candidate",
            "crop_path": str(crop),
            "crop_sha256": crop_sha,
            "analysis_path": str(analysis),
            "analysis_sha256": analysis_sha,
            "analysis_id": "analysis-001",
            "region_sequence": 1,
            "status": "pending_targeted_ocr",
        }
        queue.write_text(json.dumps(row) + "\n", encoding="utf-8")
        document = {
            "id": "DOC_TEST",
            "filename": "test.pdf",
            "sha256": source_sha,
            "pdf_path": source,
        }
        return queue, document, crop, crop_sha

    def test_queue_document_ids_are_unique_and_support_government_ids(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            queue = Path(temp) / "ocr_jobs.jsonl"
            queue.write_text(
                json.dumps({"document_id": "GOV_DOC_001"}) + "\\n"
                + json.dumps({"document_id": "GOV_DOC_002"}) + "\\n"
                + json.dumps({"document_id": "GOV_DOC_001"}) + "\\n",
                encoding="utf-8",
            )
            self.assertEqual(
                ocr_visual_regions.queue_document_ids(queue),
                ["GOV_DOC_001", "GOV_DOC_002"],
            )

    def test_valid_rag_queue_row_becomes_bodhan_target(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            queue, document, crop, crop_sha = self._fixture(root)
            with patch.object(ocr_visual_regions, "PROJECT_ROOT", root):
                targets, counts = ocr_visual_regions.collect_queued_targets(
                    queue, {"DOC_TEST": document}, {"DOC_TEST": [1]}
                )

        self.assertEqual(len(targets), 1)
        self.assertEqual(targets[0]["region_id"], "region-001")
        self.assertEqual(targets[0]["crop_absolute_path"], crop)
        self.assertEqual(targets[0]["crop_sha256"], crop_sha)
        self.assertTrue(targets[0]["ocr_may_be_needed"])
        self.assertEqual(counts["DOC_TEST"]["ocr_recommended"], 1)

    def test_changed_crop_is_rejected_before_ocr(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            queue, document, crop, _ = self._fixture(root)
            crop.write_bytes(b"changed-after-queue")
            with patch.object(ocr_visual_regions, "PROJECT_ROOT", root):
                with self.assertRaisesRegex(RuntimeError, "crop SHA-256 mismatch"):
                    ocr_visual_regions.collect_queued_targets(
                        queue, {"DOC_TEST": document}, {"DOC_TEST": [1]}
                    )


if __name__ == "__main__":
    unittest.main()
