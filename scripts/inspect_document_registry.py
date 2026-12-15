from __future__ import annotations

import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "document_registry.sqlite3"

def main() -> int:
    report = {
        "phase": "registry inspection",
        "mode": "READ_ONLY",
        "database_path": str(DB),
        "database_accessed": False,
        "database_modified": False,
        "tables": [],
        "knowledge_base_candidates": [],
        "documents_table": None,
    }

    if not DB.is_file():
        report["error"] = f"Registry database not found: {DB}"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2

    uri = DB.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        report["database_accessed"] = True
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        report["integrity_check"] = integrity

        table_rows = conn.execute("""
            SELECT name, type
            FROM sqlite_master
            WHERE type IN ('table', 'view')
              AND name NOT LIKE 'sqlite_%'
            ORDER BY type, name
        """).fetchall()

        for item in table_rows:
            name = item["name"]
            cols = conn.execute(f'PRAGMA table_info("{name}")').fetchall()
            count = None
            if item["type"] == "table":
                count = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]

            entry = {
                "name": name,
                "type": item["type"],
                "row_count": count,
                "columns": [
                    {"name": c["name"], "type": c["type"], "not_null": bool(c["notnull"]),
                     "primary_key_position": c["pk"]}
                    for c in cols
                ],
            }
            report["tables"].append(entry)

            lower = name.lower()
            if "document" in lower and item["type"] == "table":
                report["documents_table"] = entry

            if any(token in lower for token in ("knowledge", "collection", "corpus", "library")):
                # Return only a small, schema-oriented sample for identifying the correct KB.
                try:
                    sample = conn.execute(f'SELECT * FROM "{name}" LIMIT 5').fetchall()
                    safe_rows = []
                    for row in sample:
                        safe_rows.append({
                            k: row[k] for k in row.keys()
                            if k.lower() in {"id", "name", "title", "slug", "description", "status"}
                        })
                    report["knowledge_base_candidates"].append({
                        "table": name, "sample_rows": safe_rows
                    })
                except sqlite3.Error as exc:
                    report["knowledge_base_candidates"].append({
                        "table": name, "sample_error": str(exc)
                    })
    finally:
        conn.close()

    report["database_modified"] = False
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("integrity_check") == "ok" else 2

if __name__ == "__main__":
    raise SystemExit(main())
