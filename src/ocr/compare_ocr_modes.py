
from pathlib import Path
import subprocess
import pymupdf

PDF = Path(
    r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\original_documents\Hindi_Textbook.pdf"
)

TESS = Path(
    r"C:\Users\zero_trace\AppData\Local\Programs\Tesseract-OCR\tesseract.exe"
)

TESSDATA = Path(
    r"C:\Users\zero_trace\AppData\Local\Tesseract-OCR\tessdata"
)

OUT = Path(
    r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\processed\ocr_comparison"
)

OUT.mkdir(parents=True, exist_ok=True)

doc = pymupdf.open(PDF)

for page_no in [20]:
    page = doc[page_no - 1]

    pix = page.get_pixmap(
        matrix=pymupdf.Matrix(3, 3),
        alpha=False
    )

    image = OUT / f"page_{page_no}.png"
    pix.save(image)

    for psm in [3, 4, 6]:

        command = [
            str(TESS),
            str(image),
            "stdout",
            "-l", "hin+eng",
            "--psm", str(psm),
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
            print("ERROR PSM", psm, result.stderr)
            continue

        output_file = OUT / f"page_{page_no}_psm_{psm}.txt"

        output_file.write_text(
            result.stdout,
            encoding="utf-8"
        )

        print(f"\n{'=' * 60}")
        print("PAGE:", page_no, "| PSM:", psm)
        print("CHARACTERS:", len(result.stdout))
        print(result.stdout[:1800])

doc.close()

print("\nCOMPARISON COMPLETE")
