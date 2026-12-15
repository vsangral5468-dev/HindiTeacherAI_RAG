from __future__ import annotations

import csv
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.ingestion_v3.contracts import ParsedDocument, EvidenceUnit, SourceLocator
from src.ingestion_v3.government_bridge.adapter_bridge import (
    AdapterBridgeError,
    build_manifest_from_path,
    build_manifest_from_parsed,
)


def parsed_for(path: Path, fmt: str, text: str = "Sample government text") -> ParsedDocument:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    locator = SourceLocator(
        kind="pdf_page" if fmt == "pdf" else f"{fmt}_paragraph",
        page_number=1 if fmt == "pdf" else None,
        paragraph_index=0 if fmt != "pdf" else None,
    )
    return ParsedDocument(
        schema_version="ingestion-v3-phase1.0",
        source_path=str(path.resolve()),
        source_filename=path.name,
        source_sha256=digest,
        mime_type="application/pdf" if fmt == "pdf" else "text/plain",
        format=fmt,
        units=(EvidenceUnit("unit-1", text, locator, "test_adapter", "en"),),
        metadata={"adapter_marker": fmt},
    )


class AdapterBridgeTests(unittest.TestCase):
    def test_real_csv_adapter_to_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "orders.csv"
            path.write_text("order_no,subject\nGO-12,Test order\n", encoding="utf-8")
            manifest = build_manifest_from_path(path)
            self.assertEqual(manifest["document"]["source_filename"], "orders.csv")
            self.assertGreater(manifest["summary"]["evidence_unit_count"], 0)
            self.assertFalse(manifest["persistence"]["postgresql_written"])
            self.assertFalse(manifest["persistence"]["qdrant_written"])

    def test_repeat_processing_is_deterministic(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "orders.csv"
            path.write_text("id,value\n1,alpha\n", encoding="utf-8")
            first = build_manifest_from_path(path)
            second = build_manifest_from_path(path)
            self.assertEqual(first, second)

    def test_custom_csv_delimiter(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "orders.csv"
            path.write_text("id;value\n1;alpha\n", encoding="utf-8")
            manifest = build_manifest_from_path(path, csv_delimiter=";")
            self.assertGreater(manifest["summary"]["evidence_unit_count"], 0)

    def test_metadata_is_merged_without_losing_adapter_metadata(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "sample.pdf"
            path.write_bytes(b"synthetic-pdf-placeholder")
            parsed = parsed_for(path, "pdf")
            manifest = build_manifest_from_parsed(
                parsed, metadata={"department": "Test Department"}
            )
            self.assertEqual(manifest["document"]["metadata"]["adapter_marker"], "pdf")
            self.assertEqual(manifest["document"]["metadata"]["department"], "Test Department")

    def test_non_pdf_does_not_get_invented_page_number(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "note.docx"
            path.write_bytes(b"placeholder")
            manifest = build_manifest_from_parsed(parsed_for(path, "docx"))
            self.assertEqual(manifest["summary"]["page_count"], 0)
            self.assertEqual(manifest["summary"]["unpaged_evidence_count"], 1)

    def test_rejects_adapter_hash_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "sample.pdf"
            path.write_bytes(b"synthetic")
            wrong = ParsedDocument(
                "v", str(path.resolve()), path.name, "0" * 64,
                "application/pdf", "pdf", (), {}
            )
            with self.assertRaises(AdapterBridgeError):
                build_manifest_from_path(path, parser=lambda _: wrong)

    def test_rejects_unsupported_legacy_doc(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "legacy.doc"
            path.write_bytes(b"not parsed")
            with self.assertRaises(AdapterBridgeError):
                build_manifest_from_path(path)

    def test_dispatch_routes_supported_format_extensions(self):
        # Verify the bridge calls the existing dispatcher for each supported type.
        for suffix, fmt in ((".pdf", "pdf"), (".docx", "docx"), (".xlsx", "xlsx")):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as td:
                path = Path(td) / ("sample" + suffix)
                path.write_bytes(b"synthetic")
                parsed = parsed_for(path, fmt)
                with patch("src.ingestion_v3.government_bridge.adapter_bridge.dispatch.parse", return_value=parsed):
                    manifest = build_manifest_from_path(path)
                self.assertEqual(manifest["document"]["source_format"], fmt)


if __name__ == "__main__":
    unittest.main()
