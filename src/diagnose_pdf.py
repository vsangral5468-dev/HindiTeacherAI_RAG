import pymupdf
from pathlib import Path

p = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\original_documents\Hindi_Textbook.pdf")

print("FILE SIZE:", p.stat().st_size)
print("PDF HEADER:", p.open("rb").read(20))

try:
    doc = pymupdf.open(p)

    print("IS PDF:", doc.is_pdf)
    print("PAGE COUNT:", doc.page_count)
    print("ENCRYPTED:", doc.is_encrypted)
    print("REPAIRED:", doc.is_repaired)
    print("METADATA:", doc.metadata)
    print("XREF LENGTH:", doc.xref_length())
    print("PDF CATALOG:", doc.pdf_catalog())

    catalog = doc.pdf_catalog()
    print("CATALOG OBJECT:")
    print(doc.xref_object(catalog))

    print("TABLE OF CONTENTS:", doc.get_toc())
    doc.close()

except Exception as e:
    print("PDF DIAGNOSTIC ERROR:", repr(e))
