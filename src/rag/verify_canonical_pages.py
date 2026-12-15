import json
import sqlite3
from pathlib import Path

project = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
db = project / "data/database/document_registry.sqlite3"

con = sqlite3.connect(db)
con.row_factory = sqlite3.Row

errors = []
total = 0

try:
    print("========== CANONICAL PAGE VALIDATION ==========")

    for row in con.execute("""
        SELECT d.id, d.knowledge_base_id,
               COUNT(p.id) AS expected_pages,
               SUM(CASE WHEN p.canonical_path IS NOT NULL
                        THEN 1 ELSE 0 END) AS converted_pages
        FROM documents d
        JOIN document_pages p ON p.document_id = d.id
        WHERE d.id IN (
            'DOC_HINDI_001',
            'DOC_ENGLISH_001',
            'DOC_CHEMISTRY_001',
            'DOC_BIOLOGY_001'
        )
        AND p.page_status = 'completed'
        GROUP BY d.id, d.knowledge_base_id
    """):
        print(
            f"{row['id']}: "
            f"{row['converted_pages']}/{row['expected_pages']}"
        )

    pages = con.execute("""
        SELECT d.id, p.pdf_page_number, p.canonical_path
        FROM documents d
        JOIN document_pages p ON p.document_id = d.id
        WHERE d.id IN (
            'DOC_HINDI_001',
            'DOC_ENGLISH_001',
            'DOC_CHEMISTRY_001',
            'DOC_BIOLOGY_001'
        )
        AND p.page_status = 'completed'
        ORDER BY d.id, p.pdf_page_number
    """).fetchall()

    for page in pages:
        total += 1

        if not page["canonical_path"]:
            errors.append(
                f"Missing canonical path: {page['id']} "
                f"page {page['pdf_page_number']}"
            )
            continue

        path = project / page["canonical_path"]

        if not path.exists():
            errors.append(f"Missing file: {path}")
            continue

        try:
            data = json.loads(path.read_text(encoding="utf-8"))

            if data["document"]["document_id"] != page["id"]:
                errors.append(f"Document ID mismatch: {path}")

            if data["source"]["pdf_page_number"] != page["pdf_page_number"]:
                errors.append(f"Page number mismatch: {path}")

            if data["schema_version"] != "1.0":
                errors.append(f"Schema version mismatch: {path}")

            if "content" not in data or "blocks" not in data["content"]:
                errors.append(f"Missing content blocks: {path}")

        except Exception as exc:
            errors.append(f"Invalid JSON {path}: {exc}")

    print("\nPages checked:", total)

    if errors:
        for error in errors:
            print("ERROR:", error)
        raise SystemExit("CANONICAL VALIDATION FAILED")

    print("All canonical records passed structural validation.")
    print("CANONICAL VALIDATION PASSED")

finally:
    con.close()
