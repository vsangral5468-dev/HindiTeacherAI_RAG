from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import pymupdf
from src.ingestion_v3.government_bridge.ocr_bridge import build_ocr_dry_run

class FakeEngine:
    def __init__(self, model): pass
    def parse(self, image_path):
        return {"blocks": [{"order": 0, "label": "Text", "bbox_xyxy": [1,2,100,40],
                            "conf": .95, "text": "Government Order No. 12"}]}

class EmptyEngine(FakeEngine):
    def parse(self, image_path): return {"blocks": []}

class Tests(unittest.TestCase):
    def make_pdf(self, root):
        p = root/"scan.pdf"
        d = pymupdf.open(); d.new_page(); d.save(p); d.close()
        m = root/"model"; m.mkdir()
        return p,m
    def test_manifest_and_mapping(self):
        with TemporaryDirectory() as t:
            p,m = self.make_pdf(Path(t))
            r = build_ocr_dry_run(p,m,engine_factory=FakeEngine)
            self.assertEqual(r["status"], "PASS")
            self.assertEqual(r["evidence_unit_count"], 1)
            self.assertTrue(r["source"]["unchanged"])
            self.assertEqual(r["postgres_records"]["summary"]["evidence_records"], 1)
            self.assertFalse(r["persistence"]["postgresql_written"])
    def test_empty_result_requires_review(self):
        with TemporaryDirectory() as t:
            p,m = self.make_pdf(Path(t))
            r = build_ocr_dry_run(p,m,engine_factory=EmptyEngine)
            self.assertEqual(r["status"], "REVIEW_REQUIRED")
            self.assertIsNone(r["manifest"])

if __name__ == "__main__": unittest.main()
