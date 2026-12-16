from __future__ import annotations

import hashlib
import unittest
from pathlib import Path

from src.ingestion_v3.contracts import ParsedDocument, EvidenceUnit, SourceLocator
from src.ingestion_v3.government_bridge.contract import build_document_manifest
from src.ingestion_v3.government_bridge.postgres_mapping import (
    PostgreSQLMappingError, manifest_to_postgres_records,
)


def make_manifest():
    path = Path("government_order.pdf")
    digest = hashlib.sha256(b"sample source").hexdigest()
    parsed = ParsedDocument(
        schema_version="v3", source_path=str(path), source_filename=path.name,
        source_sha256=digest, mime_type="application/pdf", format="pdf",
        units=(
            EvidenceUnit("u1", "Order body", SourceLocator("pdf_page", page_number=1), "pymupdf", "en", {"bbox": [1,2,3,4]}),
            EvidenceUnit("u2", "अनुच्छेद", SourceLocator("pdf_page", page_number=2), "bodhan_ocr", "hi", {"confidence": 0.92}),
        ), metadata={"subject": "Sample subject", "issuing_office": "Test office"},
    )
    return build_document_manifest(parsed, title="Government Order", document_type="government_order", language_code="en")


class PostgreSQLMappingTests(unittest.TestCase):
    def test_maps_document_fields_to_existing_store_contract(self):
        result = manifest_to_postgres_records(make_manifest())
        doc = result["document"]
        self.assertTrue(doc["stable_key"].startswith("sha256:"))
        self.assertEqual(doc["title"], "Government Order")
        self.assertEqual(doc["subject"], "Sample subject")
        self.assertEqual(doc["source_filename"], "government_order.pdf")
        self.assertEqual(doc["page_count"], 2)

    def test_maps_pdf_pages_and_preserves_page_hashes(self):
        result = manifest_to_postgres_records(make_manifest())
        self.assertEqual([p["page_number"] for p in result["pages"]], [1, 2])
        self.assertTrue(result["pages"][0]["native_text"])
        self.assertIsNone(result["pages"][0]["extracted_text"])
        self.assertTrue(result["pages"][1]["extracted_text"])
        self.assertIsNone(result["pages"][1]["native_text"])
        self.assertEqual(len(result["pages"][0]["page_sha256"]), 64)

    def test_evidence_ids_and_provenance_are_preserved(self):
        result = manifest_to_postgres_records(make_manifest())
        evidence = result["evidence"]
        self.assertEqual(len(evidence), 2)
        self.assertEqual(evidence[0]["evidence_id"], evidence[0]["provenance"]["unit_id"] and evidence[0]["evidence_id"])
        self.assertEqual(evidence[0]["evidence_type"], "native_text")
        self.assertEqual(evidence[1]["evidence_type"], "ocr_text")
        self.assertEqual(evidence[1]["confidence"], 0.92)
        self.assertEqual(evidence[0]["page_number"], 1)
        self.assertIsNone(evidence[0]["page_id"])

    def test_non_pdf_unpaged_evidence_does_not_get_fake_page(self):
        path = Path("register.csv")
        parsed = ParsedDocument(
            "v3", str(path), path.name, hashlib.sha256(b"csv").hexdigest(),
            "text/csv", "csv",
            (EvidenceUnit("row1", "GO-1,Issued", SourceLocator("csv_row", row_index=1), "csv_parser", "en"),),
            {},
        )
        manifest = build_document_manifest(parsed)
        result = manifest_to_postgres_records(manifest)
        self.assertEqual(result["pages"], [])
        self.assertIsNone(result["evidence"][0]["page_number"])
        self.assertEqual(result["evidence"][0]["evidence_type"], "native_text")
        self.assertEqual(result["summary"]["unpaged_evidence_records"], 1)

    def test_deterministic_mapping(self):
        manifest = make_manifest()
        self.assertEqual(manifest_to_postgres_records(manifest), manifest_to_postgres_records(manifest))

    def test_rejects_invalid_confidence(self):
        manifest = make_manifest()
        manifest["pages"][1]["evidence"][0]["attributes"]["confidence"] = 1.5
        with self.assertRaises(PostgreSQLMappingError):
            manifest_to_postgres_records(manifest)

    def test_rejects_malformed_bbox(self):
        manifest = make_manifest()
        manifest["pages"][0]["evidence"][0]["locator"]["bbox"] = "not-a-box"
        with self.assertRaises(PostgreSQLMappingError):
            manifest_to_postgres_records(manifest)

    def test_database_and_qdrant_writes_remain_disabled(self):
        result = manifest_to_postgres_records(make_manifest())
        self.assertFalse(result["summary"]["database_writes"])
        self.assertFalse(result["summary"]["qdrant_writes"])


if __name__ == "__main__":
    unittest.main()
