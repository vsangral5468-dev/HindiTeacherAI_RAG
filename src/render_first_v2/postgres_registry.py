from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _connect():
    try:
        from src.rag_v2.postgres_store import connect
    except Exception as exc:
        raise RuntimeError(
            "Cannot import src.rag_v2.postgres_store.connect. "
            "Verify the Phase 2B adapter is installed and importable."
        ) from exc
    return connect()


def _resolve_source_path(raw: str | None) -> Path | None:
    if not raw:
        return None
    path = Path(raw)
    if not path.is_absolute():
        path = PROJECT_ROOT / raw.replace("\\", "/")
    return path.resolve()


def load_registered_documents(document_ids: list[str]) -> dict[str, dict[str, Any]]:
    requested = [str(x).strip() for x in document_ids]
    if not requested or any(not x for x in requested):
        raise ValueError("document_ids must contain non-empty stable keys")

    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT stable_key, title, source_filename, source_uri,
                   source_sha256, page_count, publication_status, metadata
            FROM htdoc.documents
            WHERE stable_key = ANY(%s)
            """,
            (requested,),
        ).fetchall()
    finally:
        conn.close()

    documents = {}
    keys = ("stable_key", "title", "source_filename", "source_uri",
            "source_sha256", "page_count", "publication_status", "metadata")
    for row in rows:
        data = row if isinstance(row, dict) else dict(zip(keys, row))
        stable_key = str(data["stable_key"])
        source_path = _resolve_source_path(data.get("source_uri"))
        if source_path is None and data.get("source_filename"):
            source_path = _resolve_source_path(data["source_filename"])
        metadata = data.get("metadata") or {}
        documents[stable_key] = {
            "id": stable_key,
            "knowledge_base_id": metadata.get("knowledge_base_id"),
            "filename": data.get("source_filename") or (
                source_path.name if source_path else data["title"]),
            "relative_path": str(source_path) if source_path else None,
            "sha256": (data.get("source_sha256") or "").strip() or None,
            "file_size_bytes": None,
            "page_count": data.get("page_count"),
            "status": data.get("publication_status") or "unknown",
            "title": data.get("title"),
            "pdf_path": source_path,
        }

    missing = sorted(set(requested) - set(documents))
    if missing:
        raise RuntimeError(
            "Missing stable document keys in PostgreSQL htdoc.documents: "
            + ", ".join(missing)
        )

    for key, doc in documents.items():
        path = doc["pdf_path"]
        if path is None:
            raise RuntimeError(
                f"PostgreSQL document {key!r} has no source_uri/source_filename."
            )
        if not path.is_file():
            raise FileNotFoundError(
                f"Registered source file for {key!r} does not exist: {path}"
            )
        expected = doc["sha256"]
        if expected:
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            actual = digest.hexdigest()
            if actual.lower() != expected.lower():
                raise RuntimeError(
                    f"SHA-256 mismatch for {key!r}: PostgreSQL={expected}, file={actual}"
                )
    return documents
