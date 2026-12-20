from __future__ import annotations

import argparse
from collections import Counter
from typing import Any

from . import config
from .common import (
    detect_language,
    load_json,
    sha256_text,
    split_long_text,
    stable_id,
    write_json,
    write_jsonl,
)


def _validate_max_chars(max_chars: int) -> None:
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 1:
        raise ValueError("max_chars must be a positive integer.")


def make_fragments(page: dict[str, Any], max_chars: int) -> list[dict[str, Any]]:
    """Split canonical page blocks while retaining each block's provenance."""
    _validate_max_chars(max_chars)
    if not isinstance(page, dict):
        raise TypeError("page must be a dictionary.")

    content = page.get("content") or {}
    if not isinstance(content, dict):
        raise ValueError("Canonical page content must be an object.")

    blocks = content.get("blocks") or []
    if not isinstance(blocks, list):
        raise ValueError("Canonical page content.blocks must be a list.")

    fragments: list[dict[str, Any]] = []

    for block in blocks:
        if not isinstance(block, dict):
            continue
        text = block.get("text")
        if not isinstance(text, str) or not text.strip():
            continue

        for part_no, part in enumerate(split_long_text(text.strip(), max_chars), 1):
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

    # Use page-level text only when no usable block text exists.
    if not fragments:
        fallback = content.get("text")
        if isinstance(fallback, str) and fallback.strip():
            page_meta = page.get("page") or {}
            coordinate_system = (
                page_meta.get("coordinate_system")
                if isinstance(page_meta, dict)
                else None
            )
            for part_no, part in enumerate(split_long_text(fallback.strip(), max_chars), 1):
                fragments.append({
                    "text": part,
                    "block_id": None,
                    "block_order": None,
                    "semantic_type": "page_text_fallback",
                    "source_label": None,
                    "confidence": None,
                    "bbox": None,
                    "coordinate_system": coordinate_system,
                    "part_index": part_no,
                })

    return fragments


def _make_group(parts: list[dict[str, Any]]) -> dict[str, Any]:
    confidences = [
        float(part["confidence"])
        for part in parts
        if isinstance(part.get("confidence"), (int, float))
        and not isinstance(part.get("confidence"), bool)
    ]
    return {
        "text": "\n".join(part["text"] for part in parts).strip(),
        "fragments": parts,
        "block_ids": list(dict.fromkeys(
            part["block_id"] for part in parts if part.get("block_id")
        )),
        "block_orders": list(dict.fromkeys(
            part["block_order"]
            for part in parts
            if part.get("block_order") is not None
        )),
        "bboxes": [
            part["bbox"] for part in parts if part.get("bbox") is not None
        ],
        "confidence_values": confidences,
    }


def group_fragments(
    fragments: list[dict[str, Any]],
    max_chars: int,
) -> list[dict[str, Any]]:
    """Group ordered fragments without exceeding the configured text limit."""
    _validate_max_chars(max_chars)

    groups: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    current_len = 0

    for fragment in fragments:
        text = fragment.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        text = text.strip()

        if len(text) > max_chars:
            raise ValueError(
                "A fragment exceeds max_chars; call make_fragments first."
            )

        add_len = len(text) + (1 if current else 0)
        if current and current_len + add_len > max_chars:
            groups.append(_make_group(current))
            current = []
            current_len = 0

        normalized = dict(fragment)
        normalized["text"] = text
        current.append(normalized)
        current_len += len(text) + (1 if len(current) > 1 else 0)

    if current:
        groups.append(_make_group(current))

    return groups


