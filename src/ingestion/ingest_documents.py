import argparse
import hashlib
import sqlite3
import uuid
from pathlib import Path
from datetime import datetime, timezone

import fitz
from docx import Document

ROOT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
DB = ROOT / "database" / "metadata" / "hindi_teacher.db"
INPUT = ROOT / "data" / "original_documents"

CHUNK_SIZE = 1200
CHUNK_OVERLAP = 150
NAMESPACE = uuid.UUID("5b76f581-91a4-45f3-9c5a-5212b319cc11")


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def extract_pdf(path):
    pages = []
    with fitz.open(path) as pdf:
        for number, page in enumerate(pdf, start=1):
            text = page.get_text("text").strip()
            if text:
                pages.append((number, text))
    return pages


def extract_docx(path):
    doc = Document(path)
    paragraphs = []
    for paragraph in doc.paragraphs:
        text = paragraph.text.strip()
        if text:
            style = paragraph.style.name if paragraph.style else ""
            paragraphs.append((style, text))

    # Preserve headings as section context in the extracted text.
    pages = []
    current_section = ""
    content = []

    for style, text in paragraphs:
        if style.lower().startswith("heading"):
            current_section = text
        content.append((current_section, text))

    for section, text in content:
        pages.append((None, f"{section}\n{text}" if section else text))

    return pages


def extract_txt(path):
    text = path.read_text(encoding="utf-8-sig", errors="replace").strip()
    return [(None, text)] if text else []


def extract(path):
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return extract_pdf(path)
    if suffix == ".docx":
        return extract_docx(path)
    if suffix == ".txt":
        return extract_txt(path)
    raise ValueError(f"Unsupported file type: {suffix}")


def make_chunks(text):
    text = " ".join(text.split())
    if not text:
        return []

    chunks = []
    start = 0

    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))

        # Prefer ending at a sentence or word boundary.
        if end < len(text):
            boundary = max(
                text.rfind("।", start, end),
                text.rfind(".", start, end),
                text.rfind("?", start, end),
                text.rfind("!", start, end),
                text.rfind(" ", start, end),
            )
            if boundary > start + CHUNK_SIZE // 2:
                end = boundary + 1

        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)

        if end >= len(text):
            break

        start = max(start + 1, end - CHUNK_OVERLAP)

    return chunks


def process_file(path, con):
    file_hash = sha256_file(path)

    existing = con.execute(
        "SELECT document_id FROM documents WHERE sha256 = ?",
        (file_hash,)
    ).fetchone()

    if existing:
        print(f"SKIPPED DUPLICATE: {path.name}")
        return "duplicate"

    document_id = str(uuid.uuid5(NAMESPACE, file_hash))
    pages = extract(path)

    if not pages:
        print(f"NO TEXT EXTRACTED: {path.name}")
        return "empty"

    con.execute("""
        INSERT INTO documents (
            document_id, filename, document_type,
            source_path, sha256, page_count, ingestion_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        document_id,
        path.name,
        path.suffix.lower().lstrip("."),
        str(path.resolve()),
        file_hash,
        len(pages),
        "processing"
    ))

    total_chunks = 0

    for page_number, text in pages:
        for index, chunk in enumerate(make_chunks(text)):
            chunk_id = str(uuid.uuid5(
                NAMESPACE,
                f"{document_id}:{page_number}:{index}:{chunk}"
            ))

            con.execute("""
                INSERT INTO chunks (
                    chunk_id, document_id, chunk_index,
                    content, page_number
                ) VALUES (?, ?, ?, ?, ?)
            """, (
                chunk_id, document_id, total_chunks,
                chunk, page_number
            ))

            con.execute("""
                INSERT INTO chunks_fts (
                    chunk_id, content, section_title,
                    chapter, subject, class_name
                ) VALUES (?, ?, '', '', '', '')
            """, (chunk_id, chunk))

            total_chunks += 1

    con.execute("""
        UPDATE documents
        SET ingestion_status = 'indexed'
        WHERE document_id = ?
    """, (document_id,))

    print(
        f"INGESTED: {path.name} | "
        f"Pages: {len(pages)} | Chunks: {total_chunks}"
    )
    return "success"


def main():
    parser = argparse.ArgumentParser(
        description="Hindi Teacher AI document ingestion"
    )
    parser.add_argument(
        "--path",
        default=str(INPUT),
        help="File or directory to ingest"
    )
    args = parser.parse_args()

    target = Path(args.path)
    if not target.exists():
        raise FileNotFoundError(target)

    if target.is_file():
        files = [target]
    else:
        files = sorted(
            p for p in target.rglob("*")
            if p.is_file() and p.suffix.lower() in {
                ".pdf", ".docx", ".txt"
            }
        )

    con = sqlite3.connect(DB)
    counts = {"success": 0, "duplicate": 0, "empty": 0, "failed": 0}

    try:
        for path in files:
            try:
                with con:
                    result = process_file(path, con)
                counts[result] += 1
            except Exception as exc:
                counts["failed"] += 1
                print(f"FAILED: {path.name} | {exc}")
                with con:
                    con.execute("""
                        INSERT INTO ingestion_errors (
                            stage, error_message
                        ) VALUES (?, ?)
                    """, ("extraction_or_indexing", str(exc)))

    finally:
        con.close()

    print("\n========== INGESTION SUMMARY ==========")
    for key, value in counts.items():
        print(f"{key.upper()}: {value}")


if __name__ == "__main__":
    main()
