from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CANONICAL_DIR = PROJECT_ROOT / "data" / "processed_documents" / "canonical_pages"
RAG_V2_DIR = PROJECT_ROOT / "data" / "processed" / "rag_v2"
TEXT_CHUNKS = RAG_V2_DIR / "text_chunks.jsonl"
INDEX_CORPUS = RAG_V2_DIR / "index_corpus.jsonl"
REPORT_DIR = RAG_V2_DIR / "reports"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    if not path.is_file():
        return rows
    with path.open("r", encoding="utf-8-sig") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSONL at {path}:{line_no}: {exc}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"Expected JSON object at {path}:{line_no}")
            rows.append(row)
    return rows


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(PROJECT_ROOT.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Read-only preflight for Phase 2D PostgreSQL ingestion."
    )
    parser.add_argument("--output", default=None, help="Optional report JSON path.")
    args = parser.parse_args()

    print("=" * 76)
    print("PHASE 2D — INGESTION PREFLIGHT (READ ONLY)")
    print("Project:", PROJECT_ROOT)
    print("PostgreSQL: NOT CONNECTED")
    print("Qdrant: NOT ACCESSED")
    print("Source files: READ ONLY")
    print("=" * 76)

    if not CANONICAL_DIR.is_dir():
        raise FileNotFoundError(f"Canonical page directory missing: {CANONICAL_DIR}")
    if not TEXT_CHUNKS.is_file():
        raise FileNotFoundError(f"Text chunks missing: {TEXT_CHUNKS}")
    if not INDEX_CORPUS.is_file():
        raise FileNotFoundError(f"Index corpus missing: {INDEX_CORPUS}")

    page_paths = sorted(CANONICAL_DIR.glob("DOC_*/page_*.json"))
    if not page_paths:
        raise RuntimeError(f"No canonical page JSON found under {CANONICAL_DIR}")

    pages_by_doc: dict[str, list[dict[str, Any]]] = defaultdict(list)
    page_errors = []
    for path in page_paths:
        page = read_json(path)
        doc = page.get("document") or {}
        source = page.get("source") or {}
        extraction = page.get("extraction") or {}
        document_id = str(doc.get("document_id") or path.parent.name).strip()
        page_number = source.get("pdf_page_number")
        if not document_id or not isinstance(page_number, int) or page_number < 1:
            page_errors.append({
                "file": rel(path),
                "error": "Missing document_id or valid 1-based pdf_page_number"
            })
            continue
        text = (page.get("content") or {}).get("text") or ""
        pages_by_doc[document_id].append({
            "page_number": page_number,
            "printed_page_label": source.get("printed_page_label"),
            "native_or_extracted_text_chars": len(text),
            "language": page.get("language") or page.get("language_code") or "und",
            "extraction_method": extraction.get("method") or "unknown",
            "extraction_status": extraction.get("status") or "unknown",
            "source_page_json": rel(path),
            "source_sha256": doc.get("sha256"),
        })

    text_rows = read_jsonl(TEXT_CHUNKS)
    index_rows = read_jsonl(INDEX_CORPUS)
    if not text_rows:
        raise RuntimeError("text_chunks.jsonl is empty.")
    if not index_rows:
        raise RuntimeError("index_corpus.jsonl is empty.")

    duplicate_record_ids = []
    seen = set()
    bad_chunks = []
    chunks_by_doc = Counter()
    evidence_types = Counter()
    stable_keys = set()

    for i, row in enumerate(index_rows, 1):
        record_id = str(row.get("record_id") or "").strip()
        content = str(row.get("content") or "")
        embedding_text = str(row.get("embedding_text") or "")
        metadata = row.get("metadata") or {}
        doc_id = str(metadata.get("document_id") or "").strip()
        page_no = metadata.get("pdf_page_number")
        if not record_id or not content.strip() or not embedding_text.strip() or not doc_id:
            bad_chunks.append({
                "row": i,
                "record_id": record_id or None,
                "reason": "Missing record_id/content/embedding_text/metadata.document_id"
            })
            continue
        if record_id in seen:
            duplicate_record_ids.append(record_id)
        seen.add(record_id)
        stable_keys.add(record_id)
        chunks_by_doc[doc_id] += 1
        evidence_types[str(row.get("evidence_type") or "unknown")] += 1
        if page_no is not None and (not isinstance(page_no, int) or page_no < 1):
            bad_chunks.append({
                "row": i, "record_id": record_id,
                "reason": "pdf_page_number must be a positive integer"
            })

    # Check page/chunk references against canonical pages; do not rewrite any IDs.
    known_pages = {
        (doc_id, p["page_number"])
        for doc_id, rows in pages_by_doc.items()
        for p in rows
    }
    missing_page_refs = []
    for row in index_rows:
        md = row.get("metadata") or {}
        doc_id = str(md.get("document_id") or "").strip()
        page_no = md.get("pdf_page_number")
        if isinstance(page_no, int) and (doc_id, page_no) not in known_pages:
            missing_page_refs.append({
                "record_id": row.get("record_id"),
                "document_id": doc_id,
                "pdf_page_number": page_no,
            })

    docs = []
    for doc_id, pages in sorted(pages_by_doc.items()):
        page_nums = sorted(p["page_number"] for p in pages)
        docs.append({
            "stable_key": doc_id,
            "page_count_observed": len(pages),
            "first_page": page_nums[0] if page_nums else None,
            "last_page": page_nums[-1] if page_nums else None,
            "page_number_gaps": [
                n for n in range(page_nums[0], page_nums[-1] + 1)
                if n not in set(page_nums)
            ] if page_nums else [],
            "chunk_count": chunks_by_doc.get(doc_id, 0),
            "source_sha256_values": sorted({
                p["source_sha256"] for p in pages if p.get("source_sha256")
            }),
        })

    status = "PASS" if not (
        page_errors or bad_chunks or duplicate_record_ids or missing_page_refs
    ) else "REVIEW_REQUIRED"

    report = {
        "schema_version": "phase2d-ingestion-preflight-v1",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "mode": "read_only",
        "database_accessed": False,
        "qdrant_accessed": False,
        "source_files_modified": False,
        "inputs": {
            "canonical_page_directory": rel(CANONICAL_DIR),
            "canonical_page_files": len(page_paths),
            "text_chunks": rel(TEXT_CHUNKS),
            "text_chunk_rows": len(text_rows),
            "index_corpus": rel(INDEX_CORPUS),
            "index_corpus_rows": len(index_rows),
        },
        "documents": docs,
        "totals": {
            "documents": len(docs),
            "pages_valid": sum(len(v) for v in pages_by_doc.values()),
            "text_chunk_rows": len(text_rows),
            "index_records": len(index_rows),
            "index_records_by_evidence_type": dict(evidence_types),
        },
        "checks": {
            "page_identity_errors": page_errors,
            "invalid_chunk_rows": bad_chunks,
            "duplicate_record_ids": sorted(set(duplicate_record_ids)),
            "chunks_referencing_missing_canonical_pages": missing_page_refs,
        },
        "mapping_policy": {
            "legacy_document_id": "htdoc.documents.stable_key",
            "document_filename": "htdoc.documents.source_filename",
            "source_pdf_path": "htdoc.documents.source_uri",
            "source_pdf_sha256": "htdoc.documents.source_sha256",
            "page_number": "htdoc.document_pages.page_number",
            "page_content": "htdoc.document_pages.native_text or extracted_text, preserving extraction method",
            "record_id": "htrag.rag_chunks.stable_chunk_key",
            "chunk_text": "htrag.rag_chunks.chunk_text",
            "qdrant_point_id": "deterministic UUIDv5 from the existing record_id; do not change existing Qdrant point IDs",
            "provenance": "page/block/bbox/OCR/visual details retained in evidence/page metadata; never invent missing values",
        },
        "warnings": [
            "This preflight does not write PostgreSQL rows or enqueue outbox events.",
            "This preflight does not embed text or access Qdrant.",
            "No document is automatically registered from a filename alone; source PDF identity and SHA-256 must be verified before write mode.",
        ],
    }

    output = Path(args.output).expanduser().resolve() if args.output else (
        REPORT_DIR / "phase2d_ingestion_preflight.json"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("Status:", status)
    print("Documents:", report["totals"]["documents"])
    print("Canonical pages:", report["totals"]["pages_valid"])
    print("Text chunks:", report["totals"]["text_chunk_rows"])
    print("Index records:", report["totals"]["index_records"])
    print("Evidence types:", dict(evidence_types))
    print("Page identity errors:", len(page_errors))
    print("Invalid chunk rows:", len(bad_chunks))
    print("Duplicate record IDs:", len(set(duplicate_record_ids)))
    print("Missing canonical page references:", len(missing_page_refs))
    print("Report:", output)
    print("PostgreSQL: NOT CONNECTED | Qdrant: NOT ACCESSED | Source files: UNCHANGED")
    print("=" * 76)
    return 0 if status == "PASS" else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"PHASE 2D PREFLIGHT FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
