
from pathlib import Path
import subprocess
import pymupdf

PDF = Path(
    r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\original_documents\Hindi_Textbook.pdf"
)

OUT = Path(
    r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\processed\ocr_test"
)

TESS = Path(
    r"C:\Users\zero_trace\AppData\Local\Programs\Tesseract-OCR\tesseract.exe"
)

TESSDATA = Path(
    r"C:\Users\zero_trace\AppData\Local\Tesseract-OCR\tessdata"
)

OUT.mkdir(parents=True, exist_ok=True)

doc = pymupdf.open(PDF)

for page_no in [2, 20]:

    print(f"\nProcessing page {page_no}...")

    page = doc[page_no - 1]

    pix = page.get_pixmap(
        matrix=pymupdf.Matrix(2, 2),
        alpha=False
    )

    image = OUT / f"page_{page_no}.png"
    text_file = OUT / f"page_{page_no}_ocr.txt"

    pix.save(image)

    command = [
        str(TESS),
        str(image),
        "stdout",
        "-l", "hin+eng",
        "--psm", "3",
        "--tessdata-dir", str(TESSDATA)
    ]

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace"
    )

    if result.returncode != 0:
        print("OCR ERROR:", result.stderr)
        continue

    text_file.write_text(result.stdout, encoding="utf-8")

    print("Characters:", len(result.stdout))
    print("Saved:", text_file)
    print("\nOCR PREVIEW:")
    print(result.stdout[:1500])

doc.close()

print("\nOCR TEST FINISHED")