def build() -> dict[str, Any]:
    _validate_max_chars(config.MAX_CHUNK_CHARS)
    config.ensure_dirs()

    # Canonical pages may live under sanitized stable-ID directories or
    # legacy DOC_* directories. Do not assume one document-folder prefix.
    paths = sorted(config.CANONICAL_DIR.glob("*/page_*.json"))
    if not paths:
        raise FileNotFoundError(
            f"No canonical page JSON files found in {config.CANONICAL_DIR}"
        )

    chunks: list[dict[str, Any]] = []
    pages_with_text = 0
    skipped_pages: list[dict[str, Any]] = []
    document_counts: Counter[str] = Counter()

    for path in paths:
        page = load_json(path)
        if not isinstance(page, dict):
            raise ValueError(f"Canonical page must contain a JSON object: {path}")

        doc = page.get("document") or {}
        source = page.get("source") or {}
        extraction = page.get("extraction") or {}
        if not all(isinstance(value, dict) for value in (doc, source, extraction)):
            raise ValueError(f"Invalid document/source/extraction metadata: {path}")

        document_id = doc.get("document_id") or path.parent.name
        try:
            pdf_page = int(
                source.get("pdf_page_number") or path.stem.rsplit("_", 1)[-1]
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid PDF page number in {path}") from exc
        if pdf_page < 1:
            raise ValueError(f"PDF page number must be >= 1 in {path}")

        fragments = make_fragments(page, config.MAX_CHUNK_CHARS)
        if not fragments:
            skipped_pages.append({
                "document_id": document_id,
                "pdf_page_number": pdf_page,
                "reason": "no_text",
            })
            continue

        groups = group_fragments(fragments, config.MAX_CHUNK_CHARS)
        page_text = (page.get("content") or {}).get("text")
        if not isinstance(page_text, str) or not page_text.strip():
            page_text = "\n".join(fragment["text"] for fragment in fragments)

        language = detect_language(document_id, page_text)
        method = str(extraction.get("method") or "unknown")
        method_lower = method.lower()
        evidence_type = (
            "ocr_text"
            if "ocr" in method_lower or "bodhan" in method_lower
            else "native_text"
        )
        source_sha = doc.get("sha256")

        for chunk_index, group in enumerate(groups, start=1):
            text = group["text"]
            if not text:
                continue

            content_hash = sha256_text(text)
            chunk_id = stable_id(
                "text", document_id, pdf_page, chunk_index, content_hash
            )
            confidences = group["confidence_values"]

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
                    "coordinate_system": (
                        (page.get("page") or {}).get("coordinate_system")
                        if isinstance(page.get("page") or {}, dict)
                        else None
                    ),
                    "mean_ocr_confidence": (
                        round(sum(confidences) / len(confidences), 4)
                        if confidences else None
                    ),
                    "chunking_method": "canonical_ordered_blocks_v1",
                    "source_page_json": str(
                        path.relative_to(config.PROJECT_ROOT)
                    ).replace("\\", "/"),
                    "content_sha256": content_hash,
                },
            })

        pages_with_text += 1
        document_counts[document_id] += sum(
            1 for group in groups if group["text"]
        )

    if not chunks:
        raise RuntimeError(
            "Canonical pages were found, but no text chunks could be built."
        )

    count = write_jsonl(config.TEXT_CHUNKS, chunks)
    chunks_by_type = dict(Counter(
        chunk["evidence_type"] for chunk in chunks
    ))
    report = {
        "schema_version": "rag-text-corpus-v1.1",
        "source_directory": str(config.CANONICAL_DIR),
        "canonical_page_files_found": len(paths),
        "pages_with_text": pages_with_text,
        "chunks_written": count,
        "chunks_by_evidence_type": chunks_by_type,
        "chunks_by_document": dict(document_counts),
        "skipped_pages": skipped_pages,
        "max_chunk_chars": config.MAX_CHUNK_CHARS,
        "output": str(config.TEXT_CHUNKS),
        "source_policy": (
            "Canonical ordered blocks are primary; page text is used only "
            "when no usable block text exists. Every chunk retains page and "
            "source provenance."
        ),
    }
    write_json(config.REPORT_DIR / "text_corpus_report.json", report)

    print("========== RAG V2 TEXT CORPUS ==========")
    print("Canonical page files found:", len(paths))
    print("Pages with text:", pages_with_text)
    print("Text chunks:", count)
    print("Evidence types:", chunks_by_type)
    print("By document:", dict(document_counts))
    print("Skipped pages:", len(skipped_pages))
    print("Output:", config.TEXT_CHUNKS)

    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build text chunks from canonical pages."
    )
    parser.add_argument("--max-chars", type=int, default=None)
    args = parser.parse_args()

    if args.max_chars is not None:
        _validate_max_chars(args.max_chars)
        config.MAX_CHUNK_CHARS = args.max_chars

    build()


if __name__ == "__main__":
    main()
