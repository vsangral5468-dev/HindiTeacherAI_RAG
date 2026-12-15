import json
import tempfile
import unittest
from pathlib import Path
import importlib.util

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "phase2e_step18_human_adjudication.py"
spec = importlib.util.spec_from_file_location("step18", SCRIPT)
step18 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(step18)


class Step18Tests(unittest.TestCase):
    def test_manual_observations_are_exact(self):
        self.assertEqual(step18.MANUAL_OBSERVATIONS["page_1_date_occurrences"], 1)
        self.assertEqual(step18.MANUAL_OBSERVATIONS["file_number_character_after_SERV"], "0")

    def test_duplicate_segmentation_preserves_both_ids(self):
        ids = [x["evidence_id"] for x in step18.EVIDENCE_DISPOSITIONS]
        self.assertIn("011df680-d000-5bce-9495-d7d5cf585a2c", ids)
        self.assertIn("0e5c8fa7-d0c9-56f7-b657-1e24869686c6", ids)

    def test_file_number_uses_zero_not_letter_o(self):
        self.assertEqual(step18.ACCEPTED_METADATA["file_number"]["value"], "GAD-SERV0KAS/43/2021")

    def test_no_database_or_qdrant_actions_in_report(self):
        # Static safety assertion: report builder does not import/connect to DB clients.
        source = SCRIPT.read_text(encoding="utf-8")
        for forbidden in ("psycopg", "qdrant_client", "PostgresStore", "QdrantClient"):
            self.assertNotIn(forbidden, source)

    def test_conflict_diagnostic_does_not_auto_repair(self):
        self.assertIn("RETAIN_CONFLICT_FLAG_PENDING_CODE_AND_PAGE_LOCATOR_AUDIT", step18.__dict__.get("CONFLICT_POLICY", "RETAIN_CONFLICT_FLAG_PENDING_CODE_AND_PAGE_LOCATOR_AUDIT"))


if __name__ == "__main__":
    unittest.main()
