import json
import unittest
from unittest.mock import patch

from scripts.phase2e_step24_index_pg_chunks import embed


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload, allow_nan=True).encode("utf-8")


class Step24EmbeddingValidationTests(unittest.TestCase):
    def _call(self, payload, texts=None):
        with patch(
            "scripts.phase2e_step24_index_pg_chunks.urllib.request.urlopen",
            return_value=_Response(payload),
        ):
            return embed(texts or ["test"])

    def test_returns_float_vectors_of_expected_dimension(self):
        from src.rag_v2 import config
        vector = [1] * config.VECTOR_SIZE
        result = self._call({"embeddings": [vector]})
        self.assertEqual(len(result[0]), config.VECTOR_SIZE)
        self.assertTrue(all(type(value) is float for value in result[0]))

    def test_rejects_response_count_mismatch(self):
        with self.assertRaisesRegex(RuntimeError, "count mismatch"):
            self._call({"embeddings": []})

    def test_rejects_dimension_mismatch(self):
        with self.assertRaisesRegex(RuntimeError, "dimension mismatch"):
            self._call({"embeddings": [[0.1]]})

    def test_rejects_non_numeric_and_boolean_values(self):
        from src.rag_v2 import config
        for invalid in ("bad", True):
            vector = [0.1] * config.VECTOR_SIZE
            vector[3] = invalid
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(RuntimeError, "not numeric"):
                    self._call({"embeddings": [vector]})

    def test_rejects_nan_and_infinity(self):
        from src.rag_v2 import config
        for invalid in (float("nan"), float("inf"), float("-inf")):
            vector = [0.1] * config.VECTOR_SIZE
            vector[2] = invalid
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(RuntimeError, "not finite"):
                    self._call({"embeddings": [vector]})

    def test_rejects_empty_input(self):
        with self.assertRaisesRegex(ValueError, "non-empty"):
            embed([])


if __name__ == "__main__":
    unittest.main()
