from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.ingestion_v3.government_bridge.ocr_bridge import build_ocr_dry_run


class FakePixmap:
    width = 120
    height = 80

    def save(self, path: str) -> None:
        Path(path).write_bytes(b"fake-rendered-page")


class FakePage:
    def __init__(self, text: str, image_coverage: float = 0.0) -> None:
        self.text = text
        self.image_coverage = image_coverage
        self.rect = SimpleNamespace(width=100.0, height=100.0)

    def get_text(self, _kind: str) -> str:
        return self.text

    def get_image_info(self, **_kwargs: object) -> list[dict]:
        if self.image_coverage <= 0:
            return []
        return [{"bbox": (0.0, 0.0, 100.0, 100.0 * self.image_coverage)}]

    def get_pixmap(self, **_kwargs: object) -> FakePixmap:
        return FakePixmap()


class FakePDF:
    def __init__(self, pages: list[FakePage]) -> None:
        self.pages = pages

    def __enter__(self) -> "FakePDF":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def __len__(self) -> int:
        return len(self.pages)

    def __iter__(self):
        return iter(self.pages)


class FakeEngine:
    def __init__(self) -> None:
        self.parse_calls = 0
        self.closed = False

    def parse(self, _path: str) -> dict:
        self.parse_calls += 1
        return {
            "blocks": [{
                "text": "OCR text from scanned page",
                "order": 0,
                "bbox_xyxy": [1, 2, 100, 60],
                "conf": 0.97,
                "label": "Text",
            }]
        }

    def close(self) -> None:
        self.closed = True


class OCRBridgeNativeTextTests(unittest.TestCase):
    def _run_bridge(self, pages: list[FakePage], engine_factory):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        source = root / "source.pdf"
        model = root / "model"
        source.write_bytes(b"test-pdf-source-bytes")
        model.mkdir()
        fake_pdf = FakePDF(pages)
        fake_module = SimpleNamespace(open=lambda _source: fake_pdf)
        with patch.dict(sys.modules, {"pymupdf": fake_module}):
            result = build_ocr_dry_run(
                source,
                model,
                language_code="hi",
                engine_factory=engine_factory,
            )
        return result

    def test_all_native_pdf_produces_manifest_without_loading_ocr(self) -> None:
        result = self._run_bridge(
            [FakePage("Native Hindi text on page one")],
            lambda _model: self.fail("OCR engine must not load for native-text pages"),
        )

        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["pages_native_text_extracted"], 1)
        self.assertEqual(result["evidence_unit_count"], 1)
        evidence = result["manifest"]["pages"][0]["evidence"][0]
        self.assertEqual(evidence["extraction_method"], "pymupdf_native_text")
        self.assertEqual(evidence["locator"]["kind"], "pdf_native_text")
        self.assertEqual(evidence["text"], "Native Hindi text on page one")
        self.assertEqual(result["postgres_records"]["evidence"][0]["evidence_type"], "native_text")
        self.assertTrue(result["source"]["unchanged"])

    def test_native_text_page_with_large_scanned_image_runs_ocr(self) -> None:
        engine = FakeEngine()
        result = self._run_bridge(
            [FakePage("Small selectable heading", image_coverage=0.65)],
            lambda _model: engine,
        )

        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["pages_native_text_extracted"], 1)
        self.assertEqual(result["pages_ocr_attempted"], 1)
        self.assertEqual(result["evidence_unit_count"], 2)
        self.assertEqual(engine.parse_calls, 1)
        page = result["manifest"]["pages"][0]
        methods = {item["extraction_method"] for item in page["evidence"]}
        self.assertEqual(methods, {"pymupdf_native_text", "bodhan_indicocr_ocr_cpu"})
        self.assertTrue(result["source"]["unchanged"])

    def test_mixed_pdf_retains_native_and_ocr_evidence(self) -> None:
        engine = FakeEngine()
        result = self._run_bridge(
            [FakePage("Selectable native text"), FakePage("")],
            lambda _model: engine,
        )

        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["page_count"], 2)
        self.assertEqual(result["pages_native_text_extracted"], 1)
        self.assertEqual(result["pages_ocr_attempted"], 1)
        self.assertEqual(result["evidence_unit_count"], 2)
        self.assertEqual(engine.parse_calls, 1)
        self.assertTrue(engine.closed)

        pages = result["manifest"]["pages"]
        self.assertEqual([page["page_number"] for page in pages], [1, 2])
        self.assertEqual(pages[0]["evidence"][0]["extraction_method"], "pymupdf_native_text")
        self.assertEqual(pages[1]["evidence"][0]["extraction_method"], "bodhan_indicocr_ocr_cpu")

        evidence_types = {row["evidence_type"] for row in result["postgres_records"]["evidence"]}
        self.assertEqual(evidence_types, {"native_text", "ocr_text"})
        self.assertTrue(result["source"]["unchanged"])
        self.assertFalse(result["persistence"]["postgresql_written"])
        self.assertFalse(result["persistence"]["qdrant_written"])


if __name__ == "__main__":
    unittest.main()
