from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DOCUMENT_ID = "0ebd1382-6733-4929-9ab4-7534a9ee0c90"
EXPECTED_SOURCE_SHA256 = (
    "c56e99305305f394954b758ea30c21631fcf68eb5a8c63439f1c9b4c5fa00a2c"
)
CORPUS_VERSION = "rag-v2.0-pg-pilot-1"
DEFAULT_MAX_CHARS = 1400
OUTPUT_DIR = ROOT / "data" / "processed" / "rag_v2" / "pg_bridge_dry_run"


def json_default(value: Any):
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if hasattr(value, "__float__"):
        return float(value)
    raise TypeError(f"Cannot JSON serialize {type(value).__name__}")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, default=json_default),
        encoding="utf-8",
    )
    temp.replace(path)


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(
                json.dumps(row, ensure_ascii=False, default=json_default) + "\n"
            )
    temp.replace(path)


def split_text(text: str, limit: int) -> list[str]:
    """Split text deterministically, preferring sentence and whitespace boundaries."""
    text = text.strip()
    if not text:
        return []
    if limit < 1:
        raise ValueError("Chunk limit must be positive.")
    if len(text) <= limit:
        return [text]

    atoms = [
        item.strip()
        for item in re.split(r"(?<=[.!?।॥])\s+|\n+", text)
        if item.strip()
    ]

    if len(atoms) <= 1:
        result: list[str] = []
        remaining = text
        while len(remaining) > limit:
            cut = remaining.rfind(" ", 0, limit + 1)
            if cut < int(limit * 0.55):
                cut = limit
            piece = remaining[:cut].strip()
            if piece:
                result.append(piece)
            remaining = remaining[cut:].strip()
        if remaining:
            result.append(remaining)
        return result

    result = []
    buffer = ""
    for atom in atoms:
        if len(atom) > limit:
            if buffer:
                result.append(buffer)
                buffer = ""
            result.extend(split_text(atom, limit))
        elif not buffer:
            buffer = atom
        elif len(buffer) + 1 + len(atom) <= limit:
            buffer += " " + atom
        else:
            result.append(buffer)
            buffer = atom

    if buffer:
        result.append(buffer)
    return result


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def stable_uuid(value: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, value))


def connect_read_only():
    dsn = os.environ.get("HINDI_RAG_PG_DSN")
    if not dsn:
        raise RuntimeError(
            "HINDI_RAG_PG_DSN is missing in this PowerShell session."
        )

    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:
        raise RuntimeError(
            "psycopg is not installed in the RAG Python environment."
        ) from exc

    conn = psycopg.connect(dsn, row_factory=dict_row)
    try:
        conn.execute("SET TRANSACTION READ ONLY")
    except Exception:
        conn.close()
        raise
    return conn


def fetch_pilot_records(document_id: str) -> tuple[dict, list[dict]]:
    conn = connect_read_only()
    try:
        document_rows = conn.execute(
            """
            SELECT
                document_id,
                stable_key,
                title,
                source_filename,
                source_sha256,
                page_count,
                metadata
            FROM htdoc.documents
            WHERE document_id = %s
            """,
            (document_id,),
        ).fetchall()

        if len(document_rows) != 1:
            raise RuntimeError(
                f"Expected exactly one pilot document; found {len(document_rows)}."
            )

        evidence_rows = conn.execute(
            """
            SELECT
                e.evidence_id,
                e.document_id,
                e.page_id,
                e.evidence_type,
                e.field_path,
                e.evidence_text,
                e.page_number,
                e.bbox,
                e.source_model,
                e.confidence,
                e.verification_status,
                e.provenance,
                p.page_number AS linked_page_number
            FROM htdoc.evidence_records AS e
            LEFT JOIN htdoc.document_pages AS p
                ON p.page_id = e.page_id
            WHERE e.document_id = %s
            ORDER BY
                COALESCE(p.page_number, e.page_number, 999999),
                e.evidence_id
            """,
            (document_id,),
        ).fetchall()

        # End the read-only transaction without committing anything.
        conn.rollback()
        return document_rows[0], evidence_rows
    finally:
        conn.close()


def resolve_page_number(evidence: dict) -> int:
    """Prefer the joined page row; fall back to the evidence page_number."""
    linked_page_number = evidence.get("linked_page_number")
    evidence_page_number = evidence.get("page_number")

    if (
        linked_page_number is not None
        and evidence_page_number is not None
        and int(linked_page_number) != int(evidence_page_number)
    ):
        raise RuntimeError(
            "Page-number mismatch for evidence "
            f"{evidence['evidence_id']}: joined page={linked_page_number}, "
            f"evidence row={evidence_page_number}."
        )

    page_number = (
        linked_page_number
        if linked_page_number is not None
        else evidence_page_number
    )
    if page_number is None:
        raise RuntimeError(
            f"Missing page number for evidence {evidence['evidence_id']}"
        )

    page_number = int(page_number)
    if page_number < 1:
        raise RuntimeError(
            f"Invalid page number for evidence {evidence['evidence_id']}: {page_number}"
        )
    return page_number


