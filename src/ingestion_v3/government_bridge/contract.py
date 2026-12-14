from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections import defaultdict
from typing import Any, Mapping

CONTRACT_VERSION = "government-document-ingestion-v1"
_NAMESPACE = uuid.UUID("8a4d55a9-31b5-4b3a-8e30-8f7e8a90b1d2")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class BridgeValidationError(ValueError):
    """Raised when parsed source data cannot satisfy the bridge contract."""


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _stable_uuid(kind: str, *parts: Any) -> str:
    payload = json.dumps([kind, *parts], ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), default=str)
    return str(uuid.uuid5(_NAMESPACE, payload))


def _required_string(obj: Mapping[str, Any], key: str) -> str:
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        raise BridgeValidationError(f"{key} must be a non-empty string")
    return value.strip()


def _locator_dict(locator: Any) -> dict[str, Any]:
    if hasattr(locator, "__dataclass_fields__"):
        from dataclasses import asdict
        value = asdict(locator)
    elif isinstance(locator, Mapping):
        value = dict(locator)
    else:
        raise BridgeValidationError("Evidence locator must be a dataclass or mapping")
    kind = value.get("kind")
    if not isinstance(kind, str) or not kind.strip():
        raise BridgeValidationError("locator.kind must be a non-empty string")
    # A PDF page is a physical locator. Do not infer it for DOCX/XLSX/CSV.
    page = value.get("page_number")
    if page is not None and (not isinstance(page, int) or isinstance(page, bool) or page < 1):
        raise BridgeValidationError("locator.page_number must be a positive 1-based integer")
    return value


