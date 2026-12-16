"""Focused regression tests for Phase 2E Step 11 mapping fixes.

Run from project root:
  python -m unittest tests_phase2e.test_step11_mapping_corrections -v
"""
import unittest
from unittest.mock import patch

from src.ingestion_v3.government_bridge.postgres_mapping import (
    manifest_to_postgres_records,
    PostgreSQLMappingError,
)


def make_manifest():
    return {
        "contract_version": "government-document-ingestion-v1",
        "document": {
            "stable_key": "sha256:test-document",
            "title": "Government Order",
            "language_code": "und",
            "document_type": "unknown",
            "source_path": "C:/docs/order.pdf",
            "source_filename": "order.pdf",
            "metadata": {},
        },
        "summary": {"page_count": 1},
        "pages": [{
            "page_number": 1,
            "page_text": "Order text from page one",
            "evidence": [{
                "unit_id": "unit-1",
                "evidence_id": "evidence-1",
                "text": "Government Order No. 12/2026",
                "text_sha256": "abc",
                "extraction_method": "bodhan_indicocr_ocr_cpu",
                "locator": {
                    "page_number": 1,
                    "extra": {
                        "bbox": [10, 20, 300, 80],
                        "coordinate_system": "pixel",
                        "image_width": 1275,
                        "image_height": 1650,
                    },
                },
                "attributes": {"confidence": 0.58},
            }],
        }],
        "unpaged_evidence": [],
    }


class Step11MappingCorrectionsTests(unittest.TestCase):
    def map_manifest(self, manifest):
        with patch(
            "src.ingestion_v3.government_bridge.postgres_mapping.validate_document_manifest"
        ):
            return manifest_to_postgres_records(manifest)

    def test_bbox_promoted_from_locator_extra_and_provenance_preserved(self):
        result = self.map_manifest(make_manifest())
        evidence = result["evidence"][0]
        self.assertEqual(evidence["bbox"], [10, 20, 300, 80])
        self.assertEqual(
            evidence["provenance"]["locator"]["extra"]["coordinate_system"], "pixel"
        )
        self.assertEqual(evidence["provenance"]["locator"]["extra"]["image_width"], 1275)

    def test_direct_bbox_takes_precedence(self):
        manifest = make_manifest()
        manifest["pages"][0]["evidence"][0]["locator"]["bbox"] = [1, 2, 3, 4]
        result = self.map_manifest(manifest)
        self.assertEqual(result["evidence"][0]["bbox"], [1, 2, 3, 4])

    def test_search_text_built_from_title_and_evidence(self):
        result = self.map_manifest(make_manifest())
        search_text = result["document"]["search_text"]
        self.assertIn("Government Order", search_text)
        self.assertIn("Government Order No. 12/2026", search_text)

    def test_existing_search_text_is_preserved_and_evidence_appended(self):
        manifest = make_manifest()
        manifest["document"]["metadata"]["search_text"] = "Confirmed index terms"
        result = self.map_manifest(manifest)
        self.assertIn("Confirmed index terms", result["document"]["search_text"])
        self.assertIn("Government Order No. 12/2026", result["document"]["search_text"])

    def test_low_confidence_evidence_is_not_discarded_or_verified(self):
        result = self.map_manifest(make_manifest())
        evidence = result["evidence"][0]
        self.assertEqual(evidence["confidence"], 0.58)
        self.assertEqual(evidence["verification_status"], "unverified")
        self.assertEqual(len(result["evidence"]), 1)

    def test_language_and_unknown_metadata_are_not_invented(self):
        result = self.map_manifest(make_manifest())
        document = result["document"]
        self.assertEqual(document["language_code"], "und")
        self.assertEqual(document["document_type"], "unknown")
        self.assertIsNone(document["issuing_org_id"])

    def test_bad_bbox_type_fails_closed(self):
        manifest = make_manifest()
        manifest["pages"][0]["evidence"][0]["locator"]["extra"]["bbox"] = "not-a-box"
        with self.assertRaises(PostgreSQLMappingError):
            self.map_manifest(manifest)

    def test_invalid_confidence_fails_closed(self):
        manifest = make_manifest()
        manifest["pages"][0]["evidence"][0]["attributes"]["confidence"] = 1.5
        with self.assertRaises(PostgreSQLMappingError):
            self.map_manifest(manifest)


if __name__ == "__main__":
    unittest.main()
