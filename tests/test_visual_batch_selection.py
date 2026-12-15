import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.rag_v2 import run_visual_captioning as runner
from src.rag_v2 import build_index_corpus as corpus_builder
from src.rag_v2.common import write_json


class PendingBatchSelectionTests(unittest.TestCase):
    def test_limit_applies_to_pending_after_existing_complete_jobs(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with patch.object(runner.config, "VISUAL_EVIDENCE_DIR", root):
                jobs = []
                for i in range(1, 7):
                    job = {
                        "job_id": f"DOC:p0001:r{i}", "document_id": "DOC",
                        "pdf_page_number": 1, "region_id": f"r{i}",
                        "crop_sha256": f"sha{i}"
                    }
                    jobs.append(job)
                    if i <= 2:
                        out = root / "DOC" / "page_0001" / f"region_r{i}.json"
                        write_json(out, {
                            "status": "complete",
                            "crop_sha256": f"sha{i}",
                            "configured_model": runner.config.VISION_MODEL,
                            "prompt_version": runner.PROMPT_VERSION,
                        })
                selected, existing, scoped = runner._select_pending_jobs(jobs, 3)
                self.assertEqual(existing, 2)
                self.assertEqual(scoped, 6)
                self.assertEqual([x["region_id"] for x in selected], ["r3", "r4", "r5"])
                selected2, existing2, scoped2 = runner._select_pending_jobs(jobs, 3)
                self.assertEqual(existing2, 2)
                self.assertEqual([x["region_id"] for x in selected2], ["r3", "r4", "r5"])

    def test_4b_complete_record_does_not_satisfy_9b_job(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            job = {
                "job_id": "DOC:p0001:r1",
                "document_id": "DOC",
                "pdf_page_number": 1,
                "region_id": "r1",
                "crop_sha256": "same-crop",
            }
            output = root / "DOC" / "page_0001" / "region_r1.json"
            with patch.object(runner.config, "VISUAL_EVIDENCE_DIR", root), \
                 patch.object(runner.config, "VISION_MODEL", "qwen3.5-9b"):
                write_json(output, {
                    "status": "complete",
                    "crop_sha256": "same-crop",
                    "model": "qwen3.5-4b",
                    "configured_model": "qwen3.5-4b",
                    "prompt_version": "qwen-visual-evidence-v1.0-hotfix2",
                })
                self.assertFalse(runner._is_matching_complete(job))

                write_json(output, {
                    "status": "complete",
                    "crop_sha256": "same-crop",
                    "model": "qwen3.5-9b",
                    "configured_model": "qwen3.5-9b",
                    "prompt_version": runner.PROMPT_VERSION,
                })
                self.assertTrue(runner._is_matching_complete(job))
    def test_document_page_filters_are_applied_before_limit(self):
        jobs = [
            {"document_id": "A", "pdf_page_number": 1, "region_id": "a"},
            {"document_id": "B", "pdf_page_number": 2, "region_id": "b"},
            {"document_id": "B", "pdf_page_number": 3, "region_id": "c"},
        ]
        with patch.object(runner, "_is_matching_complete", return_value=False):
            selected, existing, scoped = runner._select_pending_jobs(jobs, 5, "B", 3)
        self.assertEqual(scoped, 1)
        self.assertEqual(selected[0]["region_id"], "c")

    def test_prompt_literal_json_braces_remain_valid(self):
        prompt = runner._build_user_prompt({
            "document_id": "DOC", "pdf_page_number": 12, "region_id": "r1",
            "document_filename": "sample.pdf", "candidate_visual_role": "mixed",
            "page_context": "context"
        })
        self.assertIn('"visual_summary"', prompt)
        self.assertIn("Document ID: DOC", prompt)


    def test_index_corpus_respects_review_exclusion(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            text_chunks = root / "text_chunks.jsonl"
            visual_dir = root / "visual_evidence"
            review_file = root / "visual_evidence_review.json"
            render_dir = root / "render_first_v2"
            report_dir = root / "reports"
            output_file = root / "index_corpus.jsonl"
            visual_dir.mkdir()
            render_dir.mkdir()
            report_dir.mkdir()
            text_chunks.write_text(json.dumps({
                "record_id": "text-1", "evidence_type": "native_text",
                "content": "Chlorine gains an electron.", "embedding_text": "Chlorine gains an electron.",
                "metadata": {"document_id": "DOC"}
            }) + "\n", encoding="utf-8")
            for region_id, summary in [("header", "Decorative chapter title banner."), ("diagram", "A chloride ion forms by gaining an electron.")]:
                folder = visual_dir / "DOC" / "page_0012"
                folder.mkdir(parents=True, exist_ok=True)
                (folder / f"region_{region_id}.json").write_text(json.dumps({
                    "status": "complete", "document_id": "DOC", "pdf_page_number": 12,
                    "region_id": region_id, "visual": {"visual_summary": summary},
                    "page_context": "Chlorine gains an electron."
                }), encoding="utf-8")
            review_file.write_text(json.dumps({"decisions": [{
                "document_id": "DOC", "pdf_page_number": 12, "region_id": "header",
                "decision": "exclude_from_semantic_index", "reason": "Decorative header"
            }]}), encoding="utf-8")
            with patch.object(corpus_builder.config, "TEXT_CHUNKS", text_chunks), \
                 patch.object(corpus_builder.config, "VISUAL_EVIDENCE_DIR", visual_dir), \
                 patch.object(corpus_builder.config, "VISUAL_REVIEW_FILE", review_file), \
                 patch.object(corpus_builder.config, "RENDER_FIRST_DIR", render_dir), \
                 patch.object(corpus_builder.config, "INDEX_CORPUS", output_file), \
                 patch.object(corpus_builder.config, "REPORT_DIR", report_dir):
                report = corpus_builder.build()
            rows = [json.loads(line) for line in output_file.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(rows), 2)
            self.assertEqual(report["visual_records_excluded_by_review"], 1)
            self.assertEqual(report["complete_visual_records"], 1)
            self.assertEqual(rows[0]["record_id"], "text-1")
            visual_rows = [r for r in rows if r.get("evidence_type") == "visual_description"]
            self.assertEqual(len(visual_rows), 1)
            self.assertEqual(visual_rows[0]["metadata"]["region_id"], "diagram")


if __name__ == "__main__":
    unittest.main()
