from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "render-first-v2.0"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUTPUT_ROOT = PROJECT_ROOT / "data" / "processed_documents" / "render_first_v2"



def safe_document_folder_name(document_id: str) -> str:
    """Return a stable Windows-safe folder name without changing document identity."""
    value = str(document_id).strip()
    if not value:
        raise ValueError("Document ID must be non-empty.")
    if value.startswith("sha256:"):
        value = "sha256_" + value[len("sha256:"):]
    return "".join(
        "_" if char in '<>:"/\\|?*' or ord(char) < 32 else char
        for char in value
    ).rstrip(" .")

def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(path.name + ".tmp")
    try:
        with temp_path.open("wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        temp_path.replace(path)
    finally:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)


def atomic_write_json(path: Path, data: Any) -> None:
    payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    atomic_write_bytes(path, payload)


def load_pymupdf():
    try:
        import pymupdf
        return pymupdf
    except ImportError:
        try:
            import fitz
            return fitz
        except ImportError as exc:
            raise RuntimeError(
                "PyMuPDF is required. Install it in the HindiTeacherAI_RAG environment."
            ) from exc


def load_registered_documents(document_ids: list[str]) -> dict[str, dict[str, Any]]:
    from postgres_registry import load_registered_documents as _load
    return _load(document_ids)


def relative_to_project(path: Path) -> str:
    try:
        return path.resolve().relative_to(PROJECT_ROOT.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def image_output_is_reusable(
    image_path: Path,
    metadata_path: Path,
    source_sha256: str,
    dpi: int,
) -> bool:
    if not image_path.is_file() or not metadata_path.is_file():
        return False
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        return (
            metadata.get("schema_version") == SCHEMA_VERSION
            and metadata.get("source_pdf_sha256") == source_sha256
            and metadata.get("render", {}).get("dpi") == dpi
            and metadata.get("render", {}).get("image_sha256") == sha256_file(image_path)
            and metadata.get("render", {}).get("image_width_px", 0) > 0
            and metadata.get("render", {}).get("image_height_px", 0) > 0
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return False
