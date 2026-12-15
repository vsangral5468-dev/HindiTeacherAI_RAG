import unittest
from dataclasses import dataclass, field
from typing import Any

from src.ingestion_v3.contracts import ParsedDocument, EvidenceUnit, SourceLocator
from src.ingestion_v3.government_bridge.contract import (
    BridgeValidationError, build_document_manifest, validate_document_manifest,
)

SHA = "a" * 64


def sample():
    return ParsedDocument(
        schema_version="1",
        source_path="C:/input/order.pdf",
        source_filename="order.pdf",
        source_sha256=SHA,
        mime_type="application/pdf",
        format="pdf",
        units=(
            EvidenceUnit("u1", "Order text", SourceLocator("pdf_page", page_number=1), "pymupdf", "en"),
            EvidenceUnit("u2", "Hindi text", SourceLocator("pdf_page", page_number=2), "bodhan_ocr", "hi"),
            EvidenceUnit("u3", "Annexure paragraph", SourceLocator("paragraph", paragraph_index=4), "docx_parser", "en"),
        ),
        metadata={"title": "Government Order"},
    )


class ContractTests(unittest.TestCase):
    def test_builds_deterministic_manifest(self):
        a = build_document_manifest(sample())
        b = build_document_manifest(sample())
        self.assertEqual(a, b)
        self.assertEqual(a["summary"], {
            "page_count": 2, "evidence_unit_count": 3, "unpaged_evidence_count": 1
        })
        self.assertEqual(a["document"]["stable_key"], "sha256:" + SHA)
        self.assertFalse(a["persistence"]["postgresql_written"])

    def test_does_not_invent_page_for_non_pdf_locator(self):
        m = build_document_manifest(sample())
        self.assertEqual(len(m["unpaged_evidence"]), 1)
        self.assertIsNone(m["unpaged_evidence"][0]["locator"]["page_number"])

    def test_rejects_duplicate_unit_ids(self):
        p = sample()
        bad = ParsedDocument(**{**p.__dict__, "units": p.units + (p.units[0],)})
        with self.assertRaises(BridgeValidationError):
            build_document_manifest(bad)

    def test_rejects_invalid_page_number(self):
        p = sample()
        bad_unit = EvidenceUnit("bad", "x", SourceLocator("pdf_page", page_number=0), "test")
        bad = ParsedDocument(**{**p.__dict__, "units": (bad_unit,)})
        with self.assertRaises(BridgeValidationError):
            build_document_manifest(bad)

    def test_rejects_bad_hash(self):
        p = ParsedDocument("1", "x", "x.pdf", "not-a-hash", "application/pdf", "pdf", ())
        with self.assertRaises(BridgeValidationError):
            build_document_manifest(p)

    def test_rejects_modified_persistence_flags(self):
        m = build_document_manifest(sample())
        m["persistence"]["qdrant_written"] = True
        with self.assertRaises(BridgeValidationError):
            validate_document_manifest(m)

    def test_rejects_summary_mismatch(self):
        m = build_document_manifest(sample())
        m["summary"]["evidence_unit_count"] = 99
        with self.assertRaises(BridgeValidationError):
            validate_document_manifest(m)


if __name__ == "__main__":
    unittest.main()
