from __future__ import annotations

import argparse
import ast
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "src" / "render_first_v2" / "common.py"
SOURCE = ROOT / "src" / "render_first_v2" / "postgres_registry.py"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Replace the Render-First V2 SQLite registry reader with PostgreSQL."
    )
    parser.add_argument("--apply", action="store_true", help="Apply patch; default is preview only.")
    args = parser.parse_args()

    if not TARGET.is_file() or not SOURCE.is_file():
        raise FileNotFoundError(f"Required file missing: {TARGET} or {SOURCE}")

    original = TARGET.read_text(encoding="utf-8-sig")
    tree = ast.parse(original)
    function = next(
        (node for node in tree.body if isinstance(node, ast.FunctionDef)
         and node.name == "load_registered_documents"),
        None,
    )
    if function is None:
        raise RuntimeError("load_registered_documents() not found; no changes made.")

    lines = original.splitlines(keepends=True)
    old_function = "".join(lines[function.lineno - 1:function.end_lineno])
    if "sqlite3.connect" not in old_function or "REGISTRY_DB" not in original:
        raise RuntimeError(
            "common.py is not the expected legacy SQLite version. "
            "It may already be patched; inspect it before retrying."
        )

    replacement = (
        "def load_registered_documents(document_ids: list[str]) -> dict[str, dict[str, Any]]:\n"
        "    from postgres_registry import load_registered_documents as _load\n"
        "    return _load(document_ids)\n"
    )
    updated = (
        "".join(lines[:function.lineno - 1])
        + replacement
        + "".join(lines[function.end_lineno:])
    )
    updated = updated.replace("import sqlite3\n", "")
    updated = updated.replace(
        'REGISTRY_DB = PROJECT_ROOT / "data" / "database" / "document_registry.sqlite3"\n',
        "",
    )
    ast.parse(updated)

    print("PHASE 2C POSTGRES REGISTRY PATCH")
    print("Mode:", "APPLY" if args.apply else "PREVIEW ONLY")
    print("Legacy SQLite reader: FOUND")
    print("PostgreSQL bridge module: FOUND")
    print("Updated syntax validation: PASS")
    print("Source/destination self-copy: ELIMINATED")
    print("Database accessed: NO")
    print("Qdrant accessed: NO")

    if not args.apply:
        print("No files changed. Add --apply only after reviewing this preview.")
        return 0

    backup = ROOT / "_backups" / f"phase2c_postgres_registry_retry_{datetime.now():%Y%m%d_%H%M%S}"
    backup.mkdir(parents=True, exist_ok=False)
    shutil.copy2(TARGET, backup / "common.py")
    # postgres_registry.py is already extracted at SOURCE. Do not copy it onto itself.
    TARGET.write_text(updated, encoding="utf-8")
    print("Backup:", backup)
    print("PostgreSQL registry bridge installed.")
    print("No database rows changed; no OCR, rendering, or Qdrant work was run.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
