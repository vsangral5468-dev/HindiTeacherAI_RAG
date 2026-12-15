import pymupdf
from pathlib import Path

pdf_path = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\original_documents\Hindi_Textbook.pdf")

with pymupdf.open(pdf_path) as doc:
    print("PDF PAGE COUNT:", len(doc))
    print("PDF SIZE:", round(pdf_path.stat().st_size / (1024 * 1024), 2), "MB")

    for i, page in enumerate(doc):
        text = page.get_text("text").strip()
        images = page.get_images(full=True)

        print(
            f"Page {i+1}: "
            f"Text characters={len(text)}, "
            f"Embedded images={len(images)}"
        )

        if i >= 9:
            break
