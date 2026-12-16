"""Non-destructive Phase 1.1 ingestion safeguards.

This module wraps the Phase 1 adapters. It does not connect to databases,
vector stores, OCR engines, or LLM services.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Any

from .contracts import ParsedDocument, ParseError
from .identity import sha256_file, stable_key


@dataclass(frozen=True)
class ParseLimits:
    """Explicit admission limits; tune only after measuring the target corpus."""
    max_source_bytes: int = 512 * 1024 * 1024
    max_evidence_units: int = 250_000
    max_total_text_chars: int = 100_000_000

    def __post_init__(self) -> None:
        if self.max_source_bytes < 1 or self.max_evidence_units < 1 or self.max_total_text_chars < 1:
            raise ValueError("All parse limits must be positive integers")


def parse_verified(path: str | Path, parser: Callable[..., ParsedDocument], *,
                   limits: ParseLimits | None = None, **parser_kwargs: Any) -> ParsedDocument:
    """Parse only if the source remains byte-identical throughout the operation.

    The before/after hash check detects ordinary concurrent edits/replacements.
    It is not a filesystem lock; callers should still ingest from an immutable
    staging copy for high-assurance production workflows.
    """
    source = Path(path).expanduser().resolve(strict=True)
    if not source.is_file():
        raise ParseError(f"Source is not a regular file: {source}")
    policy = limits or ParseLimits()
    size_before = source.stat().st_size
    if size_before > policy.max_source_bytes:
        raise ParseError(f"Source exceeds max_source_bytes ({size_before} > {policy.max_source_bytes})")

    digest_before = sha256_file(source)
    result = parser(source, **parser_kwargs)
    digest_after = sha256_file(source)
    size_after = source.stat().st_size

    if digest_before != digest_after or size_before != size_after:
        raise ParseError("Source changed during parsing; result rejected. Retry from an immutable source copy.")
    if result.source_sha256 != digest_before:
        raise ParseError("Adapter source hash does not match verified pre/post parse hash; result rejected.")
    if len(result.units) > policy.max_evidence_units:
        raise ParseError(f"Evidence unit count exceeds max_evidence_units ({len(result.units)} > {policy.max_evidence_units})")
    total_chars = sum(len(unit.text) for unit in result.units)
    if total_chars > policy.max_total_text_chars:
        raise ParseError(f"Extracted text exceeds max_total_text_chars ({total_chars} > {policy.max_total_text_chars})")
    return result


def document_identity(parsed: ParsedDocument) -> str:
    """Content-addressed document identity; same bytes yield same key."""
    return stable_key(parsed.source_sha256)


def verify_evidence_identity(parsed: ParsedDocument) -> dict[str, int]:
    """Check evidence IDs are unique and non-empty without altering the result."""
    ids = [unit.unit_id for unit in parsed.units]
    duplicates = len(ids) - len(set(ids))
    empty = sum(not value for value in ids)
    return {"evidence_units": len(ids), "unique_ids": len(set(ids)),
            "duplicate_ids": duplicates, "empty_ids": empty}


def unicode_audit(parsed: ParsedDocument) -> dict[str, Any]:
    """Report Unicode preservation signals; deliberately performs no normalization."""
    text = "\n".join(unit.text for unit in parsed.units)
    return {
        "characters": len(text),
        "non_ascii_characters": sum(ord(ch) > 127 for ch in text),
        "replacement_characters": text.count("\ufffd"),
        "contains_devanagari": any("\u0900" <= ch <= "\u097f" for ch in text),
        "contains_arabic_script": any("\u0600" <= ch <= "\u06ff" for ch in text),
        "normalization_applied": False,
    }


def validate_chunk_coverage(text: str, chunks: list[Any]) -> dict[str, Any]:
    """Validate exact original offsets and reconstruction, including empty input."""
    from .chunking import reconstruct_without_overlap
    rebuilt = reconstruct_without_overlap(chunks)
    if rebuilt != text:
        raise ParseError("Chunk reconstruction differs from original extracted text")
    if text and (not chunks or chunks[0].start != 0 or chunks[-1].end != len(text)):
        raise ParseError("Chunk offsets do not cover the complete source text")
    return {"source_chars": len(text), "chunk_count": len(chunks), "reconstruction_exact": True}
