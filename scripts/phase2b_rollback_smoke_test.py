from __future__ import annotations

import sys
import uuid
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.rag_v2 import postgres_store as store  # noqa: E402


class _RollbackProbe(Exception):
    """Expected exception used only to force transaction rollback."""


def main() -> int:
    run_id = uuid.uuid4().hex
    conn = None
    checks: list[str] = []

    try:
        conn = store.connect()
        db_name = conn.execute("SELECT current_database()").fetchone()[0]
        server_version = conn.execute("SHOW server_version").fetchone()[0]

        if db_name != "hindi_teacher_ai":
            raise RuntimeError(
                f"Safety stop: connected to {db_name!r}, expected 'hindi_teacher_ai'."
            )

        print(f"Database: {db_name}")
        print(f"PostgreSQL: {server_version}")
        print("Mode: ROLLBACK-ONLY; no application rows will be committed.")
        # End the read-only connection-startup transaction so the following
        # transaction block is the top-level transaction being rolled back.
        conn.commit()

        try:
            with conn.transaction():
                # 1. Jurisdiction and organization
                jurisdiction_id = store.upsert_jurisdiction(conn, {
                    "jurisdiction_type": "country",
                    "code": f"SMOKE-{run_id[:10]}",
                    "name": f"Rollback Smoke Country {run_id}",
                    "country_code": "IN",
                    "source_note": "Temporary rollback-only adapter verification",
                })
                checks.append("jurisdiction")

                organization_id = store.upsert_organization(conn, {
                    "jurisdiction_id": jurisdiction_id,
                    "organization_type": "other",
                    "official_name": f"Rollback Smoke Organization {run_id}",
                })
                checks.append("organization")

                # 2. Two documents, needed for relationship FK validation
                document_id = store.upsert_document(conn, {
                    "stable_key": f"rollback-smoke-{run_id}-a",
                    "title": f"Rollback Smoke Document A {run_id}",
                    "document_type": "unknown",
                    "language_code": "en",
                    "language_codes": ["en"],
                    "issuing_org_id": organization_id,
                    "jurisdiction_id": jurisdiction_id,
                    "publication_status": "unknown",
                    "effective_status": "unknown",
                    "metadata": {"smoke_test": True, "run_id": run_id},
                    "search_text": "rollback smoke test",
                })
                checks.append("document")

                second_document_id = store.upsert_document(conn, {
                    "stable_key": f"rollback-smoke-{run_id}-b",
                    "title": f"Rollback Smoke Document B {run_id}",
                    "document_type": "unknown",
                    "language_code": "en",
                    "language_codes": ["en"],
                    "publication_status": "unknown",
                    "effective_status": "unknown",
                    "metadata": {"smoke_test": True, "run_id": run_id},
                    "search_text": "rollback smoke test",
                })
                checks.append("second_document")

                # 3. Page and evidence
                page_id = store.upsert_page(conn, {
                    "document_id": document_id,
                    "page_number": 1,
                    "page_label": "1",
                    "native_text": "Temporary smoke-test text",
                    "extracted_text": "Temporary smoke-test text",
                    "text_language": "en",
                    "extraction_method": "native_text",
                    "page_metadata": {"smoke_test": True},
                })
                checks.append("page")

                evidence_id = store.upsert_evidence(conn, {
                    "document_id": document_id,
                    "page_id": page_id,
                    "evidence_type": "native_text",
                    "field_path": "smoke_test",
                    "evidence_text": "Temporary smoke-test evidence",
                    "page_number": 1,
                    "confidence": 1.0,
                    "verification_status": "unverified",
                    "provenance": {"smoke_test": True, "run_id": run_id},
                })
                checks.append("evidence")

                # Retry evidence using same explicit ID; should update, not duplicate.
                evidence_retry_id = store.upsert_evidence(conn, {
                    "evidence_id": evidence_id,
                    "document_id": document_id,
                    "page_id": page_id,
                    "evidence_type": "native_text",
                    "field_path": "smoke_test",
                    "evidence_text": "Temporary smoke-test evidence updated",
                    "page_number": 1,
                    "confidence": 1.0,
                    "verification_status": "unverified",
                    "provenance": {"smoke_test": True, "run_id": run_id},
                })
                if evidence_retry_id != evidence_id:
                    raise AssertionError("Evidence upsert retry returned a different ID.")
                checks.append("evidence_conflict_retry")

                # 4. Normalized extracted metadata
                contact_id = store.upsert_contact(conn, {
                    "document_id": document_id,
                    "contact_type": "email",
                    "contact_value": f"smoke-{run_id}@example.invalid",
                    "normalized_value": f"smoke-{run_id}@example.invalid",
                    "context_label": "temporary smoke test",
                    "evidence_id": evidence_id,
                    "confidence": 1.0,
                })
                if not contact_id:
                    raise AssertionError("Contact upsert returned no ID.")
                checks.append("contact")

                date_id = store.upsert_date(conn, {
                    "document_id": document_id,
                    "date_type": "order_date",
                    "date_value": date(2026, 1, 2),
                    "date_text": "02-01-2026",
                    "calendar_system": "gregorian",
                    "evidence_id": evidence_id,
                    "confidence": 1.0,
                })
                if not date_id:
                    raise AssertionError("Date upsert returned no ID.")
                checks.append("date")

                identifier_id = store.upsert_identifier(conn, {
                    "document_id": document_id,
                    "identifier_type": "smoke_test_reference",
                    "identifier_value": f"SMOKE/{run_id}",
                    "normalized_value": f"smoke/{run_id}",
                    "issuing_authority": "Temporary smoke test",
                    "evidence_id": evidence_id,
                })
                checks.append("identifier")

                party_id = store.upsert_party(conn, {
                    "document_id": document_id,
                    "person_name": f"Smoke Test Officer {run_id}",
                    "role": "signatory",
                    "designation": "Test only",
                    "organization_id": organization_id,
                    "jurisdiction_id": jurisdiction_id,
                    "evidence_id": evidence_id,
                    "party_metadata": {"smoke_test": True},
                })
                checks.append("party")

                relationship_id = store.upsert_relationship(conn, {
                    "source_document_id": document_id,
                    "target_document_id": second_document_id,
                    "relationship_type": "related_to",
                    "evidence_id": evidence_id,
                    "notes": "Temporary rollback-only relationship",
                })
                checks.append("relationship")

                # 5. RAG chunk and outbox
                chunk_id = store.upsert_chunk(conn, {
                    "stable_chunk_key": f"rollback-smoke-chunk-{run_id}",
                    "document_id": document_id,
                    "page_id": page_id,
                    "evidence_id": evidence_id,
                    "chunk_index": 0,
                    "evidence_type": "native_text",
                    "language_code": "en",
                    "chunk_text": "Temporary rollback-only RAG chunk.",
                    "corpus_version": "rollback-smoke-v1",
                })
                checks.append("rag_chunk")

                outbox_id = store.enqueue_indexing(
                    conn,
                    "document",
                    document_id,
                    "upsert",
                    {"smoke_test": True, "run_id": run_id},
                )
                checks.append("indexing_outbox")

                # Assert all records can be read inside this transaction.
                expected = {
                    "documents": conn.execute(
                        "SELECT count(*) FROM htdoc.documents WHERE stable_key = %s",
                        (f"rollback-smoke-{run_id}-a",),
                    ).fetchone()[0],
                    "pages": conn.execute(
                        "SELECT count(*) FROM htdoc.document_pages WHERE page_id = %s",
                        (page_id,),
                    ).fetchone()[0],
                    "evidence": conn.execute(
                        "SELECT count(*) FROM htdoc.evidence_records WHERE evidence_id = %s",
                        (evidence_id,),
                    ).fetchone()[0],
                    "contacts": conn.execute(
                        "SELECT count(*) FROM htdoc.document_contacts WHERE contact_id = %s",
                        (contact_id,),
                    ).fetchone()[0],
                    "dates": conn.execute(
                        "SELECT count(*) FROM htdoc.document_dates WHERE document_date_id = %s",
                        (date_id,),
                    ).fetchone()[0],
                    "identifiers": conn.execute(
                        "SELECT count(*) FROM htdoc.document_identifiers WHERE identifier_id = %s",
                        (identifier_id,),
                    ).fetchone()[0],
                    "parties": conn.execute(
                        "SELECT count(*) FROM htdoc.document_parties WHERE party_id = %s",
                        (party_id,),
                    ).fetchone()[0],
                    "relationships": conn.execute(
                        "SELECT count(*) FROM htdoc.document_relationships WHERE relationship_id = %s",
                        (relationship_id,),
                    ).fetchone()[0],
                    "chunks": conn.execute(
                        "SELECT count(*) FROM htrag.rag_chunks WHERE chunk_id = %s",
                        (chunk_id,),
                    ).fetchone()[0],
                    "outbox": conn.execute(
                        "SELECT count(*) FROM htrag.indexing_outbox WHERE outbox_id = %s",
                        (outbox_id,),
                    ).fetchone()[0],
                }
                if any(value != 1 for value in expected.values()):
                    raise AssertionError(f"Read-after-write verification failed: {expected}")
                checks.append("read_after_write_verification")

                # Force rollback of every test row, including the outbox event.
                raise _RollbackProbe()

        except _RollbackProbe:
            pass

        # Confirm no smoke-test document survived the rollback.
        remaining = conn.execute(
            "SELECT count(*) FROM htdoc.documents WHERE stable_key LIKE %s",
            (f"rollback-smoke-{run_id}-%",),
        ).fetchone()[0]
        if remaining != 0:
            raise AssertionError(
                f"Rollback verification failed: {remaining} smoke-test documents remain."
            )

        print("\nROLLBACK SMOKE TEST PASSED")
        print(f"Operations verified: {len(checks)}")
        for name in checks:
            print(f"  PASS: {name}")
        print("Committed test rows remaining: 0")
        print("Qdrant was not accessed.")
        print("Note: PostgreSQL sequences may advance despite transaction rollback.")
        return 0

    except Exception as exc:
        print("\nROLLBACK SMOKE TEST FAILED")
        print(f"{type(exc).__name__}: {exc}")
        print("If the failure occurred inside the transaction, PostgreSQL rolled it back.")
        return 1

    finally:
        if conn is not None:
            conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
