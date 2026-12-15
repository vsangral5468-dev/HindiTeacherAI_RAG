from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# This utility is intentionally read-only. It does not call persist_manifest().
EXPECTED_TABLES = {
    "htdoc.documents": {
        "columns": {"document_id", "stable_key", "title", "source_sha256"},
        "unique_keys": {("stable_key",)},
    },
    "htdoc.document_pages": {
        "columns": {"page_id", "document_id", "page_number"},
        "unique_keys": {("document_id", "page_number")},
    },
    "htdoc.evidence_records": {
        "columns": {"evidence_id", "document_id", "page_id", "evidence_text"},
        "unique_keys": {("evidence_id",)},
    },
    "htrag.indexing_outbox": {
        "columns": {"outbox_id", "entity_type", "entity_id", "operation", "payload"},
        "unique_keys": set(),
    },
}

REQUIRED_PRIVILEGES = {
    "htdoc.documents": ("INSERT", "UPDATE", "SELECT"),
    "htdoc.document_pages": ("INSERT", "UPDATE", "SELECT"),
    "htdoc.evidence_records": ("INSERT", "UPDATE", "SELECT"),
    "htrag.indexing_outbox": ("INSERT", "SELECT"),
}

SQL_TABLES = """
SELECT table_schema, table_name
FROM information_schema.tables
WHERE table_schema IN ('htdoc', 'htrag')
  AND table_type = 'BASE TABLE'
ORDER BY table_schema, table_name
"""

SQL_COLUMNS = """
SELECT table_schema, table_name, column_name, data_type, udt_name,
       is_nullable, column_default
FROM information_schema.columns
WHERE table_schema IN ('htdoc', 'htrag')
ORDER BY table_schema, table_name, ordinal_position
"""

SQL_INDEXES = """
SELECT schemaname, tablename, indexname, indexdef
FROM pg_indexes
WHERE schemaname IN ('htdoc', 'htrag')
ORDER BY schemaname, tablename, indexname
"""

SQL_CONSTRAINTS = """
SELECT ns.nspname AS schema_name, tbl.relname AS table_name,
       con.conname AS constraint_name, con.contype AS constraint_type,
       pg_get_constraintdef(con.oid, true) AS definition
FROM pg_constraint con
JOIN pg_class tbl ON tbl.oid = con.conrelid
JOIN pg_namespace ns ON ns.oid = tbl.relnamespace
WHERE ns.nspname IN ('htdoc', 'htrag')
ORDER BY ns.nspname, tbl.relname, con.conname
"""

SQL_PRIVILEGES = """
SELECT
    has_table_privilege(current_user, %s, 'SELECT') AS can_select,
    has_table_privilege(current_user, %s, 'INSERT') AS can_insert,
    has_table_privilege(current_user, %s, 'UPDATE') AS can_update
"""

SQL_IDENTITY = """
SELECT current_database(), current_user, current_setting('transaction_read_only') AS transaction_read_only
"""

def _fetch_dicts(conn, sql: str, params=None) -> list[dict[str, Any]]:
    cur = conn.execute(sql, params or ())
    names = [item.name if hasattr(item, "name") else item[0] for item in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]

def _unique_key_matches(index_rows: list[dict[str, Any]], schema: str, table: str, columns: tuple[str, ...]) -> bool:
    # Exact index definitions are inspected; do not infer uniqueness from column presence.
    expected = "(" + ", ".join(columns) + ")"
    for row in index_rows:
        if row["schemaname"] == schema and row["tablename"] == table:
            definition = " ".join(row["indexdef"].lower().split())
            if "create unique index" in definition and expected in definition:
                return True
    return False

