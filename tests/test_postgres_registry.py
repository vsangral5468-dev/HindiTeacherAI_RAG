import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / "src/render_first_v2/postgres_registry.py"
spec = importlib.util.spec_from_file_location("postgres_registry_test", MODULE)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class FakeConnection:
    def __init__(self, rows):
        self.rows = rows
        self.closed = False

    def execute(self, sql, params):
        self.sql, self.params = sql, params
        return self

    def fetchall(self):
        return self.rows

    def close(self):
        self.closed = True


class Tests(unittest.TestCase):
    def test_maps_postgres_and_checks_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.pdf"
            payload = b"%PDF test"
            path.write_bytes(payload)
            sha = hashlib.sha256(payload).hexdigest()
            row = ("DOC_A", "Title", "a.pdf", str(path), sha, 1, "issued",
                   {"knowledge_base_id": "kb"})
            conn = FakeConnection([row])
            with patch.object(mod, "_connect", return_value=conn):
                result = mod.load_registered_documents(["DOC_A"])
            self.assertEqual(result["DOC_A"]["id"], "DOC_A")
            self.assertEqual(result["DOC_A"]["knowledge_base_id"], "kb")
            self.assertTrue(conn.closed)

    def test_missing_key_fails(self):
        with patch.object(mod, "_connect", return_value=FakeConnection([])):
            with self.assertRaisesRegex(RuntimeError, "Missing stable document keys"):
                mod.load_registered_documents(["NOPE"])

    def test_hash_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.pdf"
            path.write_bytes(b"changed")
            row = ("DOC_A", "Title", "a.pdf", str(path), "0" * 64, 1, "issued", {})
            with patch.object(mod, "_connect", return_value=FakeConnection([row])):
                with self.assertRaisesRegex(RuntimeError, "SHA-256 mismatch"):
                    mod.load_registered_documents(["DOC_A"])


if __name__ == "__main__":
    unittest.main()
