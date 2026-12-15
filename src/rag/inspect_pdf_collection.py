from pathlib import Path
import fitz
import json

folder = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\original_documents")

report = []

for pdf in sorted(folder.glob("*.pdf")):
    doc = fitz.open(pdf)
    pages = []

    for i, page in enumerate(doc):
        text = page.get_text("text").strip()
        images = page.get_images(full=True)
        drawings = page.get_drawings()

        pages.append({
            "page": i + 1,
            "text_chars": len(text),
            "images": len(images),
            "drawings": len(drawings),
            "width": round(page.rect.width, 1),
            "height": round(page.rect.height, 1)
        })

    text_pages = sum(p["text_chars"] > 30 for p in pages)
    scanned_candidates = sum(p["text_chars"] <= 30 for p in pages)

    item = {
        "filename": pdf.name,
        "size_mb": round(pdf.stat().st_size / 1048576, 2),
        "page_count": len(doc),
        "pages_with_text": text_pages,
        "pages_with_little_or_no_text": scanned_candidates,
        "total_text_characters": sum(p["text_chars"] for p in pages),
        "total_images": sum(p["images"] for p in pages),
        "total_drawings": sum(p["drawings"] for p in pages),
        "sample_pages": pages[:3]
    }

    report.append(item)

    print("\n" + "=" * 65)
    print("FILE:", item["filename"])
    print("SIZE MB:", item["size_mb"])
    print("PAGES:", item["page_count"])
    print("PAGES WITH TEXT:", item["pages_with_text"])
    print("PAGES WITH LITTLE/NO TEXT:", item["pages_with_little_or_no_text"])
    print("TOTAL TEXT CHARACTERS:", item["total_text_characters"])
    print("IMAGE OBJECTS:", item["total_images"])
    print("DRAWING OBJECTS:", item["total_drawings"])
    print("FIRST THREE PAGES:")
    print(json.dumps(item["sample_pages"], indent=2))

    doc.close()

output = folder.parent / "pdf_inspection_report.json"
output.write_text(
    json.dumps(report, ensure_ascii=False, indent=2),
    encoding="utf-8"
)

print("\n========== INSPECTION COMPLETE ==========")
print("Report:", output)
