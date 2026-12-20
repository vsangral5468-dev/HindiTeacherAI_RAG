from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.ingestion_v3.government_bridge.ocr_bridge import (
    _detect_language,
    _normalize_for_dedup,
    build_ocr_dry_run,
)


class FakePixmap:
    width = 120
    height = 80

    def save(self, path: str) -> None:
        Path(path).write_bytes(b"fake-rendered-page")


class FakePage:
    def __init__(self, text: str, image_coverage: float = 0.65) -> None:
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


class BlocksEngine:
    def __init__(self, blocks: list[dict]) -> None:
        self.blocks = blocks

    def parse(self, _path: str) -> dict:
        return {"blocks": self.blocks}


class OCRBridgeQualityTests(unittest.TestCase):
    def test_language_detection_is_conservative_for_hindi_english_and_mixed(self) -> None:
        self.assertEqual(_detect_language("यह एक हिंदी वाक्य है जिसमें पर्याप्त अक्षर हैं"), "hi")
        self.assertEqual(_detect_language("This is a sufficiently long English sentence"), "en")
        self.assertEqual(_detect_language("यह Hindi mixed वाक्य है"), "und")
        self.assertEqual(_detect_language("123 / -"), "und")

    def test_normalization_is_only_for_comparison(self) -> None:
        self.assertEqual(
            _normalize_for_dedup("  GOVERNMENT   Order—No. 12  "),
            _normalize_for_dedup("government order no 12"),
        )

    def test_duplicate_ocr_is_skipped_and_low_confidence_is_flagged_not_deleted(self) -> None:
        native_text = "This is a selectable native heading from the page."
        hindi_text = "यह महत्वपूर्ण निरीक्षण विवरण है और इसे सुरक्षित रखना आवश्यक है।"
        english_text = "The inspection team recorded additional field observations today."
        blocks = [
            {"text": native_text, "order": 0, "conf": 0.99},
            {"text": hindi_text, "order": 1, "conf": 0.42},
            {"text": hindi_text, "order": 2, "conf": 0.88},
            {"text": english_text, "order": 3, "conf": 0.96},
        ]
        engine = BlocksEngine(blocks)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.pdf"
            model = root / "model"
            source.write_bytes(b"quality-test-pdf")
            model.mkdir()
            fake_pdf = FakePDF([FakePage(native_text)])
            fake_module = SimpleNamespace(open=lambda _source: fake_pdf)
            with patch.dict(sys.modules, {"pymupdf": fake_module}):
                result = build_ocr_dry_run(
                    source, model, language_code="und",
                    engine_factory=lambda _model: engine,
                )

        self.assertEqual(result["status"], "PASS")
        page = result["pages"][0]
        self.assertEqual(page["ocr_blocks_seen"], 4)
        self.assertEqual(page["ocr_blocks_retained"], 2)
        self.assertEqual(page["ocr_blocks_skipped_duplicate"], 2)
        self.assertEqual(page["ocr_low_confidence_blocks"], 1)

        evidence = result["manifest"]["pages"][0]["evidence"]
        ocr_evidence = [item for item in evidence
                        if item["extraction_method"] == "bodhan_indicocr_ocr_cpu"]
        self.assertEqual(len(ocr_evidence), 2)
        hindi = next(item for item in ocr_evidence if item["text"] == hindi_text)
        english = next(item for item in ocr_evidence if item["text"] == english_text)
        self.assertEqual(hindi["language_code"], "hi")
        self.assertEqual(english["language_code"], "en")
        self.assertEqual(hindi["attributes"]["confidence"], 0.42)
        self.assertTrue(hindi["attributes"]["confidence_review_required"])
        self.assertEqual(hindi["attributes"]["confidence_review_reason"], "below_threshold")
        self.assertFalse(english["attributes"]["confidence_review_required"])
        self.assertTrue(result["source"]["unchanged"])
        self.assertFalse(result["persistence"]["postgresql_written"])
        self.assertFalse(result["persistence"]["qdrant_written"])


if __name__ == "__main__":
    unittest.main()
