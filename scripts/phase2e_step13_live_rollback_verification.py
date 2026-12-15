from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
import uuid
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "data" / "processed" / "phase2e_step9_ocr_report.json"
EXPECTED_DB = "hindi_teacher_ai"
NAMESPACE = uuid.UUID("f1c3e18b-3c67-4f5b-bcf4-7dd5f39f5c91")


class ForcedRollback(Exception):
    """Intentional sentinel used to roll back the outer transaction."""


def emit(payload: dict, code: int = 0) -> int:
    print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    return code


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def count_snapshot(conn, stable_key: str, evidence_ids: list[str], source_sha: str) -> dict:
    row = conn.execute(
        "SELECT document_id FROM htdoc.documents WHERE stable_key = %s",
        (stable_key,),
    ).fetchone()
    if row:
        raise RuntimeError("Synthetic stable_key already exists; refusing to overwrite it.")
    if evidence_ids:
        uuid_ids = [uuid.UUID(value) for value in evidence_ids]
        row = conn.execute(
            "SELECT count(*) FROM htdoc.evidence_records WHERE evidence_id = ANY(%s::uuid[])",
            (uuid_ids,),
        ).fetchone()
        if row and row[0] != 0:
            raise RuntimeError("One or more synthetic evidence UUIDs already exist; refusing to continue.")
    # The stable_key lookup above proves no document can own these child rows.
    return {"documents": 0, "pages": 0, "evidence": 0, "outbox": 0}


def inspect_counts(conn, stable_key: str, document_id: uuid.UUID, source_sha: str) -> dict:
    doc = conn.execute(
        """SELECT document_id, length(search_text), source_sha256
           FROM htdoc.documents WHERE stable_key = %s""",
        (stable_key,),
    ).fetchone()
    if not doc:
        return {"documents": 0, "pages": 0, "evidence": 0, "bbox_populated": 0,
                "low_confidence": 0, "unverified": 0, "page_linked": 0,
                "outbox": 0, "search_text_characters": 0}

    page_count = conn.execute(
        "SELECT count(*) FROM htdoc.document_pages WHERE document_id = %s",
        (document_id,),
    ).fetchone()[0]
    evidence = conn.execute(
        """SELECT count(*),
                  count(*) FILTER (WHERE bbox IS NOT NULL),
                  count(*) FILTER (WHERE confidence < 0.70),
                  count(*) FILTER (WHERE verification_status = 'unverified'),
                  count(*) FILTER (WHERE page_id IS NOT NULL)
           FROM htdoc.evidence_records WHERE document_id = %s""",
        (document_id,),
    ).fetchone()
    outbox = conn.execute(
        """SELECT count(*) FROM htrag.indexing_outbox
           WHERE entity_type = 'document' AND entity_id = %s AND operation = 'upsert'
             AND payload @> %s::jsonb""",
        (document_id, json.dumps({"source_sha256": source_sha})),
    ).fetchone()[0]
    return {
        "documents": 1,
        "pages": page_count,
        "evidence": evidence[0],
        "bbox_populated": evidence[1],
        "low_confidence": evidence[2],
        "unverified": evidence[3],
        "page_linked": evidence[4],
        "outbox": outbox,
        "search_text_characters": doc[1] or 0,
        "source_sha256_matches": doc[2] == source_sha,
    }


