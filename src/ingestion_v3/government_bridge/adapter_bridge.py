"""Safe, non-persistent adapter-to-government-manifest bridge.

This module connects the existing Ingestion V3 dispatch/adapters to the
Phase 2E government-document manifest. It does not write files, databases,
vector stores, or modify source documents.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Callable, Mapping

from .. import contracts
from ..adapters import dispatch
from .contract import BridgeValidationError, build_document_manifest, validate_document_manifest


class AdapterBridgeError(RuntimeError):
    """Raised when adapter output cannot safely be bridged to a manifest."""


def _sha256_file(path: Path, block_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(block_size), b""):
            digest.update(block)
    return digest.hexdigest()


def _merge_metadata(parsed_metadata: Any, supplied: Mapping[str, Any] | None) -> dict[str, Any]:
    if parsed_metadata is None:
        base: dict[str, Any] = {}
    elif isinstance(parsed_metadata, Mapping):
        base = dict(parsed_metadata)
    else:
        raise AdapterBridgeError("ParsedDocument.metadata must be a mapping")
    if supplied is not None:
        if not isinstance(supplied, Mapping):
            raise AdapterBridgeError("metadata must be a mapping")
        # Explicit caller metadata takes precedence, while preserving adapter metadata.
        base.update(dict(supplied))
    return base


def build_manifest_from_parsed(
    parsed: Any,
    *,
    title: str | None = None,
    document_type: str = "unknown",
    language_code: str = "und",
    metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Bridge an already parsed V3 document into the Phase 2E manifest."""
    if not isinstance(parsed, contracts.ParsedDocument):
        raise AdapterBridgeError("parsed must be an Ingestion V3 ParsedDocument")
    merged = _merge_metadata(getattr(parsed, "metadata", {}), metadata)
    manifest = build_document_manifest(
        parsed,
        title=title,
        document_type=document_type,
        language_code=language_code,
        metadata=merged,
    )
    validate_document_manifest(manifest)
    return manifest


def build_manifest_from_path(
    source_path: str | Path,
    *,
    title: str | None = None,
    document_type: str = "unknown",
    language_code: str = "und",
    metadata: Mapping[str, Any] | None = None,
    csv_encoding: str = "utf-8-sig",
    csv_delimiter: str | None = None,
    xlsx_include_empty: bool = False,
    parser: Callable[[str | Path], Any] | None = None,
) -> dict[str, Any]:
    """Parse a supported source and return a validated, in-memory manifest.

    The source is SHA-256 hashed before and after parsing. If it changes during
    parsing, or the adapter reports a different hash, the bridge fails closed.
    The function is intentionally non-persistent.
    """
    try:
        source = contracts.validate_source(source_path)
    except Exception as exc:
        raise AdapterBridgeError(f"Invalid source document: {exc}") from exc

    suffix = source.suffix.lower()
    if suffix not in {".pdf", ".docx", ".xlsx", ".csv"}:
        raise AdapterBridgeError(
            f"Unsupported source format {suffix or '[no extension]'}; "
            "Phase 2E currently supports PDF, DOCX, XLSX and CSV"
        )

    before_hash = _sha256_file(source)
    try:
        if parser is not None:
            parsed = parser(source)
        elif suffix == ".csv" and (csv_encoding != "utf-8-sig" or csv_delimiter is not None):
            from ..adapters.csv import parse as parse_csv
            parsed = parse_csv(source, encoding=csv_encoding, delimiter=csv_delimiter)
        elif suffix == ".xlsx" and xlsx_include_empty:
            from ..adapters.xlsx import parse as parse_xlsx
            parsed = parse_xlsx(source, include_empty=True)
        else:
            parsed = dispatch.parse(source)
    except Exception as exc:
        raise AdapterBridgeError(f"Ingestion V3 adapter failed for {source.name}: {exc}") from exc

    after_hash = _sha256_file(source)
    if before_hash != after_hash:
        raise AdapterBridgeError("Source document changed while the adapter was processing it")

    if not isinstance(parsed, contracts.ParsedDocument):
        raise AdapterBridgeError("Adapter did not return an Ingestion V3 ParsedDocument")
    parsed_hash = str(getattr(parsed, "source_sha256", "")).lower()
    if parsed_hash != before_hash:
        raise AdapterBridgeError(
            "Adapter source_sha256 does not match the source file hash; refusing manifest"
        )
    if Path(parsed.source_path).name != source.name:
        raise AdapterBridgeError("Adapter source_path does not identify the supplied source file")
    if str(parsed.format).lower() != suffix[1:]:
        raise AdapterBridgeError(
            f"Adapter format mismatch: expected {suffix[1:]}, received {parsed.format!r}"
        )

    return build_manifest_from_parsed(
        parsed,
        title=title,
        document_type=document_type,
        language_code=language_code,
        metadata=metadata,
    )
