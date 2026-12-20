from __future__ import annotations
import os
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = Path(os.environ.get("HINDI_TEACHER_RAG_ROOT", str(DEFAULT_ROOT))).resolve()

CANONICAL_DIR = PROJECT_ROOT / "data" / "processed_documents" / "canonical_pages"
RENDER_FIRST_DIR = PROJECT_ROOT / "data" / "processed_documents" / "render_first_v2"
RAG_V2_DIR = PROJECT_ROOT / "data" / "processed" / "rag_v2"
TEXT_CHUNKS = RAG_V2_DIR / "text_chunks.jsonl"
VISUAL_JOBS = RAG_V2_DIR / "visual_jobs.jsonl"
OCR_JOBS = RAG_V2_DIR / "ocr_jobs.jsonl"
VISUAL_EVIDENCE_DIR = RAG_V2_DIR / "visual_evidence"
VISUAL_REVIEW_FILE = RAG_V2_DIR / "visual_evidence_review.json"
VISUAL_OCR_EVIDENCE_DIR = RAG_V2_DIR / "visual_ocr_evidence"
INDEX_CORPUS = RAG_V2_DIR / "index_corpus.jsonl"
REPORT_DIR = RAG_V2_DIR / "reports"

# The PostgreSQL-backed hybrid pilot has its own dedicated store. Do not point
# this at data/database/qdrant_pg_pilot: that directory belongs to the older
# isolated Step 22F pilot and must remain separate.
QDRANT_DIR = Path(os.environ.get(
    "RAG_QDRANT_DIR", str(PROJECT_ROOT / "data" / "database" / "qdrant_rag_v2")
)).resolve()
COLLECTION = os.environ.get("RAG_QDRANT_COLLECTION", "hindi_teacher_multimodal_v1")
CORPUS_VERSION = "rag-v2.1-hybrid-pilot"

OLLAMA_EMBED_URL = os.environ.get("RAG_OLLAMA_EMBED_URL", "http://127.0.0.1:11434/api/embed")
EMBED_MODEL = os.environ.get("RAG_EMBED_MODEL", "bge-m3")
VECTOR_SIZE = int(os.environ.get("RAG_VECTOR_SIZE", "1024"))
LLAMA_CHAT_URL = os.environ.get("RAG_VISION_CHAT_URL", "http://127.0.0.1:8089/v1/chat/completions")
VISION_MODEL = os.environ.get("RAG_VISION_MODEL", "qwen3.5-9b")
MAX_CHUNK_CHARS = int(os.environ.get("RAG_MAX_CHUNK_CHARS", "1400"))
EMBED_BATCH_SIZE = int(os.environ.get("RAG_EMBED_BATCH_SIZE", "12"))


def ensure_dirs() -> None:
    RAG_V2_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    VISUAL_EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    VISUAL_OCR_EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
