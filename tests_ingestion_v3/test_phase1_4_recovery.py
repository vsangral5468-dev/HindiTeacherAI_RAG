import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

from src.ingestion_v3.staging import LocalBatchStager, iter_staged_records


@dataclass
class Record:
    source_format: str
    locator: str
    text: str
    row_number: int
    column_number: int


def records(count):
    for index in range(count):
        yield Record("csv", f"csv:row={index + 2}:column=1", f"v-{index}", index + 2, 1)


def interrupted_records(count, fail_after):
    for index in range(count):
        if index == fail_after:
            raise RuntimeError("SIMULATED_PROCESS_INTERRUPTION")
        yield Record("csv", f"csv:row={index + 2}:column=1", f"v-{index}", index + 2, 1)


class Phase14RecoveryTests(unittest.TestCase):
    def test_interrupted_run_can_replay_and_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.csv"
            source.write_text("fixture\nunchanged\n", encoding="utf-8")
            stager = LocalBatchStager(Path(tmp) / "stage", "recover", source, batch_size=3)

            with self.assertRaisesRegex(RuntimeError, "SIMULATED_PROCESS_INTERRUPTION"):
                stager.stage(interrupted_records(10, fail_after=7))

            manifest_path = stager.manifest_path
            self.assertEqual(
                __import__("json").loads(manifest_path.read_text(encoding="utf-8"))["status"],
                "IN_PROGRESS",
            )

            final = stager.stage(records(10))
            self.assertEqual(final["status"], "COMPLETE")
            self.assertEqual(final["record_count"], 10)
            self.assertEqual(len(list(iter_staged_records(stager.root))), 10)

    def test_empty_stream_completes_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.csv"
            source.write_text("header\n", encoding="utf-8")
            stager = LocalBatchStager(Path(tmp) / "stage", "empty", source, batch_size=2)
            result = stager.stage(iter(()))
            self.assertEqual(result["status"], "COMPLETE")
            self.assertEqual(result["record_count"], 0)
            self.assertEqual(result["batch_count"], 0)


if __name__ == "__main__":
    unittest.main()
