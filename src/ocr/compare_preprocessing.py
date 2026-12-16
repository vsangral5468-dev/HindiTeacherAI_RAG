
from pathlib import Path
import subprocess
import pymupdf
import cv2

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
    r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\processed\ocr_preprocessing"
)

OUT.mkdir(parents=True, exist_ok=True)

doc = pymupdf.open(PDF)
page = doc[19]

pix = page.get_pixmap(
    matrix=pymupdf.Matrix(3, 3),
    alpha=False
)

source = OUT / "original.png"
pix.save(source)

image = cv2.imread(str(source))
gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

# Method 1: Grayscale
cv2.imwrite(str(OUT / "01_grayscale.png"), gray)

# Method 2: Upscaled + sharpening
blur = cv2.GaussianBlur(gray, (0, 0), 1.2)
sharp = cv2.addWeighted(gray, 1.8, blur, -0.8, 0)
cv2.imwrite(str(OUT / "02_sharpened.png"), sharp)

# Method 3: Adaptive threshold
adaptive = cv2.adaptiveThreshold(
    gray,
    255,
    cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
    cv2.THRESH_BINARY,
    31,
    11
)
cv2.imwrite(str(OUT / "03_adaptive.png"), adaptive)

for name in ["01_grayscale", "02_sharpened", "03_adaptive"]:

    image_path = OUT / f"{name}.png"

    command = [
        str(TESS),
        str(image_path),
        "stdout",
        "-l", "hin+eng",
        "--psm", "4",
        "--tessdata-dir", str(TESSDATA)
    ]

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace"
    )

    print("\n" + "=" * 60)
    print("METHOD:", name)
    print("CHARACTERS:", len(result.stdout))
    print(result.stdout[:1200])

doc.close()
print("\nPREPROCESSING TEST COMPLETE")
