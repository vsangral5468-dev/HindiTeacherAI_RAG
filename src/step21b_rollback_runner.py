from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from step21b_persistence import EXPECTED_SHA, persist_plan_in_transaction, validate_plan


def _baseline(conn, stable_key: str, event_key: str, evidence_ids: list[str]) -> dict:
    docs = conn.execute(
        "SELECT document_id FROM htdoc.documents WHERE stable_key=%s OR source_sha256=%s",
        (stable_key, EXPECTED_SHA),
    ).fetchall()
    outbox = conn.execute(
        """SELECT outbox_id FROM htrag.indexing_outbox
           WHERE entity_type='document' AND operation='upsert'
             AND payload->>'event_key'=%s""",
        (event_key,),
    ).fetchall()
    existing_evidence = []
    if evidence_ids:
        existing_evidence = conn.execute(
            "SELECT evidence_id FROM htdoc.evidence_records WHERE evidence_id = ANY(%s)",
            (evidence_ids,),
        ).fetchall()
    return {
        "document_matches": len(docs),
        "outbox_event_matches": len(outbox),
        "evidence_id_matches": len(existing_evidence),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--rollback-test", action="store_true",
                    help="Run planned SQL in an explicit transaction and always roll it back")
    a = ap.parse_args()

    plan = json.loads(Path(a.plan).read_text(encoding="utf-8-sig"))
    validate_plan(plan)
    report = {
        "step": "21B.1",
        "status": "PLAN_VALIDATED_ONLY",
        "database_connected": False,
        "database_writes_attempted": False,
        "database_committed": False,
        "qdrant_connected": False,
        "qdrant_writes": False,
        "rollback_confirmed": False,
    }

    if a.rollback_test:
        import psycopg
        dsn = os.environ.get("HINDI_RAG_PG_DSN")
        if not dsn:
            raise SystemExit("HINDI_RAG_PG_DSN is not set. Set it privately; do not paste credentials.")

        stable_key = plan["source_document"]["stable_key"]
        event_key = plan["indexing_outbox"]["entity_key"]
        evidence_ids = [r["evidence_id"] for r in
                        plan["target_tables"]["htdoc.evidence_records"]["rows"]]

        # Baseline and verification queries run outside the explicit test transaction.
        conn = psycopg.connect(dsn, autocommit=True)
        try:
            report["database_connected"] = True
            before = _baseline(conn, stable_key, event_key, evidence_ids)
            report["baseline"] = before

            # Only test fresh inserts. Never run upserts against pre-existing records.
            if any(before.values()):
                raise RuntimeError(
                    "Rollback test blocked: matching document, evidence ID, or outbox "
                    "event already exists. No persistence SQL was run."
                )

            conn.execute("BEGIN")
            report["transaction_started"] = True
            report["database_writes_attempted"] = True
            report["transaction_result"] = persist_plan_in_transaction(conn, plan)
            conn.execute("ROLLBACK")
            report["rollback_command_executed"] = True

            after = _baseline(conn, stable_key, event_key, evidence_ids)
            report["after_rollback"] = after
            report["rollback_confirmed"] = (after == before)
            if not report["rollback_confirmed"]:
                raise RuntimeError("Post-rollback verification mismatch; inspect database immediately.")
            report["status"] = "ROLLBACK_TEST_PASSED"
            report["database_committed"] = False
        except Exception as exc:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            report["status"] = "ROLLBACK_TEST_FAILED"
            report["database_committed"] = False
            report["error"] = f"{type(exc).__name__}: {exc}"
            if report.get("transaction_started"):
                try:
                    after = _baseline(conn, stable_key, event_key, evidence_ids)
                    report["after_rollback"] = after
                    report["rollback_confirmed"] = (after == before)
                except Exception as verify_exc:
                    report["verification_error"] = f"{type(verify_exc).__name__}: {verify_exc}"
        finally:
            conn.close()

    Path(a.report).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    if a.rollback_test and report["status"] != "ROLLBACK_TEST_PASSED":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
