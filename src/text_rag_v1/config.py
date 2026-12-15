from pathlib import Path
import os

ROOT = Path(os.environ.get(
    "HINDI_TEACHER_RAG_ROOT",
    r"F:\AI_Workspace\Projects\HindiTeacherAI_RAG"
)).resolve()

TEXT_CHUNKS = ROOT / "data" / "processed" / "rag_v2" / "text_chunks.jsonl"
OUT_DIR = ROOT / "data" / "processed" / "text_rag_v1"
INDEX_CORPUS = OUT_DIR / "text_index_corpus.jsonl"
REPORT_DIR = OUT_DIR / "reports"
QDRANT_DIR = ROOT / "data" / "database" / "qdrant_text_v1"
COLLECTION = "hindi_teacher_text_v1"
FTS_DB = ROOT / "data" / "database" / "text_rag_fts_v1.sqlite3"

OLLAMA_BASE = os.environ.get("RAG_OLLAMA_BASE", "http://127.0.0.1:11434")
EMBED_URL = OLLAMA_BASE.rstrip("/") + "/api/embed"
CHAT_URL = OLLAMA_BASE.rstrip("/") + "/api/chat"
EMBED_MODEL = os.environ.get("RAG_EMBED_MODEL", "bge-m3:latest")
GEN_MODEL = os.environ.get("RAG_GENERATION_MODEL", "gemma3:4b")
VECTOR_SIZE = int(os.environ.get("RAG_VECTOR_SIZE", "1024"))
EMBED_BATCH_SIZE = int(os.environ.get("RAG_EMBED_BATCH_SIZE", "8"))


def ensure_dirs():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    QDRANT_DIR.parent.mkdir(parents=True, exist_ok=True)
    FTS_DB.parent.mkdir(parents=True, exist_ok=True)

