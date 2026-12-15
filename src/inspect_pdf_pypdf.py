from pypdf import PdfReader
from pathlib import Path

path = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\original_documents\Hindi_Textbook.pdf")

print("FILE:", path)
print("SIZE:", path.stat().st_size)

try:
    reader = PdfReader(str(path), strict=False)

    print("PYPDF PAGE COUNT:", len(reader.pages))
    print("ENCRYPTED:", reader.is_encrypted)

    if len(reader.pages):
        for i, page in enumerate(reader.pages[:5]):
            text = page.extract_text() or ""
            print(f"PAGE {i+1}: {len(text)} text characters")

    print("METADATA:", reader.metadata)

except Exception as e:
    print("PYPDF ERROR:", repr(e))
