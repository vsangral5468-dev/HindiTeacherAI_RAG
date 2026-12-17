from __future__ import annotations
import argparse
from collections import Counter
from pathlib import Path
from typing import Any

from . import config
from .common import detect_language, load_json, sha256_text, stable_id, write_json, write_jsonl


def make_fragments(page: dict[str, Any], max_chars: int) -> list[dict[str, Any]]:
    content = page.get("content") or {}
    blocks = content.get("blocks") or []
    fragments: list[dict[str, Any]] = []

    for block in blocks:
        text = (block.get("text") or "").strip()
        if not text:
            continue
        from .common import split_long_text
        for part_no, part in enumerate(split_long_text(text, max_chars), 1):
            fragments.append({
                "text": part,
                "block_id": block.get("block_id"),
                "block_order": block.get("order"),
                "semantic_type": block.get("semantic_type"),
                "source_label": block.get("source_label"),
                "confidence": block.get("confidence"),
                "bbox": block.get("bbox"),
                "coordinate_system": block.get("coordinate_system"),
                "part_index": part_no,
            })

    # Fallback only when there are no usable block texts. Avoid duplicating block text.
    if not fragments:
        fallback = (content.get("text") or "").strip()
        if fallback:
            from .common import split_long_text
            for part_no, part in enumerate(split_long_text(fallback, max_chars), 1):
                fragments.append({
                    "text": part, "block_id": None, "block_order": None,
                    "semantic_type": "page_text_fallback", "source_label": None,
                    "confidence": None, "bbox": None,
                    "coordinate_system": (page.get("page") or {}).get("coordinate_system"),
                    "part_index": part_no,
                })
    return fragments


def group_fragments(fragments: list[dict[str, Any]], max_chars: int) -> list[dict[str, Any]]:
    groups: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    current_len = 0
    for fragment in fragments:
        add_len = len(fragment["text"]) + (1 if current else 0)
        if current and current_len + add_len > max_chars:
            groups.append(_make_group(current))
            current, current_len = [], 0
        current.append(fragment)
        current_len += len(fragment["text"]) + (1 if len(current) > 1 else 0)
    if current:
        groups.append(_make_group(current))
    return groups


def _make_group(parts: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "text": "\n".join(p["text"] for p in parts).strip(),
        "fragments": parts,
        "block_ids": list(dict.fromkeys(p["block_id"] for p in parts if p.get("block_id"))),
        "block_orders": list(dict.fromkeys(p["block_order"] for p in parts if p.get("block_order") is not None)),
        "bboxes": [p["bbox"] for p in parts if p.get("bbox") is not None],
        "confidence_values": [float(p["confidence"]) for p in parts if isinstance(p.get("confidence"), (int, float))],
    }


def build() -> dict[str, Any]:
    config.ensure_dirs()
    # Stable SHA-256 document IDs use sanitized folder names, not DOC_* aliases.
    paths = sorted(config.CANONICAL_DIR.glob("*/page_*.json"))
    if not paths:
        raise FileNotFoundError(f"No canonical page JSON files found in {config.CANONICAL_DIR}")

    chunks: list[dict[str, Any]] = []
    page_count = 0
    skipped_pages = []
    extraction_counts: Counter[str] = Counter()
    document_counts: Counter[str] = Counter()

    for path in paths:
        page = load_json(path)
        doc = page.get("document") or {}
        source = page.get("source") or {}
        extraction = page.get("extraction") or {}
        document_id = doc.get("document_id") or path.parent.name
        pdf_page = int(source.get("pdf_page_number") or int(path.stem.split("_")[-1]))
        fragments = make_fragments(page, config.MAX_CHUNK_CHARS)
        if not fragments:
            skipped_pages.append({"document_id": document_id, "pdf_page_number": pdf_page, "reason": "no_text"})
            continue

        groups = group_fragments(fragments, config.MAX_CHUNK_CHARS)
        page_text = (page.get("content") or {}).get("text") or "\n".join(f["text"] for f in fragments)
        language = detect_language(document_id, page_text)
        method = extraction.get("method") or "unknown"
        evidence_type = "ocr_text" if "ocr" in method.lower() or "bodhan" in method.lower() else "native_text"
        source_sha = doc.get("sha256")
        for chunk_index, group in enumerate(groups, 1):
            text = group["text"]
            if not text:
                continue
            chunk_id = stable_id("text", document_id, pdf_page, chunk_index, sha256_text(text))
            confs = group["confidence_values"]
            chunks.append({
                "record_id": chunk_id,
                "evidence_type": evidence_type,
                "content": text,
                "embedding_text": text,
                "metadata": {
                    "document_id": document_id,
                    "knowledge_base_id": doc.get("knowledge_base_id"),
                    "document_filename": doc.get("filename"),
                    "source_pdf_sha256": source_sha,
                    "pdf_page_number": pdf_page,
                    "printed_page_label": source.get("printed_page_label"),
                    "language": language,
                    "extraction_method": method,
                    "extraction_status": extraction.get("status"),
                    "source_extraction_file": source.get("source_extraction_file"),
                    "source_pdf_path": source.get("source_pdf_path"),
                    "chunk_index": chunk_index,
                    "block_ids": group["block_ids"],
                    "block_orders": group["block_orders"],
                    "bboxes": group["bboxes"],
                    "coordinate_system": (page.get("page") or {}).get("coordinate_system"),
                    "mean_ocr_confidence": round(sum(confs) / len(confs), 4) if confs else None,
                    "chunking_method": "canonical_ordered_blocks_v1",
                    "source_page_json": str(path.relative_to(config.PROJECT_ROOT)).replace("\\", "/"),
                    "content_sha256": sha256_text(text),
                },
            })
        page_count += 1
        extraction_counts[evidence_type] += 1
        document_counts[document_id] += len(groups)

    if not chunks:
        raise RuntimeError("Canonical pages were found, but no text chunks could be built.")

    count = write_jsonl(config.TEXT_CHUNKS, chunks)
    report = {
        "schema_version": "rag-text-corpus-v1.0",
        "source_directory": str(config.CANONICAL_DIR),
        "pages_with_text": page_count,
        "chunks_written": count,
        "chunks_by_evidence_type": dict(Counter(c["evidence_type"] for c in chunks)),
        "chunks_by_document": dict(document_counts),
        "skipped_pages": skipped_pages,
        "max_chunk_chars": config.MAX_CHUNK_CHARS,
        "output": str(config.TEXT_CHUNKS),
        "source_policy": "Canonical blocks are primary; page text is fallback only when no blocks contain text.",
    }
    write_json(config.REPORT_DIR / "text_corpus_report.json", report)
    print("========== RAG V2 TEXT CORPUS ==========")
    print("Canonical page files found:", len(paths))
    print("Pages with text:", page_count)
    print("Text chunks:", count)
    print("Evidence types:", report["chunks_by_evidence_type"])
    print("By document:", dict(document_counts))
    print("Skipped pages:", len(skipped_pages))
    print("Output:", config.TEXT_CHUNKS)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build text chunks from canonical pages.")
    parser.add_argument("--max-chars", type=int, default=None)
    args = parser.parse_args()
    if args.max_chars:
        config.MAX_CHUNK_CHARS = args.max_chars
    build()
