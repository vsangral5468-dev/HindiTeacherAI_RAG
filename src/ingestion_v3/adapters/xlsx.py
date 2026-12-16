from __future__ import annotations
from pathlib import Path
from ..contracts import SourceLocator, validate_source, ParseError
from .common import build_document

def _cell_text(value):
    if value is None:
        return ''
    return str(value)

def parse(path: str | Path, include_empty: bool = False):
    source = validate_source(path)
    if source.suffix.lower() != '.xlsx':
        raise ValueError('XLSX adapter requires .xlsx')
    try:
        import openpyxl
    except ImportError as exc:
        raise ParseError('openpyxl is required; no package was installed.') from exc
    wb = openpyxl.load_workbook(source, read_only=True, data_only=False)
    units = []
    sheet_meta = []
    try:
        for ws in wb.worksheets:
            sheet_meta.append({'name': ws.title, 'max_row': ws.max_row, 'max_column': ws.max_column})
            for row in ws.iter_rows():
                for cell in row:
                    value = _cell_text(cell.value)
                    if value or include_empty:
                        locator = SourceLocator(kind='xlsx_cell', row_index=cell.row, column_index=cell.column, cell_ref=cell.coordinate, extra={'sheet_name': ws.title})
                        if value:
                            units.append((value, locator, 'openpyxl_read_only', {'sheet_name': ws.title, 'data_type': cell.data_type, 'number_format': cell.number_format}))
    finally:
        wb.close()
    return build_document(source, 'xlsx', units, {'sheets': sheet_meta, 'formula_policy': 'formulas retained as formula strings; cached values are not substituted'})
