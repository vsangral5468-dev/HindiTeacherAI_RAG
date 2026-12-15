from __future__ import annotations

import hashlib
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class VerificationFailure(RuntimeError):
    pass


def _fetchone(conn, sql, params=()):
    return conn.execute(sql, params).fetchone()


def run_verification():
    from src.rag_v2 import postgres_store
    from src.ingestion_v3.contracts import ParsedDocument, EvidenceUnit, SourceLocator
    from src.ingestion_v3.government_bridge.contract import build_document_manifest
    from src.ingestion_v3.government_bridge.persistence import persist_manifest

    nonce = uuid.uuid4().hex
    source_bytes = f"PHASE2E_STEP6_SYNTHETIC_ONLY:{nonce}".encode("utf-8")
    source_sha256 = hashlib.sha256(source_bytes).hexdigest()
    synthetic_name = f"__PHASE2E_STEP6_TEST_ONLY_{nonce}.pdf"

    parsed = ParsedDocument(
        "v3",
        f"__phase2e_step6_synthetic__/{synthetic_name}",
        synthetic_name,
        source_sha256,
        "application/pdf",
        "pdf",
        (
            EvidenceUnit(
                f"phase2e-step6-{nonce}-page-1",
                "Synthetic transaction verification record. Not a government document.",
                SourceLocator("pdf_page", page_number=1),
                "phase2e_step6_test",
                "en",
            ),
        ),
        {"test_only": True, "test_run": nonce},
    )
    manifest = build_document_manifest(
        parsed,
        title=f"__PHASE2E_STEP6_TEST_ONLY__{nonce}",
        document_type="government_order",
        language_code="en",
    )

    conn = postgres_store.connect()
    conn.autocommit = False
    observed = {}
    intentional_failure_seen = False

    class ForcedRollbackProbe(Exception):
        pass

    try:
        try:
            # Outer transaction deliberately encloses the coordinator's own
            # nested transactions. The forced CHECK violation must roll back
            # every synthetic row created by both replay attempts.
            with conn.transaction():
                first = persist_manifest(conn, manifest, dry_run=False, store=postgres_store)
                second = persist_manifest(conn, manifest, dry_run=False, store=postgres_store)

                if first.get("document_id") != second.get("document_id"):
                    raise VerificationFailure("Duplicate replay returned different document IDs.")
                if first.get("page_ids") != second.get("page_ids"):
                    raise VerificationFailure("Duplicate replay returned different page IDs.")
                if first.get("evidence_ids") != second.get("evidence_ids"):
                    raise VerificationFailure("Duplicate replay returned different evidence IDs.")
                if first.get("outbox_created") is not True:
                    raise VerificationFailure("First replay did not create the expected outbox event.")
                if second.get("outbox_created") is not False:
                    raise VerificationFailure("Second replay did not deduplicate the outbox event.")

                document_id = first["document_id"]
                evidence_id = first["evidence_ids"][0]

                doc_count = _fetchone(
                    conn,
                    "SELECT count(*) FROM htdoc.documents WHERE document_id = %s",
                    (document_id,),
                )[0]
                page_count = _fetchone(
                    conn,
                    "SELECT count(*) FROM htdoc.document_pages WHERE document_id = %s",
                    (document_id,),
                )[0]
                evidence_row = _fetchone(
                    conn,
                    """SELECT e.document_id, e.page_id, p.page_number
                       FROM htdoc.evidence_records e
                       LEFT JOIN htdoc.document_pages p ON p.page_id = e.page_id
                       WHERE e.evidence_id = %s""",
                    (evidence_id,),
                )
                outbox_count = _fetchone(
                    conn,
                    """SELECT count(*) FROM htrag.indexing_outbox
                       WHERE entity_type = 'document'
                         AND entity_id = %s
                         AND operation = 'upsert'
                         AND payload @> %s::jsonb""",
                    (document_id, json.dumps({"source_sha256": source_sha256})),
                )[0]

                if doc_count != 1 or page_count != 1:
                    raise VerificationFailure(
                        f"Unexpected document/page counts inside transaction: {doc_count}/{page_count}"
                    )
                if evidence_row is None or str(evidence_row[0]) != document_id:
                    raise VerificationFailure("Evidence row missing or linked to wrong document.")
                if evidence_row[1] is None or evidence_row[2] != 1:
                    raise VerificationFailure("Evidence page foreign-key relationship is incorrect.")
                if outbox_count != 1:
                    raise VerificationFailure(f"Expected one outbox event after replay; found {outbox_count}.")

                observed = {
                    "document_id": document_id,
                    "page_count_inside_transaction": page_count,
                    "evidence_page_number": evidence_row[2],
                    "outbox_count_after_duplicate_replay": outbox_count,
                    "first_replay_outbox_created": first["outbox_created"],
                    "second_replay_outbox_created": second["outbox_created"],
                }

                # Force a real database CHECK-constraint failure after all
                # successful writes. PostgreSQL must roll back the entire
                # outer transaction, including nested coordinator savepoints.
                conn.execute(
                    """INSERT INTO htdoc.evidence_records
                       (document_id, evidence_type, evidence_text, confidence)
                       VALUES (%s, 'native_text', 'FORCED ROLLBACK TEST', 2.0)""",
                    (document_id,),
                )
                raise VerificationFailure("Expected confidence CHECK constraint to reject value 2.0.")

        except Exception as exc:
            # psycopg raises a database exception for confidence > 1.0.
            # A VerificationFailure is not accepted as proof of rollback.
            if type(exc).__name__ == "CheckViolation":
                intentional_failure_seen = True
            else:
                raise

        if not intentional_failure_seen:
            raise VerificationFailure("The forced database CHECK violation was not observed.")

        # Verify from a fresh connection after the failed transaction ended.
        verify_conn = postgres_store.connect()
        try:
            verify_conn.autocommit = True
            remaining = _fetchone(
                verify_conn,
                """SELECT
                    (SELECT count(*) FROM htdoc.documents WHERE document_id = %s) AS documents,
                    (SELECT count(*) FROM htdoc.document_pages WHERE document_id = %s) AS pages,
                    (SELECT count(*) FROM htdoc.evidence_records WHERE document_id = %s) AS evidence,
                    (SELECT count(*) FROM htrag.indexing_outbox
                     WHERE entity_type = 'document' AND entity_id = %s
                       AND operation = 'upsert'
                       AND payload @> %s::jsonb) AS outbox""",
                (
                    observed["document_id"],
                    observed["document_id"],
                    observed["document_id"],
                    observed["document_id"],
                    json.dumps({"source_sha256": source_sha256}),
                ),
            )
            remaining_counts = {
                "documents": remaining[0],
                "pages": remaining[1],
                "evidence": remaining[2],
                "outbox": remaining[3],
            }
        finally:
            verify_conn.close()

        if any(remaining_counts.values()):
            raise VerificationFailure(f"Rollback left synthetic records behind: {remaining_counts}")

        return {
            "step": "Phase 2E Step 6",
            "status": "PASS",
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "checks": {
                "live_document_page_evidence_write": "PASS",
                "foreign_key_page_link": "PASS",
                "duplicate_replay_stable_ids": "PASS",
                "outbox_deduplicated_without_schema_change": "PASS",
                "forced_check_violation_triggered": "PASS",
                "full_transaction_rollback": "PASS",
                "synthetic_rows_remaining": "0",
            },
            "observed_inside_transaction": observed,
            "post_rollback_counts": remaining_counts,
            "safety": {
                "real_documents_modified": False,
                "schema_changed": False,
                "qdrant_accessed": False,
                "synthetic_rows_committed": False,
                "note": "All synthetic writes were inside one outer transaction and were rolled back after a deliberate CHECK-constraint violation."
            },
        }
    finally:
        conn.close()


if __name__ == "__main__":
    try:
        result = run_verification()
        print(json.dumps(result, indent=2, ensure_ascii=False))
        raise SystemExit(0)
    except Exception as exc:
        print(json.dumps({
            "step": "Phase 2E Step 6",
            "status": "FAIL",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "safety_note": "Review the error before retrying. Do not manually delete records based on this message."
        }, indent=2, ensure_ascii=False))
        raise SystemExit(1)
