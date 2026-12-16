import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PERSISTENCE = ROOT / "src" / "step21b_persistence.py"
RUNNER = ROOT / "src" / "step21b_rollback_runner.py"


class Step21B1SafetyTests(unittest.TestCase):
    def test_evidence_conflict_is_immutable(self):
        source = PERSISTENCE.read_text(encoding="utf-8")
        self.assertIn("Evidence ID exists with different content/ownership; refusing overwrite", source)
        self.assertIn("if list(prior) != expected:", source)

    def test_runner_uses_explicit_transaction_and_autocommit(self):
        source = RUNNER.read_text(encoding="utf-8")
        self.assertIn("autocommit=True", source)
        self.assertIn('conn.execute("BEGIN")', source)
        self.assertIn('conn.execute("ROLLBACK")', source)

    def test_runner_has_no_commit_call(self):
        tree = ast.parse(RUNNER.read_text(encoding="utf-8"))
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Attribute)
                 and n.func.attr.lower() == "commit"]
        self.assertEqual(calls, [])

    def test_runner_blocks_preexisting_target_records(self):
        source = RUNNER.read_text(encoding="utf-8")
        self.assertIn("Rollback test blocked:", source)
        self.assertIn("if any(before.values()):", source)

    def test_runner_verifies_baseline_after_rollback(self):
        source = RUNNER.read_text(encoding="utf-8")
        self.assertIn('report["rollback_confirmed"] = (after == before)', source)
        self.assertIn('report["after_rollback"] = after', source)

    def test_plan_only_is_default(self):
        source = RUNNER.read_text(encoding="utf-8")
        self.assertIn('"status": "PLAN_VALIDATED_ONLY"', source)
        self.assertIn('"database_connected": False', source)


if __name__ == "__main__":
    unittest.main()
