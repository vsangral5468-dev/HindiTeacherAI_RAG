import fitz
import json
from pathlib import Path

pdf = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\original_documents\9. Atomic Foundations of Matter.pdf")

doc = fitz.open(pdf)

# PyMuPDF page index 11 = PDF page 12
page = doc[11]

result = {
    "pdf": str(pdf),
    "page_index": 11,
    "pdf_page_number": 12,
    "page_rect": list(page.rect),
    "image_info": [],
    "image_list": [],
}

for item in page.get_image_info(xrefs=True):
    result["image_info"].append({
        "xref": item.get("xref"),
        "bbox": list(item.get("bbox", [])),
        "width": item.get("width"),
        "height": item.get("height"),
        "colorspace": item.get("colorspace"),
        "has_mask": item.get("has-mask"),
    })

for item in page.get_images(full=True):
    result["image_list"].append({
        "xref": item[0],
        "smask": item[1],
        "width": item[2],
        "height": item[3],
        "bpc": item[4],
        "colorspace": item[5],
        "name": item[7],
    })

out = (
    pdf.parent.parent
    / "processed_documents"
    / "visual_intelligence"
    / "page_context"
    / "pdf_object_audit"
)
out.mkdir(parents=True, exist_ok=True)

output = out / "page12_image_placements.json"
output.write_text(json.dumps(result, indent=2), encoding="utf-8")

print(json.dumps(result, indent=2))
print("\nOUTPUT:", output)

doc.close()
