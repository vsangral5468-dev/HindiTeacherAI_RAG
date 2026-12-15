import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

PROJECT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
PDF_DIR = PROJECT / "data" / "original_documents"
OCR_DIR = PROJECT / "data" / "processed" / "bodhan_ocr"
MANIFEST_PATH = OCR_DIR / "manifest.json"
DB_PATH = PROJECT / "data" / "database" / "document_registry.sqlite3"

KNOWLEDGE_BASES = [
    ("KB_HINDI", "Hindi", "Hindi language and literature"),
    ("KB_ENGLISH", "English", "English language and literature"),
    ("KB_PHYSICS", "Physics", "Physics documents"),
    ("KB_CHEMISTRY", "Chemistry", "Chemistry documents"),
    ("KB_BIOLOGY", "Biology", "Biology and life sciences"),
]

DOCUMENTS = [
    {
        "id": "DOC_HINDI_001",
        "kb": "KB_HINDI",
        "filename": "Hindi_Textbook.pdf",
        "method": "bodhan_indic_ocr_cpu",
    },
    {
        "id": "DOC_ENGLISH_001",
        "kb": "KB_ENGLISH",
        "filename": "Class 6 English Poorvi Chapter 1 Fables And Folk Tales.pdf",
        "method": "pymupdf_native",
    },
    {
        "id": "DOC_CHEMISTRY_001",
        "kb": "KB_CHEMISTRY",
        "filename": "9. Atomic Foundations of Matter.pdf",
        "method": "pymupdf_native",
    },
    {
        "id": "DOC_BIOLOGY_001",
        "kb": "KB_BIOLOGY",
        "filename": "2. Cell - The Building Block of Life.pdf",
        "method": "pymupdf_native",
    },
]


def now():
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def pdf_page_count(path):
    try:
        import pymupdf
        document = pymupdf.open(path)
    except ImportError:
        import fitz
        document = fitz.open(path)

    try:
        return len(document)
    finally:
        document.close()


def relative(path):
    try:
        return str(path.relative_to(PROJECT))
    except ValueError:
        return str(path)


def create_schema(connection):
    connection.executescript("""
    PRAGMA foreign_keys = ON;

    CREATE TABLE IF NOT EXISTS knowledge_bases (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        description TEXT,
        enabled INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS documents (
        id TEXT PRIMARY KEY,
        knowledge_base_id TEXT NOT NULL,
        filename TEXT NOT NULL,
        relative_path TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        file_size_bytes INTEGER NOT NULL,
        page_count INTEGER NOT NULL,
        extraction_method TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'registered',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (knowledge_base_id)
            REFERENCES knowledge_bases(id),
        UNIQUE (knowledge_base_id, sha256)
    );

    CREATE TABLE IF NOT EXISTS document_pages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        document_id TEXT NOT NULL,
        pdf_page_number INTEGER NOT NULL,
        page_status TEXT NOT NULL DEFAULT 'pending',
        extraction_method TEXT NOT NULL,
        text_path TEXT,
        json_path TEXT,
        markdown_path TEXT,
        processing_seconds REAL,
        block_count INTEGER,
        character_count INTEGER,
        last_error TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (document_id)
            REFERENCES documents(id) ON DELETE CASCADE,
        UNIQUE (document_id, pdf_page_number)
    );

    CREATE INDEX IF NOT EXISTS idx_documents_kb
        ON documents(knowledge_base_id);

    CREATE INDEX IF NOT EXISTS idx_pages_document_status
        ON document_pages(document_id, page_status);

    CREATE INDEX IF NOT EXISTS idx_pages_document_number
        ON document_pages(document_id, pdf_page_number);
    """)


