import fitz
import json
import re
from pathlib import Path

ROOT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
FOLDER = ROOT / "data/original_documents"

FILES = {
    "Hindi": ("Hindi_Textbook.pdf", [1, 2, 20, 90, 180]),
    "English": ("Class 6 English Poorvi Chapter 1 Fables And Folk Tales.pdf", [1, 2, 27, 54]),
    "Chemistry": ("9. Atomic Foundations of Matter.pdf", [1, 2, 11, 22]),
    "Biology": ("2. Cell - The Building Block of Life.pdf", [1, 2, 10, 20])
}

def inspect_text(text):
    replacement = text.count("\uFFFD")
    private_use = sum(
        1 for c in text
        if "\uE000" <= c <= "\uF8FF"
    )
    controls = sum(
        1 for c in text
        if ord(c) < 32 and c not in "\n\r\t"
    )

    return {
        "characters": len(text),
        "replacement_chars": replacement,
        "private_use_chars": private_use,
        "control_chars": controls
    }

report = {}

for subject, (filename, requested_pages) in FILES.items():
    path = FOLDER / filename
    doc = fitz.open(path)

    print("\n" + "=" * 75)
    print("SUBJECT:", subject)
    print("DOCUMENT:", filename)

    subject_data = []

    for page_number in requested_pages:
        if page_number > len(doc):
            continue

        page = doc[page_number - 1]
        text = page.get_text("text", sort=True).strip()
        metrics = inspect_text(text)

        record = {
            "page": page_number,
            **metrics,
            "preview": text[:550]
        }
        subject_data.append(record)

        print(f"\n--- PAGE {page_number} ---")
        print("Characters:", metrics["characters"])
        print("Replacement characters:", metrics["replacement_chars"])
        print("Private-use characters:", metrics["private_use_chars"])
        print("Control characters:", metrics["control_chars"])
        print("Text preview:")
        print(text[:550] if text else "[NO EXTRACTED TEXT]")

    report[subject] = subject_data
    doc.close()

output = ROOT / "data/processed/rag_prototype/text_quality_samples.json"
output.parent.mkdir(parents=True, exist_ok=True)
output.write_text(
    json.dumps(report, ensure_ascii=False, indent=2),
    encoding="utf-8"
)

print("\n========== TEXT QUALITY AUDIT COMPLETE ==========")
print("Saved:", output)
