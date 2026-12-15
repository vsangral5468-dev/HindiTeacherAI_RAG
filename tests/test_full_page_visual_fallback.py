from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.rag_v2 import config
from src.rag_v2.build_visual_jobs import build_full_page_fallback_job
from src.rag_v2.run_visual_captioning import _build_user_prompt


class FullPageVisualFallbackTests(unittest.TestCase):
    def test_verified_render_produces_full_page_qwen_job(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image = root / "data" / "processed_documents" / "render_first_v2" / "DOC_TEST" / "pages" / "page_0001.png"
            metadata_path = image.with_suffix(".json")
            image.parent.mkdir(parents=True)
            image_bytes = b"verified-full-page-image"
            image.write_bytes(image_bytes)
            image_sha = hashlib.sha256(image_bytes).hexdigest()
            source_sha = "a" * 64
            metadata = {
                "document_id": "DOC_TEST",
                "document_filename": "test.pdf",
                "source_pdf_sha256": source_sha,
                "pdf_page_number": 1,
                "page_rect_points": [0, 0, 595, 842],
                "render": {
                    "image_sha256": image_sha,
                    "image_width_px": 2480,
                    "image_height_px": 3508,
                    "dpi": 300,
                },
            }
            metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
            relative_image = image.relative_to(root).as_posix()
            relative_metadata = metadata_path.relative_to(root).as_posix()
            render_manifest = {
                "document_id": "DOC_TEST",
                "source_pdf_sha256": source_sha,
                "pages": {
                    "1": {
                        "status": "completed",
                        "image_path": relative_image,
                        "metadata_path": relative_metadata,
                        "image_sha256": image_sha,
                    }
                },
            }

            with patch.object(config, "PROJECT_ROOT", root):
                job, status = build_full_page_fallback_job(
                    "DOC_TEST", "test.pdf", source_sha, 1,
                    render_manifest, "Page context from native text",
                )

        self.assertEqual(status, "ok")
        self.assertIsNotNone(job)
        assert job is not None
        self.assertEqual(job["region_id"], "fullpage")
        self.assertEqual(job["visual_scope"], "full_page")
        self.assertEqual(job["crop_sha256"], image_sha)
        self.assertEqual(job["candidate_visual_role"], "full_page_fallback")
        prompt = _build_user_prompt(job)
        self.assertIn("Analyze this textbook page as a whole.", prompt)

    def test_source_hash_mismatch_rejects_full_page_fallback(self) -> None:
        job, status = build_full_page_fallback_job(
            "DOC_TEST",
            "test.pdf",
            "a" * 64,
            1,
            {"source_pdf_sha256": "b" * 64, "pages": {}},
            "",
        )
        self.assertIsNone(job)
        self.assertEqual(status, "source_hash_mismatch")

    def test_existing_region_prompt_text_is_unchanged(self) -> None:
        prompt = _build_user_prompt({
            "document_id": "DOC_TEST",
            "pdf_page_number": 1,
            "region_id": "abc123",
        })
        self.assertIn("Analyze this textbook visual region.", prompt)


if __name__ == "__main__":
    unittest.main()
