from __future__ import annotations
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

@dataclass(frozen=True)
class SourceLocator:
    """Format-neutral source location. Never invent a PDF page for non-PDF data."""
    kind: str
    page_number: int | None = None
    page_label: str | None = None
    paragraph_index: int | None = None
    table_index: int | None = None
    row_index: int | None = None
    column_index: int | None = None
    cell_ref: str | None = None
    section_path: tuple[str, ...] = ()
    extra: dict[str, Any] = field(default_factory=dict)

@dataclass(frozen=True)
class EvidenceUnit:
    unit_id: str
    text: str
    locator: SourceLocator
    extraction_method: str
    language_code: str = "und"
    attributes: dict[str, Any] = field(default_factory=dict)

@dataclass(frozen=True)
class ParsedDocument:
    schema_version: str
    source_path: str
    source_filename: str
    source_sha256: str
    mime_type: str
    format: str
    units: tuple[EvidenceUnit, ...]
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

class ParseError(RuntimeError):
    pass

class UnsupportedFormatError(ParseError):
    pass

def validate_source(path: str | Path) -> Path:
    p = Path(path).expanduser().resolve(strict=True)
    if not p.is_file():
        raise ParseError(f"Source is not a regular file: {p}")
    return p
