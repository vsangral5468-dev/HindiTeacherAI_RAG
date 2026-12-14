"""Lazy, row-oriented CSV/XLSX evidence readers for Phase 1.2.

These functions yield records incrementally. Callers must consume records
incrementally too; collecting the iterator into a list defeats the memory goal.
"""
from __future__ import annotations

import csv
import hashlib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional, Sequence, Union


class SourceChangedError(RuntimeError):
    """Raised when the source file's digest differs after processing."""


@dataclass(frozen=True)
class StreamRecord:
    source_format: str
    locator: str
    text: str
    row_number: int
    column_number: int
    column_name: Optional[str] = None
    sheet_name: Optional[str] = None
    coordinate: Optional[str] = None
    data_type: Optional[str] = None


def sha256_file(path: Union[str, Path], block_size: int = 1024 * 1024) -> str:
    if block_size <= 0:
        raise ValueError("block_size must be positive")
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while True:
            block = stream.read(block_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


@contextmanager
def source_guard(path: Union[str, Path], block_size: int = 1024 * 1024):
    """Verify source bytes remain stable between entry and successful exit."""
    path = Path(path)
    before = sha256_file(path, block_size=block_size)
    yield before
    after = sha256_file(path, block_size=block_size)
    if before != after:
        raise SourceChangedError(
            f"Source changed while being processed: {path.name}; "
            f"before={before}; after={after}"
        )


def iter_csv_records(
    path: Union[str, Path],
    *,
    encoding: str = "utf-8-sig",
    delimiter: str = ",",
    has_header: bool = True,
    skip_empty: bool = True,
) -> Iterator[StreamRecord]:
    """Yield CSV cells in row-major order without retaining the full file."""
    path = Path(path)
    if len(delimiter) != 1:
        raise ValueError("delimiter must be exactly one character")

    with path.open("r", encoding=encoding, newline="") as stream:
        reader = csv.reader(stream, delimiter=delimiter)
        headers: Optional[Sequence[str]] = None
        logical_row = 0

        if has_header:
            try:
                headers = next(reader)
                logical_row = 1
            except StopIteration:
                return

        for row in reader:
            logical_row += 1
            for zero_col, value in enumerate(row):
                if skip_empty and value == "":
                    continue
                col_number = zero_col + 1
                name = (
                    headers[zero_col]
                    if headers is not None and zero_col < len(headers)
                    else None
                )
                label = name if name not in (None, "") else str(col_number)
                yield StreamRecord(
                    source_format="csv",
                    locator=f"csv:row={logical_row}:column={col_number}",
                    text=value,
                    row_number=logical_row,
                    column_number=col_number,
                    column_name=name,
                )


def iter_xlsx_records(
    path: Union[str, Path],
    *,
    sheet_names: Optional[Sequence[str]] = None,
    skip_empty: bool = True,
) -> Iterator[StreamRecord]:
    """Yield XLSX cells using openpyxl's read-only worksheet iterator."""
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise RuntimeError("XLSX streaming requires openpyxl") from exc

    path = Path(path)
    workbook = load_workbook(
        filename=path,
        read_only=True,
        data_only=False,
        keep_links=False,
    )
    try:
        selected = list(sheet_names) if sheet_names is not None else workbook.sheetnames
        unknown = [name for name in selected if name not in workbook.sheetnames]
        if unknown:
            raise ValueError(f"Unknown worksheet(s): {unknown}")

        for sheet_name in selected:
            worksheet = workbook[sheet_name]
            for row in worksheet.iter_rows():
                for cell in row:
                    value = cell.value
                    if value is None:
                        continue
                    text = str(value)
                    if skip_empty and text == "":
                        continue
                    yield StreamRecord(
                        source_format="xlsx",
                        locator=(
                            f"xlsx:sheet={sheet_name}:"
                            f"cell={cell.coordinate}"
                        ),
                        text=text,
                        row_number=cell.row,
                        column_number=cell.column,
                        sheet_name=sheet_name,
                        coordinate=cell.coordinate,
                        data_type=cell.data_type,
                    )
    finally:
        workbook.close()