def main():
    if not PDF_DIR.exists():
        raise FileNotFoundError(f"PDF directory missing: {PDF_DIR}")

    manifest = {}
    if MANIFEST_PATH.exists():
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    hindi_manifest = manifest.get("pages", {})

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row

    try:
        create_schema(connection)

        timestamp = now()

        with connection:
            for kb_id, name, description in KNOWLEDGE_BASES:
                connection.execute("""
                    INSERT INTO knowledge_bases
                        (id, name, description, enabled, created_at)
                    VALUES (?, ?, ?, 1, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        name = excluded.name,
                        description = excluded.description,
                        enabled = 1
                """, (kb_id, name, description, timestamp))

            for item in DOCUMENTS:
                pdf_path = PDF_DIR / item["filename"]

                if not pdf_path.exists():
                    raise FileNotFoundError(
                        f"Original PDF missing: {pdf_path}"
                    )

                pages = pdf_page_count(pdf_path)
                file_size = pdf_path.stat().st_size
                file_hash = sha256_file(pdf_path)

                connection.execute("""
                    INSERT INTO documents (
                        id, knowledge_base_id, filename, relative_path,
                        sha256, file_size_bytes, page_count,
                        extraction_method, status, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'registered', ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        knowledge_base_id = excluded.knowledge_base_id,
                        filename = excluded.filename,
                        relative_path = excluded.relative_path,
                        sha256 = excluded.sha256,
                        file_size_bytes = excluded.file_size_bytes,
                        page_count = excluded.page_count,
                        extraction_method = excluded.extraction_method,
                        updated_at = excluded.updated_at
                """, (
                    item["id"], item["kb"], item["filename"],
                    relative(pdf_path), file_hash, file_size, pages,
                    item["method"], timestamp, timestamp
                ))

                for page_number in range(1, pages + 1):
                    connection.execute("""
                        INSERT OR IGNORE INTO document_pages (
                            document_id, pdf_page_number,
                            page_status, extraction_method,
                            created_at, updated_at
                        )
                        VALUES (?, ?, 'pending', ?, ?, ?)
                    """, (
                        item["id"], page_number, item["method"],
                        timestamp, timestamp
                    ))

                # Synchronize only pages explicitly recorded in the
                # existing Bodhan manifest. Never reset other pages.
                if item["id"] == "DOC_HINDI_001":
                    for page_key, record in hindi_manifest.items():
                        page_number = int(page_key)

                        if not 1 <= page_number <= pages:
                            continue

                        json_name = record.get("json_file")
                        md_name = record.get("markdown_file")

                        json_path = OCR_DIR / json_name if json_name else None
                        md_path = OCR_DIR / md_name if md_name else None

                        json_exists = (
                            json_path is not None and json_path.exists()
                        )
                        md_exists = (
                            md_path is not None and md_path.exists()
                        )

                        # A page is only marked completed when the
                        # manifest says completed AND both files exist.
                        manifest_status = record.get("status", "pending")
                        page_status = manifest_status

                        if manifest_status == "completed":
                            if not (json_exists and md_exists):
                                page_status = "incomplete_output"

                        connection.execute("""
                            UPDATE document_pages
                            SET page_status = ?,
                                extraction_method = ?,
                                json_path = ?,
                                markdown_path = ?,
                                processing_seconds = ?,
                                block_count = ?,
                                character_count = ?,
                                last_error = ?,
                                updated_at = ?
                            WHERE document_id = ?
                              AND pdf_page_number = ?
                        """, (
                            page_status,
                            item["method"],
                            relative(json_path) if json_exists else None,
                            relative(md_path) if md_exists else None,
                            record.get("total_seconds")
                                or record.get("processing_seconds"),
                            record.get("block_count"),
                            record.get("character_count"),
                            record.get("error"),
                            timestamp,
                            item["id"],
                            page_number
                        ))

                print(
                    f"REGISTERED: {item['filename']} | "
                    f"{pages} pages | {file_size:,} bytes"
                )

        print("\n========== REGISTRY SUMMARY ==========")

        for row in connection.execute("""
            SELECT
                kb.id,
                kb.name,
                COUNT(DISTINCT d.id) AS document_count,
                COALESCE(SUM(d.page_count), 0) AS total_pages
            FROM knowledge_bases kb
            LEFT JOIN documents d
                ON d.knowledge_base_id = kb.id
            GROUP BY kb.id, kb.name
            ORDER BY kb.name
        """):
            print(
                f"{row['name']}: "
                f"{row['document_count']} documents, "
                f"{row['total_pages']} pages"
            )

        print("\n========== PAGE PROCESSING STATUS ==========")

        for row in connection.execute("""
            SELECT
                p.page_status,
                COUNT(*) AS page_count
            FROM document_pages p
            JOIN documents d ON d.id = p.document_id
            WHERE d.id = 'DOC_HINDI_001'
            GROUP BY p.page_status
            ORDER BY p.page_status
        """):
            print(f"{row['page_status']}: {row['page_count']}")

        print("\nDATABASE:", DB_PATH)
        print("REGISTRY INITIALIZATION SUCCESSFUL")

    finally:
        connection.close()


if __name__ == "__main__":
    main()