def build_records(
    document: dict,
    evidence_rows: list[dict],
    max_chars: int,
) -> tuple[list[dict], list[dict], list[dict]]:
    text_chunks: list[dict] = []
    index_corpus: list[dict] = []
    chunk_manifest: list[dict] = []

    document_id = str(document["document_id"])
    source_sha = (document.get("source_sha256") or "").strip().lower()

    if not source_sha:
        raise RuntimeError("Pilot document has no source SHA256.")
    if source_sha != EXPECTED_SOURCE_SHA256:
        raise RuntimeError(
            "Source SHA256 does not match the approved pilot PDF. "
            f"Expected {EXPECTED_SOURCE_SHA256}; found {source_sha}."
        )
    if len(evidence_rows) != 19:
        raise RuntimeError(
            f"Expected 19 pilot evidence records; found {len(evidence_rows)}."
        )

    global_chunk_index = 0
    seen_evidence_ids: set[str] = set()

    for evidence in evidence_rows:
        evidence_id = str(evidence["evidence_id"])
        if evidence_id in seen_evidence_ids:
            raise RuntimeError(f"Duplicate evidence ID: {evidence_id}")
        seen_evidence_ids.add(evidence_id)

        if str(evidence["document_id"]) != document_id:
            raise RuntimeError(
                f"Evidence document_id does not match pilot: {evidence_id}"
            )
        if not evidence.get("page_id"):
            raise RuntimeError(f"Missing page_id for evidence {evidence_id}")

        page_number = resolve_page_number(evidence)
        original_text = (evidence.get("evidence_text") or "").strip()
        if not original_text:
            raise RuntimeError(f"Empty evidence text: {evidence_id}")

        verification = evidence.get("verification_status")
        if verification != "unverified":
            raise RuntimeError(
                f"Unexpected verification status for {evidence_id}: {verification}"
            )

        parts = split_text(original_text, max_chars)
        if not parts:
            raise RuntimeError(f"No chunks generated for {evidence_id}")

        for part_index, part in enumerate(parts, start=1):
            global_chunk_index += 1
            chunk_hash = sha256_text(part)
            stable_material = (
                f"{document_id}|{evidence_id}|{part_index}|"
                f"{CORPUS_VERSION}|{chunk_hash}"
            )
            stable_key = "sha256:" + sha256_text(stable_material)
            record_id = stable_uuid(
                f"hindi-teacher-rag-pg-bridge:{stable_key}"
            )

            bbox = evidence.get("bbox")
            provenance = evidence.get("provenance") or {}
            confidence = (
                float(evidence["confidence"])
                if evidence.get("confidence") is not None
                else None
            )
            page_id = str(evidence["page_id"])

            metadata = {
                "document_id": document_id,
                "document_stable_key": document["stable_key"],
                "source_sha256": source_sha,
                "evidence_id": evidence_id,
                "page_id": page_id,
                "page_number": page_number,
                "chunk_index": global_chunk_index,
                "part_index": part_index,
                "parts_from_evidence": len(parts),
                "stable_chunk_key": stable_key,
                "evidence_type": evidence["evidence_type"],
                "field_path": evidence.get("field_path"),
                "language_code": "und",
                "source_model": evidence.get("source_model"),
                "confidence": confidence,
                "verification_status": verification,
                "bbox": bbox,
                "provenance": provenance,
                "corpus_version": CORPUS_VERSION,
                "source_method": "postgresql_persisted_evidence",
            }

            text_record = {
                "record_id": record_id,
                "stable_chunk_key": stable_key,
                "document_id": document_id,
                "page_id": page_id,
                "page_number": page_number,
                "evidence_id": evidence_id,
                "chunk_index": global_chunk_index,
                "part_index": part_index,
                "evidence_type": evidence["evidence_type"],
                "language_code": "und",
                "text": part,
                "chunk_text": part,
                "chunk_sha256": chunk_hash,
                "source_text_sha256": sha256_text(original_text),
                "confidence": confidence,
                "verification_status": verification,
                "bbox": bbox,
                "provenance": provenance,
                "corpus_version": CORPUS_VERSION,
            }

            index_record = {
                "record_id": record_id,
                "embedding_text": part,
                "evidence_type": evidence["evidence_type"],
                "content": part,
                "metadata": metadata,
            }

            text_chunks.append(text_record)
            index_corpus.append(index_record)
            chunk_manifest.append({
                "record_id": record_id,
                "stable_chunk_key": stable_key,
                "evidence_id": evidence_id,
                "page_id": page_id,
                "page_number": page_number,
                "chunk_index": global_chunk_index,
                "characters": len(part),
                "chunk_sha256": chunk_hash,
                "verification_status": verification,
                "confidence": confidence,
            })

    return text_chunks, index_corpus, chunk_manifest


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Read-only PostgreSQL evidence to RAG chunk dry-run."
    )
    parser.add_argument("--document-id", default=DEFAULT_DOCUMENT_ID)
    parser.add_argument(
        "--max-chars",
        type=int,
        default=DEFAULT_MAX_CHARS,
    )
    args = parser.parse_args()

    if args.max_chars < 200:
        raise ValueError("--max-chars must be at least 200.")

    print("STEP 22 — POSTGRESQL TO RAG CHUNK DRY-RUN")
    print("Database writes: DISABLED")
    print("Qdrant writes: DISABLED")
    print("Outbox changes: DISABLED")

    document, evidence_rows = fetch_pilot_records(args.document_id)
    text_chunks, index_corpus, manifest = build_records(
        document,
        evidence_rows,
        args.max_chars,
    )

    if len(text_chunks) != len(index_corpus):
        raise RuntimeError("Text/index corpus count mismatch.")
    if not text_chunks:
        raise RuntimeError("No chunks generated.")
    if any(not row["embedding_text"].strip() for row in index_corpus):
        raise RuntimeError("Empty embedding_text detected.")
    if any(len(row["embedding_text"]) > args.max_chars for row in index_corpus):
        raise RuntimeError("Chunk exceeds configured maximum length.")
    if len({row["record_id"] for row in index_corpus}) != len(index_corpus):
        raise RuntimeError("Duplicate record_id generated.")
    if len({row["stable_chunk_key"] for row in text_chunks}) != len(text_chunks):
        raise RuntimeError("Duplicate stable_chunk_key generated.")
    if len({row["evidence_id"] for row in text_chunks}) != len(evidence_rows):
        raise RuntimeError("Not every source evidence record produced a chunk.")
    if any(row["page_number"] not in (1, 2, 3) for row in text_chunks):
        raise RuntimeError("Pilot contains an unexpected page number.")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    text_path = OUTPUT_DIR / "step22_pg_text_chunks.jsonl"
    index_path = OUTPUT_DIR / "step22_pg_index_corpus.jsonl"
    manifest_path = OUTPUT_DIR / "step22_pg_chunk_manifest.json"
    report_path = OUTPUT_DIR / "step22_pg_chunk_report.json"

    write_jsonl(text_path, text_chunks)
    write_jsonl(index_path, index_corpus)
    write_json(manifest_path, {
        "schema_version": "step22-pg-chunk-manifest-v1",
        "document_id": str(document["document_id"]),
        "source_sha256": document["source_sha256"],
        "corpus_version": CORPUS_VERSION,
        "chunks": manifest,
    })

    low_confidence = sum(
        1
        for row in manifest
        if row["confidence"] is not None and row["confidence"] < 0.70
    )
    distinct_evidence_count = len({row["evidence_id"] for row in text_chunks})
    report = {
        "schema_version": "step22-pg-chunk-dry-run-v1",
        "status": "DRY_RUN_SUCCESS",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "document": {
            "document_id": str(document["document_id"]),
            "stable_key": document["stable_key"],
            "title": document["title"],
            "source_sha256": document["source_sha256"],
            "page_count": document["page_count"],
        },
        "source_evidence_count": len(evidence_rows),
        "generated_chunk_count": len(text_chunks),
        "distinct_evidence_count": distinct_evidence_count,
        "low_confidence_chunk_count": low_confidence,
        "unverified_chunk_count": sum(
            1 for row in manifest
            if row["verification_status"] == "unverified"
        ),
        "max_chunk_characters": args.max_chars,
        "actual_max_chunk_characters": max(
            len(row["embedding_text"]) for row in index_corpus
        ),
        "page_number_counts": {
            str(page): sum(1 for row in text_chunks if row["page_number"] == page)
            for page in sorted({row["page_number"] for row in text_chunks})
        },
        "corpus_version": CORPUS_VERSION,
        "outputs": {
            "text_chunks": str(text_path),
            "index_corpus": str(index_path),
            "manifest": str(manifest_path),
            "report": str(report_path),
        },
        "safety": {
            "postgresql_read_only": True,
            "postgresql_writes": False,
            "qdrant_connected": False,
            "qdrant_writes": False,
            "outbox_modified": False,
            "source_document_modified": False,
            "ocr_invoked": False,
        },
    }
    write_json(report_path, report)

    print("\n========== DRY-RUN COMPLETE ==========")
    print(json.dumps({
        "status": report["status"],
        "source_evidence": report["source_evidence_count"],
        "generated_chunks": report["generated_chunk_count"],
        "distinct_evidence": report["distinct_evidence_count"],
        "low_confidence_chunks": report["low_confidence_chunk_count"],
        "unverified_chunks": report["unverified_chunk_count"],
        "page_number_counts": report["page_number_counts"],
        "max_chunk_chars": report["actual_max_chunk_characters"],
        "report": str(report_path),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
