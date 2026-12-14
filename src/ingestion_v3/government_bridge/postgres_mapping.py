"""Pure mapping from Phase 2E manifests to the existing PostgreSQL store API.

No database connection, SQL execution, file writes, or Qdrant operations occur
in this module. It produces validated record dictionaries for the existing
src.rag_v2.postgres_store upsert functions.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Mapping

from .contract import validate_document_manifest


class PostgreSQLMappingError(ValueError):
    """Raised when a manifest cannot be mapped without losing provenance."""


def _mapping(value: Any, label: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise PostgreSQLMappingError(f"{label} must be an object")
    return dict(value)


def _evidence_type(extraction_method: str) -> str:
    method = extraction_method.casefold()
    if "ocr" in method:
        return "ocr_text"
    if "visual" in method or "vision" in method or "qwen" in method:
        return "visual_description"
    # The current DB CHECK constraint has no generic csv/docx/xlsx text type.
    # native_text is the supported text-evidence category; exact parser identity
    # remains recorded in source_model and provenance.extraction_method.
    return "native_text"


def _confidence(attributes: Mapping[str, Any]) -> float | None:
    value = attributes.get("confidence")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PostgreSQLMappingError("Evidence confidence must be numeric")
    number = float(value)
    if not 0.0 <= number <= 1.0:
        raise PostgreSQLMappingError("Evidence confidence must be between 0 and 1")
    return number


def _bbox_from_locator(locator: Mapping[str, Any]) -> Any:
    """Read bbox from either the direct locator field or the V3 extra payload.

    The complete locator (including coordinate system and image dimensions)
    is retained in provenance; this helper only promotes the bbox value into
    the dedicated PostgreSQL bbox column.
    """
    bbox = locator.get("bbox")
    if bbox is not None:
        return bbox
    extra = _mapping(locator.get("extra"), "evidence.locator.extra")
    return extra.get("bbox")


def _search_text(doc: Mapping[str, Any], metadata: Mapping[str, Any],
                 pages: list[Mapping[str, Any]],
                 unpaged_evidence: list[Mapping[str, Any]]) -> str:
    """Build deterministic searchable text without inventing metadata.

    Explicit metadata.search_text is retained. Evidence text is appended so a
    missing search_text cannot leave an otherwise OCR'd document unsearchable.
    Only scalar text values are included; structured metadata stays structured.
    """
    parts: list[str] = []

    def add(value: Any, label: str) -> None:
        if value is None:
            return
        if not isinstance(value, str):
            raise PostgreSQLMappingError(f"{label} must be text when used in search_text")
        value = value.strip()
        if value and value not in parts:
            parts.append(value)

    add(doc.get("title"), "document.title")
    for field in ("title_local", "subject", "abstract_text", "issuing_office", "search_text"):
        value = metadata.get(field)
        if field == "title_local" and isinstance(value, Mapping):
            for localized in value.values():
                if isinstance(localized, str):
                    add(localized, "document.metadata.title_local")
        else:
            add(value, f"document.metadata.{field}")

    # Evidence is authoritative source text. Do not threshold or discard
    # low-confidence OCR here; confidence and unverified status remain attached
    # to each evidence record for downstream review.
    for page in pages:
        for item in page.get("evidence", []) or []:
            add(item.get("text"), "evidence.text")
        # Preserve page text when an adapter supplies it without evidence units.
        if not page.get("evidence"):
            add(page.get("page_text"), "page.page_text")
    for item in unpaged_evidence:
        add(item.get("text"), "unpaged_evidence.text")

    return "\n".join(parts)


def manifest_to_postgres_records(
    manifest: Mapping[str, Any], *, source_uri: str | None = None
) -> dict[str, Any]:
    """Convert a Phase 2E manifest to document/page/evidence upsert records.

    The document's deterministic stable_key is the PostgreSQL identity key.
    Page IDs are deliberately not fabricated: upsert_page() returns the real
    DB page_id, which the later persistence coordinator must resolve before
    inserting page-linked evidence.
    """
    validate_document_manifest(manifest)
    doc = _mapping(manifest.get("document"), "document")
    metadata = _mapping(doc.get("metadata"), "document.metadata")
    pages = list(manifest.get("pages", []) or [])
    unpaged_evidence = list(manifest.get("unpaged_evidence", []) or [])

    language = doc.get("language_code") or "und"
    if not isinstance(language, str) or not language.strip():
        raise PostgreSQLMappingError("document.language_code must be non-empty text")

    page_count = int((manifest.get("summary") or {}).get("page_count", len(pages)))
    search_text = _search_text(doc, metadata, pages, unpaged_evidence)

    document_record = {
        "stable_key": doc["stable_key"],
        "title": doc["title"],
        "title_local": metadata.get("title_local") or {},
        "document_type": doc.get("document_type") or "unknown",
        "language_code": language,
        "language_codes": metadata.get("language_codes") or [language],
        "issuing_org_id": metadata.get("issuing_org_id"),
        "jurisdiction_id": metadata.get("jurisdiction_id"),
        "issuing_office": metadata.get("issuing_office"),
        "subject": metadata.get("subject"),
        "abstract_text": metadata.get("abstract_text"),
        "source_uri": source_uri if source_uri is not None else doc.get("source_path"),
        "source_filename": doc.get("source_filename"),
        "source_sha256": doc.get("source_sha256"),
        "mime_type": doc.get("mime_type"),
        "page_count": page_count,
        "publication_status": metadata.get("publication_status") or "unknown",
        "effective_status": metadata.get("effective_status") or "unknown",
        "metadata": metadata,
        "search_text": search_text,
    }

    page_records: list[dict[str, Any]] = []
    evidence_records: list[dict[str, Any]] = []

    def convert_evidence(item: Mapping[str, Any], page_number: int | None) -> dict[str, Any]:
        locator = _mapping(item.get("locator"), "evidence.locator")
        attributes = _mapping(item.get("attributes"), "evidence.attributes")
        extraction_method = item.get("extraction_method")
        if not isinstance(extraction_method, str) or not extraction_method.strip():
            raise PostgreSQLMappingError("evidence.extraction_method must be non-empty")
        text = item.get("text")
        if not isinstance(text, str):
            raise PostgreSQLMappingError("evidence.text must be a string")
        evidence_page = locator.get("page_number")
        if evidence_page != page_number:
            raise PostgreSQLMappingError("Evidence page locator disagrees with manifest grouping")
        bbox = _bbox_from_locator(locator)
        if bbox is not None and not isinstance(bbox, (list, tuple, dict)):
            raise PostgreSQLMappingError("Evidence bbox must be an array or object")
        provenance = {
            "contract_version": manifest.get("contract_version"),
            "unit_id": item.get("unit_id"),
            "locator": locator,
            "text_sha256": item.get("text_sha256"),
            "extraction_method": extraction_method,
            "attributes": attributes,
        }
        field_path = attributes.get("field_path")
        return {
            "evidence_id": item.get("evidence_id"),
            "page_id": None,  # resolved from upsert_page() at persistence time
            "evidence_type": _evidence_type(extraction_method),
            "field_path": field_path,
            "evidence_text": text,
            "page_number": page_number,
            "bbox": bbox,
            "source_model": extraction_method,
            "confidence": _confidence(attributes),
            "verification_status": "unverified",
            "provenance": provenance,
        }

    for page in pages:
        number = int(page["page_number"])
        units = page.get("evidence", []) or []
        methods = sorted({str(x.get("extraction_method") or "unknown") for x in units})
        page_text = page.get("page_text") or ""
        all_native = bool(methods) and all(
            "pymupdf" in method.casefold() or "native" in method.casefold()
            for method in methods
        )
        page_records.append({
            "page_number": number,
            "page_label": str(number),
            "native_text": page_text if all_native else None,
            "extracted_text": None if all_native else page_text,
            "text_language": language,
            "extraction_method": methods[0] if len(methods) == 1 else ("mixed" if methods else "unknown"),
            "page_sha256": page.get("page_sha256"),
            "page_metadata": {
                "page_ref": page.get("page_ref"),
                "evidence_count": len(units),
                "source_format": doc.get("source_format"),
            },
        })
        for item in units:
            evidence_records.append(convert_evidence(item, number))

    for item in unpaged_evidence:
        evidence_records.append(convert_evidence(item, None))

    return {
        "document": document_record,
        "pages": page_records,
        "evidence": evidence_records,
        "summary": {
            "page_records": len(page_records),
            "evidence_records": len(evidence_records),
            "unpaged_evidence_records": sum(1 for x in evidence_records if x["page_number"] is None),
            "database_writes": False,
            "qdrant_writes": False,
        },
    }
