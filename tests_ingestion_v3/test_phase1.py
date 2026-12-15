import csv, tempfile, unittest
from pathlib import Path
from src.ingestion_v3.chunking import chunk_text, reconstruct_without_overlap
from src.ingestion_v3.identity import stable_key, stable_unit_id
from src.ingestion_v3.adapters.dispatch import parse
from src.ingestion_v3.contracts import UnsupportedFormatError

class Phase1Tests(unittest.TestCase):
    def test_chunk_coverage_ascii(self):
        text = ('Alpha beta gamma. ' * 500) + 'END'
        chunks = chunk_text(text, 140, 20)
        self.assertEqual(reconstruct_without_overlap(chunks), text)
    def test_chunk_coverage_hindi_unicode(self):
        text = ('भारत सरकार। हिंदी दस्तावेज़ परीक्षण है।\n' * 100) + 'अंतिम पंक्ति॥'
        chunks = chunk_text(text, 90, 15)
        self.assertEqual(reconstruct_without_overlap(chunks), text)
    def test_short_and_empty(self):
        self.assertEqual([x.text for x in chunk_text('नमस्ते', 10, 2)], ['नमस्ते'])
        self.assertEqual(chunk_text('', 10, 2), [])
    def test_invalid_overlap(self):
        with self.assertRaises(ValueError): chunk_text('x', 10, 10)
    def test_stable_ids(self):
        digest = 'a' * 64
        self.assertEqual(stable_key(digest), 'sha256:' + digest)
        self.assertEqual(stable_unit_id(digest, 'p1', 'b'*64), stable_unit_id(digest, 'p1', 'b'*64))
    def test_csv_cell_provenance(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'sample.csv'
            p.write_text('Name,Value\nनाम,भारत\n', encoding='utf-8')
            parsed = parse(p)
            self.assertEqual(parsed.format, 'csv')
            self.assertTrue(any(u.text == 'भारत' and u.locator.row_index == 2 and u.locator.column_index == 2 for u in parsed.units))
    def test_docx_paragraph_and_table_provenance(self):
        try:
            from docx import Document
        except ImportError:
            self.skipTest('python-docx not installed')
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'sample.docx'
            doc = Document(); doc.add_heading('मुख्य विषय', level=1); doc.add_paragraph('हिंदी अनुच्छेद')
            table = doc.add_table(rows=1, cols=2); table.cell(0, 0).text = 'शीर्षक'; table.cell(0, 1).text = 'मूल्य'; doc.save(p)
            parsed = parse(p)
            self.assertTrue(any(u.locator.kind == 'docx_paragraph' and u.locator.section_path == ('मुख्य विषय',) for u in parsed.units))
            self.assertTrue(any(u.locator.kind == 'docx_table_cell' and u.locator.row_index == 0 for u in parsed.units))
    def test_xlsx_sheet_cell_provenance(self):
        try:
            from openpyxl import Workbook
        except ImportError:
            self.skipTest('openpyxl not installed')
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'sample.xlsx'
            wb = Workbook(); ws = wb.active; ws.title = 'हिंदी'; ws['A1'] = 'नाम'; ws['B1'] = 'भारत'; ws['C1'] = '=1+2'; wb.save(p)
            parsed = parse(p)
            self.assertTrue(any(u.text == 'भारत' and u.locator.cell_ref == 'B1' and u.locator.extra['sheet_name'] == 'हिंदी' for u in parsed.units))
            self.assertTrue(any(u.text == '=1+2' for u in parsed.units))
    def test_pdf_native_page_locator(self):
        try:
            import fitz
        except ImportError:
            self.skipTest('PyMuPDF not installed')
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'sample.pdf'
            doc = fitz.open(); page = doc.new_page(); page.insert_text((72, 72), 'Evidence page one'); doc.save(p); doc.close()
            parsed = parse(p)
            self.assertTrue(any(u.locator.kind == 'pdf_page' and u.locator.page_number == 1 for u in parsed.units))
            self.assertEqual(parsed.metadata['extraction_policy'], 'native text only; OCR/rendering is not invoked')
    def test_legacy_doc_is_not_silently_converted(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'legacy.doc'; p.write_bytes(b'not a real doc')
            with self.assertRaises(UnsupportedFormatError): parse(p)

if __name__ == '__main__': unittest.main()
