from __future__ import annotations

import getpass
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.rag_v2.postgres_store import connect  # noqa: E402


REQUIRED_TABLES = {
    ("htdoc", "schema_migrations"),
    ("htdoc", "jurisdictions"),
    ("htdoc", "organizations"),
    ("htdoc", "documents"),
    ("htdoc", "document_pages"),
    ("htdoc", "evidence_records"),
    ("htdoc", "document_identifiers"),
    ("htdoc", "document_dates"),
    ("htdoc", "document_parties"),
    ("htdoc", "document_contacts"),
    ("htdoc", "document_relationships"),
    ("htrag", "rag_chunks"),
    ("htrag", "indexing_outbox"),
}


def main() -> int:
    if not (os.environ.get("HINDI_TEACHER_PGPASSWORD") or os.environ.get("PGPASSWORD")):
        os.environ["HINDI_TEACHER_PGPASSWORD"] = getpass.getpass(
            "PostgreSQL password for HindiTeacherAI: "
        )

    conn = connect()
    try:
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            rows = conn.execute("""
                SELECT schemaname, tablename
                FROM pg_tables
                WHERE schemaname IN ('htdoc', 'htrag')
                ORDER BY schemaname, tablename
            """).fetchall()
            actual = {(r[0], r[1]) for r in rows}
            missing = sorted(REQUIRED_TABLES - actual)

            migration = conn.execute("""
                SELECT migration_id, checksum_sha256, applied_at
                FROM htdoc.schema_migrations
                WHERE migration_id = %s
            """, ("001_initial_national_document_schema",)).fetchone()

            trigger = conn.execute("""
                SELECT t.tgenabled
                FROM pg_trigger t
                JOIN pg_class c ON c.oid = t.tgrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'htdoc'
                  AND c.relname = 'documents'
                  AND t.tgname = 'trg_documents_search_vector'
                  AND NOT t.tgisinternal
            """).fetchone()

            counts = {}
            for table, schema in (
                ("documents", "htdoc"),
                ("document_pages", "htdoc"),
                ("evidence_records", "htdoc"),
                ("rag_chunks", "htrag"),
                ("indexing_outbox", "htrag"),
            ):
                counts[f"{schema}.{table}"] = conn.execute(
                    f"SELECT count(*) FROM {schema}.{table}"
                ).fetchone()[0]

        print("DATABASE:", os.environ.get("HINDI_TEACHER_PGDATABASE", "hindi_teacher_ai"))
        print("TABLES FOUND:", len(actual))
        for schema, table in sorted(actual):
            print(f"  {schema}.{table}")
        print("MIGRATION 001:", "FOUND" if migration else "MISSING")
        if migration:
            print("MIGRATION CHECKSUM:", migration[1])
            print("APPLIED AT:", migration[2])
        print("DOCUMENT SEARCH TRIGGER:", "ENABLED" if trigger and trigger[0] != "D" else "MISSING/DISABLED")
        print("ROW COUNTS:", counts)

        if missing:
            print("MISSING TABLES:", missing)
            return 2
        if not migration:
            print("ERROR: migration record missing")
            return 3
        if not migration[1] or migration[1].strip() == "GENERATED_BY_APPLY_SCRIPT":
            print("ERROR: migration checksum was not recorded")
            return 4
        if not trigger or trigger[0] == "D":
            print("ERROR: document search trigger is missing or disabled")
            return 5

        print("POSTGRESQL FOUNDATION VERIFIED — READ ONLY")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
