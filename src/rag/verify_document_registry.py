import sqlite3
from pathlib import Path

DB = Path(
    r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG"
    r"\data\database\document_registry.sqlite3"
)

if not DB.exists():
    raise FileNotFoundError(DB)

con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row

try:
    print("========== DATABASE INTEGRITY ==========")
    print("Integrity:", con.execute(
        "PRAGMA integrity_check"
    ).fetchone()[0])

    fk_errors = con.execute(
        "PRAGMA foreign_key_check"
    ).fetchall()
    print("Foreign key errors:", len(fk_errors))

    print("\n========== KNOWLEDGE BASES ==========")
    for row in con.execute("""
        SELECT kb.id, kb.name,
               COUNT(DISTINCT d.id) AS documents,
               COALESCE(SUM(d.page_count), 0) AS pages
        FROM knowledge_bases kb
        LEFT JOIN documents d
            ON d.knowledge_base_id = kb.id
        GROUP BY kb.id, kb.name
        ORDER BY kb.name
    """):
        print(
            f"{row['id']:<18} "
            f"{row['name']:<12} "
            f"Documents={row['documents']} "
            f"Pages={row['pages']}"
        )

    print("\n========== REGISTERED DOCUMENTS ==========")
    for row in con.execute("""
        SELECT d.id, d.filename, kb.name AS subject,
               d.page_count, d.file_size_bytes,
               d.extraction_method, d.sha256
        FROM documents d
        JOIN knowledge_bases kb
            ON kb.id = d.knowledge_base_id
        ORDER BY kb.name
    """):
        print(f"\nDocument ID: {row['id']}")
        print(f"Subject: {row['subject']}")
        print(f"File: {row['filename']}")
        print(f"Pages: {row['page_count']}")
        print(f"Size: {row['file_size_bytes']:,} bytes")
        print(f"Method: {row['extraction_method']}")
        print(f"SHA256: {row['sha256']}")

    print("\n========== PAGE RECORD VALIDATION ==========")
    errors = []

    for doc in con.execute("""
        SELECT id, filename, page_count
        FROM documents
    """):
        rows = con.execute("""
            SELECT pdf_page_number, page_status
            FROM document_pages
            WHERE document_id = ?
            ORDER BY pdf_page_number
        """, (doc["id"],)).fetchall()

        numbers = [r["pdf_page_number"] for r in rows]

        if len(rows) != doc["page_count"]:
            errors.append(
                f"{doc['id']}: expected {doc['page_count']} "
                f"page records, found {len(rows)}"
            )

        if numbers != list(range(1, doc["page_count"] + 1)):
            errors.append(
                f"{doc['id']}: missing or invalid page numbers"
            )

        print(
            f"{doc['id']}: {len(rows)}/{doc['page_count']} "
            f"page records"
        )

    print("\n========== HINDI OCR STATUS ==========")
    for row in con.execute("""
        SELECT page_status, COUNT(*) AS total
        FROM document_pages
        WHERE document_id = 'DOC_HINDI_001'
        GROUP BY page_status
        ORDER BY page_status
    """):
        print(f"{row['page_status']}: {row['total']}")

    print("\n========== FINAL VALIDATION ==========")

    if fk_errors:
        errors.append("Foreign key validation failed")

    if errors:
        for error in errors:
            print("ERROR:", error)
        raise SystemExit("REGISTRY VALIDATION FAILED")

    print("All document page records are consistent.")
    print("REGISTRY VALIDATION PASSED")

finally:
    con.close()
