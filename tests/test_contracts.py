import unittest
from src.text_rag_v1.common import validate_text_rows, fts_query, stable_uuid

class ContractTests(unittest.TestCase):
    def test_valid_text(self):
        rows=[{"record_id":"x","evidence_type":"native_text","content":"atom","embedding_text":"atom","metadata":{"document_id":"D","document_filename":"a.pdf","pdf_page_number":1,"language":"en"}}]
        self.assertEqual(validate_text_rows(rows),[])
    def test_visual_rejected(self):
        rows=[{"record_id":"x","evidence_type":"visual_description","content":"diagram","embedding_text":"diagram","metadata":{"document_id":"D","document_filename":"a.pdf","pdf_page_number":1,"language":"und"}}]
        self.assertTrue(any("non-text" in e for e in validate_text_rows(rows)))
    def test_duplicate_rejected(self):
        r={"record_id":"x","evidence_type":"native_text","content":"a","embedding_text":"a","metadata":{"document_id":"D","document_filename":"a.pdf","pdf_page_number":1,"language":"en"}}
        self.assertTrue(any("duplicate" in e for e in validate_text_rows([r,r])))
    def test_fts_hindi_and_english_tokens(self):
        q=fts_query("परमाणु atom structure")
        self.assertIn("परमाणु",q); self.assertIn("atom",q)
    def test_stable_ids(self):
        self.assertEqual(stable_uuid("abc"),stable_uuid("abc"))

if __name__=="__main__": unittest.main()
