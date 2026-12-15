
from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path
from datetime import datetime, timezone

import psycopg

from step21b_persistence import (
    EXPECTED_SHA,
    persist_plan_in_transaction,
    validate_plan,
)


def baseline(conn, stable_key, event_key, evidence_ids):
    docs = conn.execute(
        """
        SELECT document_id
        FROM htdoc.documents
        WHERE stable_key=%s OR source_sha256=%s
        """,
        (stable_key, EXPECTED_SHA),
    ).fetchall()

    evidence = conn.execute(
        """
        SELECT evidence_id
        FROM htdoc.evidence_records
        WHERE evidence_id = ANY(%s)
        """,
        (evidence_ids,),
    ).fetchall()

    events = conn.execute(
        """
        SELECT outbox_id
        FROM htrag.indexing_outbox
        WHERE entity_type='document'
          AND operation='upsert'
          AND payload->>'event_key'=%s
        """,
        (event_key,),
    ).fetchall()

    return {
        "document_matches": len(docs),
        "evidence_id_matches": len(evidence),
        "outbox_event_matches": len(events),
    }


def verify_committed(conn, document_id, plan, event_key):
    expected = {
        "pages": len(plan["target_tables"]["htdoc.document_pages"]["rows"]),
        "evidence": len(plan["target_tables"]["htdoc.evidence_records"]["rows"]),
        "identifiers": len(plan["target_tables"]["htdoc.document_identifiers"]["rows"]),
        "dates": len(plan["target_tables"]["htdoc.document_dates"]["rows"]),
        "parties": len(plan["target_tables"]["htdoc.document_parties"]["rows"]),
    }

    queries = {
        "pages": "SELECT count(*) FROM htdoc.document_pages WHERE document_id=%s",
        "evidence": "SELECT count(*) FROM htdoc.evidence_records WHERE document_id=%s",
        "identifiers": "SELECT count(*) FROM htdoc.document_identifiers WHERE document_id=%s",
        "dates": "SELECT count(*) FROM htdoc.document_dates WHERE document_id=%s",
        "parties": "SELECT count(*) FROM htdoc.document_parties WHERE document_id=%s",
    }

    actual = {
        name: conn.execute(sql, (document_id,)).fetchone()[0]
        for name, sql in queries.items()
    }

    actual["outbox_events"] = conn.execute(
        """
        SELECT count(*)
        FROM htrag.indexing_outbox
        WHERE entity_type='document'
          AND entity_id=%s
          AND operation='upsert'
          AND payload->>'event_key'=%s
        """,
        (uuid.UUID(document_id), event_key),
    ).fetchone()[0]

    expected["outbox_events"] = 1

    return {
        "expected": expected,
        "actual": actual,
        "passed": expected == actual,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Controlled Step 21B PostgreSQL pilot commit"
    )
    parser.add_argument("--plan", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument(
        "--confirm-permanent-commit",
        action="store_true",
        help="Explicitly authorize the permanent PostgreSQL transaction",
    )
    args = parser.parse_args()

    plan_path = Path(args.plan)
    report_path = Path(args.report)

    plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    validate_plan(plan)

    stable_key = plan["source_document"]["stable_key"]
    event_key = plan["indexing_outbox"]["entity_key"]
    evidence_ids = [
        row["evidence_id"]
        for row in plan["target_tables"]["htdoc.evidence_records"]["rows"]
    ]

    report = {
        "step": "21B_PERMANENT_PILOT",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "status": "PLAN_VALIDATED_ONLY",
        "database_committed": False,
        "qdrant_connected": False,
        "qdrant_writes": False,
    }

    if not args.confirm_permanent_commit:
        report["message"] = (
            "Plan validated. No database connection or writes performed. "
            "Use --confirm-permanent-commit to authorize execution."
        )
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        return

    dsn = os.environ.get("HINDI_RAG_PG_DSN")
    if not dsn:
        raise SystemExit(
            "HINDI_RAG_PG_DSN is not set. Configure it privately."
        )

    conn = psycopg.connect(dsn, autocommit=True)

    try:
        report["database_connected"] = True

        before = baseline(conn, stable_key, event_key, evidence_ids)
        report["baseline"] = before

        if any(before.values()):
            raise RuntimeError(
                "Commit blocked: matching document, evidence ID, "
                "or outbox event already exists."
            )

        # This transaction is permanently committed only if all
        # persistence operations complete without an exception.
        with conn.transaction():
            result = persist_plan_in_transaction(conn, plan)
            report["persistence_result"] = result

        report["database_committed"] = True
        report["status"] = "COMMITTED_AWAITING_VERIFICATION"

        # Verification occurs after the permanent commit.
        verification = verify_committed(
            conn,
            result["document_id"],
            plan,
            event_key,
        )

        report["post_commit_verification"] = verification

        if not verification["passed"]:
            report["status"] = "COMMITTED_VERIFICATION_FAILED"
            raise RuntimeError(
                "Commit succeeded, but post-commit counts did not match. "
                "Do not rerun the commit. Inspect the database."
            )

        report["status"] = "PERMANENT_COMMIT_VERIFIED"

    except Exception as exc:
        if report["database_committed"]:
            report["status"] = "COMMITTED_VERIFICATION_FAILED"
        else:
            report["status"] = "COMMIT_FAILED_OR_ROLLED_BACK"

        report["error"] = f"{type(exc).__name__}: {exc}"

    finally:
        conn.close()
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, indent=2),
            encoding="utf-8",
        )
        print(json.dumps(report, indent=2))

    if report["status"] != "PERMANENT_COMMIT_VERIFIED":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
