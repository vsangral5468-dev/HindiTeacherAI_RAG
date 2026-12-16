from __future__ import annotations
from pathlib import Path
from ..contracts import SourceLocator, validate_source, ParseError
from .common import build_document

def parse(path: str | Path):
    source = validate_source(path)
    if source.suffix.lower() != '.docx':
        raise ValueError('DOCX adapter requires .docx')
    try:
        from docx import Document
    except ImportError as exc:
        raise ParseError('python-docx is required; no package was installed.') from exc
    doc = Document(source)
    units = []
    section: list[str] = []
    paragraph_index = 0
    for para in doc.paragraphs:
        text = para.text
        style = para.style.name if para.style else ''
        if style.lower().startswith('heading') and text.strip():
            level = ''.join(ch for ch in style if ch.isdigit())
            depth = max(1, int(level or 1))
            section = section[:depth-1] + [text.strip()]
        if text.strip():
            units.append((text, SourceLocator(kind='docx_paragraph', paragraph_index=paragraph_index, section_path=tuple(section), extra={'style': style}), 'python_docx', {'style': style}))
        paragraph_index += 1
    for table_index, table in enumerate(doc.tables):
        for row_index, row in enumerate(table.rows):
            for col_index, cell in enumerate(row.cells):
                text = cell.text
                if text.strip():
                    units.append((text, SourceLocator(kind='docx_table_cell', table_index=table_index, row_index=row_index, column_index=col_index, extra={'section_path': section.copy()}), 'python_docx', {'table_index': table_index, 'row_index': row_index, 'column_index': col_index}))
    return build_document(source, 'docx', units, {'paragraph_count': paragraph_index, 'table_count': len(doc.tables), 'page_numbers_available': False})