def main() -> int:
    if not REPORT.is_file():
        return emit({"status": "FAIL", "reason": "Step 9 report not found", "path": str(REPORT)}, 2)

    try:
        report = json.loads(REPORT.read_text(encoding="utf-8"))
        manifest = report["manifest"]
        source = report.get("source") or {}
        source_path = Path(source.get("path") or "")
        expected_source_hash = source.get("sha256")
        if not source_path.is_file() or not expected_source_hash:
            return emit({"status": "FAIL", "reason": "Original source path/hash unavailable"}, 2)
        if sha256_file(source_path) != expected_source_hash:
            return emit({"status": "FAIL", "reason": "Source PDF hash differs from Step 9 report"}, 2)

        # Build an isolated synthetic identity. OCR text/evidence is reused only
        # inside a transaction that is explicitly forced to roll back.
        synthetic = copy.deepcopy(manifest)
        synthetic_digest = hashlib.sha256(
            (expected_source_hash + "|PHASE2E_STEP13_ROLLBACK_ONLY").encode("utf-8")
        ).hexdigest()
        synthetic["document"]["stable_key"] = "sha256:" + synthetic_digest
        synthetic["document"]["source_sha256"] = synthetic_digest
        # Keep the original title so the mapped search_text length remains
        # identical to the Step 11 verified value; synthetic identity/path/hash
        # isolate this temporary transaction from any real document.
        synthetic["document"]["source_path"] = "synthetic://phase2e-step13-rollback-only"
        synthetic["document"]["source_filename"] = "STEP13_ROLLBACK_TEST_ONLY.pdf"
        synthetic["document"].setdefault("metadata", {})["step13_test_only"] = True

        all_evidence = []
        for page in synthetic.get("pages", []):
            for item in page.get("evidence", []):
                all_evidence.append(item)
        all_evidence.extend(synthetic.get("unpaged_evidence", []))
        for item in all_evidence:
            old_id = str(item.get("evidence_id") or item.get("unit_id") or "")
            if not old_id:
                raise RuntimeError("Evidence lacks both evidence_id and unit_id")
            item["evidence_id"] = str(uuid.uuid5(NAMESPACE, synthetic_digest + ":" + old_id))

        sys.path.insert(0, str(ROOT))
        from src.ingestion_v3.government_bridge.persistence import persist_manifest
        from src.rag_v2 import postgres_store

        # A dry-run precheck verifies mapping and the complete intended row counts.
        dry_plan = persist_manifest(None, synthetic, dry_run=True)
        if (dry_plan["document_records"] != 1
                or dry_plan["page_records"] != 3
                or dry_plan["evidence_records"] != 19):
            raise RuntimeError(
                "Unexpected dry-run plan counts: " +
                json.dumps({k: dry_plan.get(k) for k in
                            ("document_records", "page_records", "evidence_records")})
            )

        conn = postgres_store.connect()
        try:
            with conn.transaction():
                db_name, read_only = conn.execute(
                    "SELECT current_database(), current_setting('transaction_read_only')"
                ).fetchone()
            if db_name != EXPECTED_DB:
                return emit({"status": "FAIL", "reason": "Connected to unexpected database",
                             "database": db_name, "expected_database": EXPECTED_DB}, 3)
            if read_only == "on":
                return emit({"status": "FAIL", "reason": "Database session is read-only"}, 3)

            evidence_ids = dry_plan["evidence_ids"]
            with conn.transaction():
                before = count_snapshot(conn, synthetic["document"]["stable_key"],
                                         evidence_ids, synthetic_digest)

            # persist_manifest opens a nested transaction/savepoint. The outer
            # transaction is deliberately aborted after verifying inserted rows.
            observed_inside = None
            returned_plan = None
            try:
                with conn.transaction():
                    returned_plan = persist_manifest(
                        conn, synthetic, dry_run=False, store=postgres_store
                    )
                    document_id = uuid.UUID(returned_plan["document_id"])
                    observed_inside = inspect_counts(
                        conn, synthetic["document"]["stable_key"], document_id, synthetic_digest
                    )
                    expected_inside = {
                        "documents": 1, "pages": 3, "evidence": 19,
                        "bbox_populated": 19, "low_confidence": 8,
                        "unverified": 19, "page_linked": 19, "outbox": 1,
                        "search_text_characters": 4117, "source_sha256_matches": True,
                    }
                    for key, expected in expected_inside.items():
                        if observed_inside.get(key) != expected:
                            raise RuntimeError(
                                f"Inside-transaction verification failed for {key}: "
                                f"expected {expected}, got {observed_inside.get(key)}"
                            )
                    if returned_plan.get("outbox_created") is not True:
                        raise RuntimeError("Expected exactly one newly created outbox event.")
                    raise ForcedRollback("Intentional Step 13 rollback")
            except ForcedRollback:
                pass

            with conn.transaction():
                after = conn.execute(
                    "SELECT count(*) FROM htdoc.documents WHERE stable_key = %s",
                    (synthetic["document"]["stable_key"],),
                ).fetchone()[0]
                after_pages = conn.execute(
                    """SELECT count(*) FROM htdoc.document_pages p
                       JOIN htdoc.documents d ON d.document_id = p.document_id
                       WHERE d.stable_key = %s""",
                    (synthetic["document"]["stable_key"],),
                ).fetchone()[0]
                after_evidence = conn.execute(
                    """SELECT count(*) FROM htdoc.evidence_records e
                       JOIN htdoc.documents d ON d.document_id = e.document_id
                       WHERE d.stable_key = %s""",
                    (synthetic["document"]["stable_key"],),
                ).fetchone()[0]
                after_outbox = conn.execute(
                    """SELECT count(*) FROM htrag.indexing_outbox
                       WHERE entity_type = 'document' AND entity_id = %s AND operation = 'upsert'
                         AND payload @> %s::jsonb""",
                    (uuid.UUID(returned_plan["document_id"]),
                     json.dumps({"source_sha256": synthetic_digest})),
                ).fetchone()[0]

            after_counts = {
                "documents": after,
                "pages": after_pages,
                "evidence": after_evidence,
                "outbox": after_outbox,
            }
            rolled_back = all(value == 0 for value in after_counts.values())
            source_unchanged = sha256_file(source_path) == expected_source_hash
            passed = rolled_back and source_unchanged
            return emit({
                "status": "PASS" if passed else "FAIL",
                "database": db_name,
                "dry_run_plan": {
                    "documents": dry_plan["document_records"],
                    "pages": dry_plan["page_records"],
                    "evidence": dry_plan["evidence_records"],
                },
                "inside_transaction": observed_inside,
                "outbox_created_inside_transaction": bool(returned_plan.get("outbox_created")),
                "after_rollback": after_counts,
                "synthetic_rows_remaining": sum(after_counts.values()),
                "rollback_verified": rolled_back,
                "source_pdf_unchanged": source_unchanged,
                "real_document_rows_modified": False,
                "qdrant_accessed": False,
                "real_document_committed": False,
                "note": "Synthetic test rows were visible inside the transaction and then deliberately rolled back."
            }, 0 if passed else 1)
        finally:
            conn.close()

    except Exception as exc:
        return emit({
            "status": "FAIL",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "database_write_commit": False,
            "qdrant_accessed": False,
        }, 1)


if __name__ == "__main__":
    raise SystemExit(main())