def build_document_manifest(parsed: Any, *, title: str | None = None,
                            document_type: str = "unknown",
                            language_code: str = "und",
                            metadata: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Convert an Ingestion V3 ParsedDocument into a deterministic, DB-free manifest.

    This function does not connect to PostgreSQL/Qdrant and does not write files.
    It intentionally does not invent government authority metadata or page numbers.
    """
    source_sha = _required_string(parsed.__dict__, "source_sha256").lower()
    if not _SHA256_RE.fullmatch(source_sha):
        raise BridgeValidationError("source_sha256 must be a 64-character SHA-256 hex digest")

    filename = _required_string(parsed.__dict__, "source_filename")
    source_path = _required_string(parsed.__dict__, "source_path")
    mime_type = _required_string(parsed.__dict__, "mime_type")
    source_format = _required_string(parsed.__dict__, "format").lower()
    doc_title = (title or (getattr(parsed, "metadata", {}) or {}).get("title") or filename).strip()
    if not doc_title:
        raise BridgeValidationError("title must not be empty")

    stable_key = "sha256:" + source_sha
    document_ref = _stable_uuid("document", stable_key)
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    unpaged: list[dict[str, Any]] = []
    seen_unit_ids: set[str] = set()

    units = getattr(parsed, "units", None)
    if units is None:
        raise BridgeValidationError("ParsedDocument.units is required")

    for unit in units:
        unit_id = _required_string(unit.__dict__, "unit_id")
        text = getattr(unit, "text", None)
        if not isinstance(text, str):
            raise BridgeValidationError(f"Evidence unit {unit_id}: text must be a string")
        locator = _locator_dict(getattr(unit, "locator", None))
        if unit_id in seen_unit_ids:
            raise BridgeValidationError(f"Duplicate unit_id: {unit_id}")
        seen_unit_ids.add(unit_id)
        content_hash = _sha256_text(text)
        evidence_id = _stable_uuid("evidence", stable_key, unit_id, content_hash)
        row = {
            "evidence_id": evidence_id,
            "unit_id": unit_id,
            "evidence_type": "text",
            "text": text,
            "text_sha256": content_hash,
            "locator": locator,
            "extraction_method": _required_string(unit.__dict__, "extraction_method"),
            "language_code": getattr(unit, "language_code", "und") or "und",
            "attributes": getattr(unit, "attributes", {}) or {},
        }
        page_number = locator.get("page_number")
        if page_number is None:
            unpaged.append(row)
        else:
            grouped[page_number].append(row)

    pages = []
    for page_number in sorted(grouped):
        evidence = grouped[page_number]
        page_text = "\n".join(item["text"] for item in evidence if item["text"].strip())
        page_id = _stable_uuid("page", stable_key, page_number)
        pages.append({
            "page_ref": page_id,
            "page_number": page_number,
            "page_text": page_text,
            "page_sha256": _sha256_text(page_text),
            "evidence": evidence,
        })

    manifest = {
        "contract_version": CONTRACT_VERSION,
        "mode": "DRY_RUN_MANIFEST",
        "document": {
            "document_ref": document_ref,
            "stable_key": stable_key,
            "title": doc_title,
            "document_type": document_type,
            "language_code": language_code or "und",
            "source_path": source_path,
            "source_filename": filename,
            "source_sha256": source_sha,
            "mime_type": mime_type,
            "source_format": source_format,
            "metadata": dict(metadata or getattr(parsed, "metadata", {}) or {}),
        },
        "pages": pages,
        "unpaged_evidence": unpaged,
        "summary": {
            "page_count": len(pages),
            "evidence_unit_count": len(seen_unit_ids),
            "unpaged_evidence_count": len(unpaged),
        },
        "persistence": {
            "postgresql_written": False,
            "qdrant_written": False,
            "source_modified": False,
        },
    }
    validate_document_manifest(manifest)
    return manifest


def validate_document_manifest(manifest: Mapping[str, Any]) -> None:
    if manifest.get("contract_version") != CONTRACT_VERSION:
        raise BridgeValidationError("Unsupported contract_version")
    doc = manifest.get("document")
    if not isinstance(doc, Mapping):
        raise BridgeValidationError("document must be an object")
    stable_key = _required_string(doc, "stable_key")
    if not stable_key.startswith("sha256:") or not _SHA256_RE.fullmatch(stable_key[7:]):
        raise BridgeValidationError("document.stable_key must be sha256:<64 lowercase hex>")
    if doc.get("source_sha256") != stable_key[7:]:
        raise BridgeValidationError("source_sha256 and stable_key disagree")
    _required_string(doc, "title")
    _required_string(doc, "source_filename")

    refs: set[str] = set()
    page_numbers: set[int] = set()
    evidence_count = 0
    for page in manifest.get("pages", []):
        number = page.get("page_number")
        if not isinstance(number, int) or isinstance(number, bool) or number < 1:
            raise BridgeValidationError("Each page requires a positive 1-based page_number")
        if number in page_numbers:
            raise BridgeValidationError(f"Duplicate page_number: {number}")
        page_numbers.add(number)
        if not _SHA256_RE.fullmatch(str(page.get("page_sha256", ""))):
            raise BridgeValidationError(f"Invalid page_sha256 for page {number}")
        for evidence in page.get("evidence", []):
            eid = _required_string(evidence, "evidence_id")
            if eid in refs:
                raise BridgeValidationError(f"Duplicate evidence_id: {eid}")
            refs.add(eid)
            evidence_count += 1
    for evidence in manifest.get("unpaged_evidence", []):
        eid = _required_string(evidence, "evidence_id")
        if eid in refs:
            raise BridgeValidationError(f"Duplicate evidence_id: {eid}")
        refs.add(eid)
        evidence_count += 1

    summary = manifest.get("summary") or {}
    if summary.get("page_count") != len(page_numbers):
        raise BridgeValidationError("summary.page_count mismatch")
    if summary.get("evidence_unit_count") != evidence_count:
        raise BridgeValidationError("summary.evidence_unit_count mismatch")
    persistence = manifest.get("persistence") or {}
    if any(persistence.get(k) is not False for k in
           ("postgresql_written", "qdrant_written", "source_modified")):
        raise BridgeValidationError("This phase only permits a non-persistent dry-run manifest")
