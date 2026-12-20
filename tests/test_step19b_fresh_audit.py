import unittest
from pathlib import Path

from scripts.phase2e_step19b_fresh_audit import build_audit

ROOT = Path(__file__).resolve().parent.parent / "data" / "processed"
REPORTS = (
    ROOT / "phase2e_step9_ocr_report.json",
    ROOT / "phase2e_step16B_evidence_linkage.json",
    ROOT / "phase2e_step17B_resolution_investigation.json",
    ROOT / "phase2e_step18_human_adjudication.json",
)
HAS_LOCAL_REPORTS = all(path.is_file() for path in REPORTS)


@unittest.skipUnless(HAS_LOCAL_REPORTS, "requires local Phase 2E generated reports")
class Step19BFreshAuditTests(unittest.TestCase):
    def test_current_reports_reconcile(self):
        report = build_audit(*REPORTS)
        self.assertNotEqual(report["status"], "AUDIT_FAIL", report["findings"])
        self.assertEqual(report["summary"]["step9_evidence_records"], 19)
        self.assertEqual(report["summary"]["step16b_candidate_records"], 29)
        self.assertEqual(report["summary"]["step17b_investigations"], 9)
        self.assertEqual(report["summary"]["step18_evidence_dispositions_reconciled"], 4)
        self.assertEqual(report["summary"]["matched_ids_missing_from_step9"], 0)
        self.assertEqual(report["summary"]["cross_page_link_mismatches"], 0)
        self.assertEqual(report["summary"]["step17b_raw_record_differences"], 0)
        self.assertTrue(all(
            item["conservative_ambiguous_state_valid"]
            for item in report["former_conflict_case_checks"]
        ))
        self.assertFalse(report["safety"]["postgresql_writes"])


if __name__ == "__main__":
    unittest.main()
