from __future__ import annotations
import csv
from pathlib import Path
from ..contracts import SourceLocator, validate_source, ParseError
from .common import build_document

def parse(path: str | Path, encoding: str = 'utf-8-sig', delimiter: str | None = None):
    source = validate_source(path)
    if source.suffix.lower() != '.csv':
        raise ValueError('CSV adapter requires .csv')
    units = []
    with source.open('r', encoding=encoding, newline='') as stream:
        sample = stream.read(8192)
        stream.seek(0)
        if delimiter is None:
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=',;\t|')
            except csv.Error:
                dialect = csv.excel
        else:
            class ExplicitDialect(csv.excel):
                pass
            dialect = ExplicitDialect
            dialect.delimiter = delimiter
        reader = csv.reader(stream, dialect)
        header = None
        for row_index, row in enumerate(reader):
            if row_index == 0:
                header = row
            for col_index, value in enumerate(row):
                if value != '':
                    units.append((value, SourceLocator(kind='csv_cell', row_index=row_index + 1, column_index=col_index + 1, extra={'column_name': header[col_index] if header and col_index < len(header) else None}), 'python_csv_stream', {'column_name': header[col_index] if header and col_index < len(header) else None}))
    return build_document(source, 'csv', units, {'header': header or [], 'row_count_including_header': row_index + 1 if 'row_index' in locals() else 0, 'streaming': True, 'encoding': encoding})
