import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from src.ingestion_engine.cli import _atomic_json, build_report, make_parser

class Step21CTests(unittest.TestCase):
    def test_parser_requires_report(self):
        with self.assertRaises(SystemExit):
            make_parser().parse_args(["x.pdf"])
    def test_rejects_legacy_doc(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "old.doc"; p.write_bytes(b"x")
            with self.assertRaisesRegex(ValueError, "Legacy DOC/XLS"):
                build_report(p)
    def test_rejects_unknown_extension(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.exe"; p.write_bytes(b"x")
            with self.assertRaisesRegex(ValueError, "Supported"):
                build_report(p)
    def test_missing_source(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaisesRegex(ValueError, "does not exist"):
                build_report(Path(td) / "missing.pdf")
    def test_atomic_report(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "nested" / "report.json"
            _atomic_json(p, {"ok": True, "hindi": "आदेश"})
            self.assertEqual(json.loads(p.read_text(encoding="utf-8")), {"ok": True, "hindi": "आदेश"})
    def test_no_overwrite_source_guard_in_cli(self):
        # The CLI has an explicit equality guard before report writing.
        import inspect
        from src.ingestion_engine import cli
        self.assertIn("Report path cannot overwrite the source document", inspect.getsource(cli.main))
    def test_supported_formats_are_explicit(self):
        self.assertEqual({".pdf", ".docx", ".xlsx", ".csv"}, __import__("src.ingestion_engine.cli", fromlist=["SUPPORTED"]).SUPPORTED)

if __name__ == "__main__":
    unittest.main()
