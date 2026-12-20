import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from qdrant_client import models

from scripts.phase2e_step24_index_pg_chunks import (
    validate_collection_config,
    verify_qdrant_points,
)


class Step24CollectionSafetyTests(unittest.TestCase):
    def _client(self, size=1024, distance=models.Distance.COSINE):
        client = Mock()
        client.get_collection.return_value = SimpleNamespace(
            config=SimpleNamespace(
                params=SimpleNamespace(
                    vectors=models.VectorParams(size=size, distance=distance)
                )
            )
        )
        return client

    def test_accepts_expected_cosine_collection(self):
        validate_collection_config(self._client(), "pilot")

    def test_rejects_vector_dimension_mismatch(self):
        with self.assertRaisesRegex(RuntimeError, "vector size mismatch"):
            validate_collection_config(self._client(size=768), "pilot")

    def test_rejects_distance_mismatch(self):
        with self.assertRaisesRegex(RuntimeError, "distance mismatch"):
            validate_collection_config(
                self._client(distance=models.Distance.DOT), "pilot"
            )

    def test_rejects_named_vector_collection(self):
        client = Mock()
        client.get_collection.return_value = SimpleNamespace(
            config=SimpleNamespace(params=SimpleNamespace(vectors={"dense": object()}))
        )
        with self.assertRaisesRegex(RuntimeError, "unnamed dense vector"):
            validate_collection_config(client, "pilot")

    def test_verifies_exact_ids_and_stable_keys(self):
        point = SimpleNamespace(
            id="point-1", payload={"stable_chunk_key": "chunk-1"}
        )
        client = Mock()
        client.retrieve.return_value = [point]
        expected = SimpleNamespace(
            id="point-1", payload={"stable_chunk_key": "chunk-1"}
        )
        verify_qdrant_points(client, "pilot", [expected])

    def test_rejects_missing_qdrant_point(self):
        client = Mock()
        client.retrieve.return_value = []
        expected = SimpleNamespace(
            id="point-1", payload={"stable_chunk_key": "chunk-1"}
        )
        with self.assertRaisesRegex(RuntimeError, "verification failed"):
            verify_qdrant_points(client, "pilot", [expected])

    def test_rejects_stable_key_mismatch(self):
        client = Mock()
        client.retrieve.return_value = [
            SimpleNamespace(id="point-1", payload={"stable_chunk_key": "wrong"})
        ]
        expected = SimpleNamespace(
            id="point-1", payload={"stable_chunk_key": "chunk-1"}
        )
        with self.assertRaisesRegex(RuntimeError, "verification failed"):
            verify_qdrant_points(client, "pilot", [expected])


if __name__ == "__main__":
    unittest.main()
