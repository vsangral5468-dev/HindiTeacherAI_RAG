from __future__ import annotations
from pathlib import Path
from ..contracts import SourceLocator, validate_source, ParseError
from .common import build_document

def parse(path: str | Path):
    source = validate_source(path)
    if source.suffix.lower() != '.pdf':
        raise ValueError('PDF adapter requires .pdf')
    try:
        import fitz
    except ImportError as exc:
        raise ParseError('PyMuPDF is required in the RAG environment; no package was installed.') from exc
    units = []
    with fitz.open(source) as pdf:
        if getattr(pdf, 'is_encrypted', False) and not pdf.needs_pass:
            pass
        if pdf.needs_pass:
            raise ParseError('Encrypted PDF requires an explicit password workflow; none is attempted.')
        page_count = len(pdf)
        for page_no, page in enumerate(pdf, start=1):
            text = page.get_text('text', sort=True)
            if text and text.strip():
                units.append((text, SourceLocator(kind='pdf_page', page_number=page_no), 'pymupdf_native', {'page_width': page.rect.width, 'page_height': page.rect.height}))
    return build_document(source, 'pdf', units, {'page_count': page_count, 'extraction_policy': 'native text only; OCR/rendering is not invoked'})
