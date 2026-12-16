from pathlib import Path
import sqlite3
from qdrant_client import QdrantClient

ROOT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
QDRANT_DIR = ROOT / "database" / "qdrant"
SQLITE_DIR = ROOT / "database" / "metadata"

QDRANT_DIR.mkdir(parents=True, exist_ok=True)
SQLITE_DIR.mkdir(parents=True, exist_ok=True)

DB = SQLITE_DIR / "hindi_teacher.db"

# Initialize SQLite metadata and full-text search
con = sqlite3.connect(DB)

con.executescript("""
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS documents (
    document_id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    document_type TEXT,
    subject TEXT,
    class_name TEXT,
    chapter TEXT,
    language TEXT DEFAULT 'Hindi',
    source_path TEXT,
    sha256 TEXT,
    page_count INTEGER DEFAULT 0,
    ingestion_status TEXT DEFAULT 'pending',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    page_number INTEGER,
    section_title TEXT,
    chapter TEXT,
    subject TEXT,
    class_name TEXT,
    language TEXT DEFAULT 'Hindi',
    qdrant_point_id TEXT,
    FOREIGN KEY(document_id) REFERENCES documents(document_id)
);

CREATE INDEX IF NOT EXISTS idx_chunks_document
ON chunks(document_id);

CREATE INDEX IF NOT EXISTS idx_chunks_subject
ON chunks(subject);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    chunk_id UNINDEXED,
    content,
    section_title,
    chapter,
    subject,
    class_name,
    tokenize='unicode61'
);

CREATE TABLE IF NOT EXISTS ingestion_errors (
    error_id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id TEXT,
    stage TEXT,
    error_message TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
""")

con.commit()
con.close()

# Initialize persistent local Qdrant
client = QdrantClient(path=str(QDRANT_DIR))
collections = client.get_collections()
client.close()

print("STORAGE INITIALIZATION SUCCESSFUL")
print("SQLite:", DB)
print("Qdrant:", QDRANT_DIR)
print("FTS5: ENABLED")
print("Existing Qdrant collections:", [c.name for c in collections.collections])