def build_report(conn) -> dict[str, Any]:
    # The caller opens a read-only transaction before this function.
    identity = _fetch_dicts(conn, SQL_IDENTITY)[0]
    tables_rows = _fetch_dicts(conn, SQL_TABLES)
    column_rows = _fetch_dicts(conn, SQL_COLUMNS)
    index_rows = _fetch_dicts(conn, SQL_INDEXES)
    constraint_rows = _fetch_dicts(conn, SQL_CONSTRAINTS)

    tables = {f'{r["table_schema"]}.{r["table_name"]}' for r in tables_rows}
    columns_by_table: dict[str, set[str]] = {}
    for row in column_rows:
        key = f'{row["table_schema"]}.{row["table_name"]}'
        columns_by_table.setdefault(key, set()).add(row["column_name"])

    checks = []
    for table, spec in EXPECTED_TABLES.items():
        schema, name = table.split(".")
        present = table in tables
        missing_columns = sorted(spec["columns"] - columns_by_table.get(table, set()))
        missing_unique = [
            list(key) for key in sorted(spec["unique_keys"])
            if not _unique_key_matches(index_rows, schema, name, key)
        ]
        checks.append({
            "table": table,
            "exists": present,
            "missing_columns": missing_columns,
            "missing_required_unique_indexes": missing_unique,
            "pass": present and not missing_columns and not missing_unique,
        })

    privileges = []
    for table, wanted in REQUIRED_PRIVILEGES.items():
        result = _fetch_dicts(conn, SQL_PRIVILEGES, (table, table, table))[0]
        mapping = {"SELECT": result["can_select"], "INSERT": result["can_insert"], "UPDATE": result["can_update"]}
        privileges.append({
            "table": table,
            "required": list(wanted),
            "granted": {p: bool(mapping[p]) for p in ("SELECT", "INSERT", "UPDATE")},
            "pass": all(bool(mapping[p]) for p in wanted),
        })

    outbox_cols = columns_by_table.get("htrag.indexing_outbox", set())
    outbox_jsonb = any(
        r["table_schema"] == "htrag" and r["table_name"] == "indexing_outbox"
        and r["column_name"] == "payload" and r["udt_name"] == "jsonb"
        for r in column_rows
    )
    outbox_check = {
        "payload_is_jsonb": outbox_jsonb,
        "required_columns_present": EXPECTED_TABLES["htrag.indexing_outbox"]["columns"].issubset(outbox_cols),
        "advisory_lock_deduplication": "not_executed_read_only_preflight",
    }

    all_pass = all(x["pass"] for x in checks) and all(x["pass"] for x in privileges) and all(
        (outbox_check["payload_is_jsonb"], outbox_check["required_columns_present"])
    ) and identity["transaction_read_only"] == "on"

    return {
        "report_version": "1.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "database": identity["current_database"],
        "database_user": identity["current_user"],
        "transaction_read_only": identity["transaction_read_only"],
        "overall_status": "PASS" if all_pass else "REVIEW_REQUIRED",
        "checks": checks,
        "privileges": privileges,
        "outbox": outbox_check,
        "constraints": constraint_rows,
        "indexes": index_rows,
        "column_inventory": column_rows,
        "safety": {
            "database_writes_performed": False,
            "schema_changes_performed": False,
            "qdrant_accessed": False,
            "advisory_locks_acquired": False,
            "note": "This preflight only reads PostgreSQL catalog metadata and privilege information."
        }
    }

def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only Phase 2E PostgreSQL schema preflight")
    parser.add_argument("--output", type=Path, help="Optional JSON report path; refuses to overwrite")
    args = parser.parse_args()

    try:
        from src.rag_v2 import postgres_store
        conn = postgres_store.connect()
    except Exception as exc:
        print(f"CONNECTION_FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    try:
        # Force transaction read-only before any catalog query.
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            report = build_report(conn)
    except Exception as exc:
        print(f"PREFLIGHT_FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 3
    finally:
        conn.close()

    rendered = json.dumps(report, ensure_ascii=False, indent=2, default=str)
    print(rendered)
    if args.output:
        target = args.output.resolve()
        if target.exists():
            print(f"REPORT_NOT_WRITTEN: refusing to overwrite {target}", file=sys.stderr)
            return 4
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered + "\n", encoding="utf-8")
        print(f"REPORT_SAVED: {target}")
    return 0 if report["overall_status"] == "PASS" else 1

if __name__ == "__main__":
    raise SystemExit(main())


