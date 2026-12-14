from __future__ import annotations
import hashlib
import mimetypes
from pathlib import Path
from ..contracts import ParsedDocument, EvidenceUnit, SourceLocator
from ..identity import sha256_file, stable_unit_id

SCHEMA_VERSION = 'ingestion-v3-phase1.0'

def build_document(path: Path, fmt: str, units: list[tuple[str, SourceLocator, str, dict]], metadata=None) -> ParsedDocument:
    digest = sha256_file(path)
    evidence = []
    for text, locator, method, attrs in units:
        content_hash = hashlib.sha256(text.encode('utf-8')).hexdigest()
        locator_key = repr(locator)
        evidence.append(EvidenceUnit(
            unit_id=stable_unit_id(digest, locator_key, content_hash),
            text=text, locator=locator, extraction_method=method,
            language_code='und', attributes=attrs or {},
        ))
    mime = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
    return ParsedDocument(SCHEMA_VERSION, str(path), path.name, digest, mime, fmt, tuple(evidence), metadata or {})
