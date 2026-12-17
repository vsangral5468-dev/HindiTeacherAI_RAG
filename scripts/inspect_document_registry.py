from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> int:
    report: dict[str, Any] = {
        "phase": "PostgreSQL document registry inspection",
        "mode": "READ_ONLY",
        "database_accessed": False,
        "database_modified": False,
        "database": None,
        "documents_table": "htdoc.documents",
        "document_count": 0,
        "documents": [],
    }

    conn = None
    try:
        # Use the exact connection factory used by Render-First V2.
        from src.rag_v2.postgres_store import connect

        conn = connect()
        # Enforce read-only mode for this transaction before issuing any query.
        conn.execute("SET TRANSACTION READ ONLY")
        report["database_accessed"] = True

        db_row = conn.execute(
            "SELECT current_database(), current_user, "
            "inet_server_addr()::text, inet_server_port()"
        ).fetchone()
        report["database"] = {
            "name": db_row[0],
            "user": db_row[1],
            "server_address": db_row[2],
            "server_port": db_row[3],
        }

        rows = conn.execute(
            """
            SELECT stable_key, title, source_filename, page_count, publication_status
            FROM htdoc.documents
            ORDER BY stable_key
            """
        ).fetchall()

        report["document_count"] = len(rows)
        report["documents"] = [
            {
                "stable_key": row[0],
                "title": row[1],
                "source_filename": row[2],
                "page_count": row[3],
                "publication_status": row[4],
            }
            for row in rows
        ]
        report["status"] = "SUCCESS"
        return_code = 0

    except Exception as exc:
        report["status"] = "ERROR"
        report["error_type"] = type(exc).__name__
        report["error"] = str(exc)
        return_code = 2

    finally:
        if conn is not None:
            try:
                conn.rollback()
            finally:
                conn.close()
        report["database_modified"] = False
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))

    return return_code


if __name__ == "__main__":
    raise SystemExit(main())
