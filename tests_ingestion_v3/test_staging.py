import json
import os
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

from src.ingestion_v3.staging import (
    LocalBatchStager,
    StagingConflictError,
    StagingIntegrityError,
    SourceChangedError,
    iter_staged_records,
)


@dataclass
class StreamRecord:
    """Small test fixture matching the streaming reader's record shape."""
    source_format: str
    locator: str
    text: str
    row_number: int
    column_number: int


def sample_records(count):
    for index in range(count):
        yield StreamRecord(
            source_format="csv",
            locator=f"csv:row={index + 2}:column=1",
            text=f"value-{index}",
            row_number=index + 2,
            column_number=1,
        )


class LocalBatchStagerTests(unittest.TestCase):
    def make_source(self, folder):
        source = Path(folder) / "source.csv"
        source.write_text("value\nfixture\n", encoding="utf-8")
        return source

    def test_bounded_batches_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self.make_source(tmp)
            stager = LocalBatchStager(
                Path(tmp) / "stage", "session-a", source, batch_size=3
            )
            manifest = stager.stage(sample_records(8))
            self.assertEqual(manifest["status"], "COMPLETE")
            self.assertEqual(manifest["batch_count"], 3)
            self.assertEqual(manifest["record_count"], 8)
            self.assertEqual(
                [entry["record_count"] for entry in manifest["committed_batches"]],
                [3, 3, 2],
            )

    def test_replay_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self.make_source(tmp)
            stager = LocalBatchStager(
                Path(tmp) / "stage", "session-a", source, batch_size=2
            )
            first = stager.stage(sample_records(5))
            second = stager.stage(sample_records(5))
            self.assertEqual(first["committed_batches"], second["committed_batches"])
            self.assertEqual(len(list(iter_staged_records(stager.root))), 5)

    def test_changed_replay_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self.make_source(tmp)
            stager = LocalBatchStager(
                Path(tmp) / "stage", "session-a", source, batch_size=2
            )
            stager.stage(sample_records(4))

            def changed():
                yield StreamRecord("csv", "csv:row=2:column=1", "changed", 2, 1)
                yield from sample_records(3)

            with self.assertRaises(StagingConflictError):
                stager.stage(changed())

    def test_source_change_prevents_completion(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self.make_source(tmp)
            stager = LocalBatchStager(
                Path(tmp) / "stage", "session-a", source, batch_size=2
            )

            def mutate_source():
                yield from sample_records(2)
                source.write_text("value\nchanged\n", encoding="utf-8")

            with self.assertRaises(SourceChangedError):
                stager.stage(mutate_source())
            manifest = json.loads(stager.manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["status"], "IN_PROGRESS")

    def test_batch_tampering_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self.make_source(tmp)
            stager = LocalBatchStager(
                Path(tmp) / "stage", "session-a", source, batch_size=3
            )
            stager.stage(sample_records(3))
            batch_path = stager.root / "batch_00000000.jsonl"
            batch_path.write_text("tampered\n", encoding="utf-8")
            with self.assertRaises(StagingIntegrityError):
                list(iter_staged_records(stager.root))

    def test_atomic_manifest_replace_retries_transient_permission_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self.make_source(tmp)
            stager = LocalBatchStager(
                Path(tmp) / "stage", "session-a", source, batch_size=2
            )
            real_replace = os.replace
            attempts = {"count": 0}

            def fail_twice_then_replace(src, dst):
                attempts["count"] += 1
                if attempts["count"] <= 2:
                    raise PermissionError("simulated transient Windows lock")
                return real_replace(src, dst)

            with patch("src.ingestion_v3.staging.os.replace", side_effect=fail_twice_then_replace):
                manifest = stager.stage(sample_records(3))

            self.assertEqual(manifest["status"], "COMPLETE")
            self.assertGreaterEqual(attempts["count"], 4)
            self.assertEqual(len(list(iter_staged_records(stager.root))), 3)

    def test_atomic_replace_persistent_permission_error_preserves_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            from src.ingestion_v3 import staging as staging_module

            target = Path(tmp) / "manifest.json"
            target.write_text('{"old":true}', encoding="utf-8")

            with patch(
                "src.ingestion_v3.staging.os.replace",
                side_effect=PermissionError("simulated persistent lock"),
            ), patch("src.ingestion_v3.staging._ATOMIC_REPLACE_ATTEMPTS", 2), patch(
                "src.ingestion_v3.staging._ATOMIC_REPLACE_INITIAL_DELAY_SECONDS", 0
            ):
                with self.assertRaises(PermissionError):
                    staging_module._atomic_write(target, b'{"new":true}')

            self.assertEqual(target.read_text(encoding="utf-8"), '{"old":true}')
            self.assertEqual(
                sorted(path.name for path in Path(tmp).iterdir()),
                ["manifest.json"],
            )

    def test_invalid_batch_size_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self.make_source(tmp)
            with self.assertRaises(ValueError):
                LocalBatchStager(Path(tmp) / "stage", "s", source, batch_size=0)


if __name__ == "__main__":
    unittest.main()
