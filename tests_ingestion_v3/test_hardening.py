from pathlib import Path
import tempfile
import unittest

from src.ingestion_v3.adapters import csv as csv_adapter
from src.ingestion_v3.hardening import (
    ParseLimits, parse_verified, document_identity, verify_evidence_identity,
    unicode_audit, validate_chunk_coverage,
)
from src.ingestion_v3.chunking import chunk_text
from src.ingestion_v3.contracts import ParseError


class HardeningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'records.csv'
        self.path.write_text('name,detail\nHindi,हिन्दी\nUrdu,اردو\n', encoding='utf-8')

    def tearDown(self):
        self.tmp.cleanup()

    def test_verified_parse_and_stable_document_identity(self):
        parsed = parse_verified(self.path, csv_adapter.parse)
        self.assertTrue(document_identity(parsed).startswith('sha256:'))
        self.assertEqual(document_identity(parsed), document_identity(parse_verified(self.path, csv_adapter.parse)))

    def test_source_size_limit_rejects_before_parse(self):
        with self.assertRaises(ParseError):
            parse_verified(self.path, csv_adapter.parse, limits=ParseLimits(max_source_bytes=2))

    def test_evidence_ids_unique(self):
        parsed = parse_verified(self.path, csv_adapter.parse)
        report = verify_evidence_identity(parsed)
        self.assertEqual(report['duplicate_ids'], 0)
        self.assertEqual(report['empty_ids'], 0)

    def test_unicode_audit_preserves_hindi_and_urdu(self):
        parsed = parse_verified(self.path, csv_adapter.parse)
        report = unicode_audit(parsed)
        self.assertTrue(report['contains_devanagari'])
        self.assertTrue(report['contains_arabic_script'])
        self.assertEqual(report['replacement_characters'], 0)
        self.assertFalse(report['normalization_applied'])

    def test_chunk_coverage_exact(self):
        text = ('हिन्दी दस्तावेज़। ' * 300) + ('اردو متن۔ ' * 300)
        chunks = chunk_text(text, max_chars=250, overlap=30)
        report = validate_chunk_coverage(text, chunks)
        self.assertTrue(report['reconstruction_exact'])
        self.assertEqual(report['source_chars'], len(text))

    def test_invalid_chunk_coverage_rejected(self):
        text = 'abcdefghij'
        chunks = chunk_text(text, max_chars=4, overlap=1)
        chunks[1] = type(chunks[1])(chunks[1].index, 'XXXX', chunks[1].start, chunks[1].end)
        with self.assertRaises((ParseError, ValueError)):
            validate_chunk_coverage(text, chunks)


if __name__ == '__main__':
    unittest.main()
