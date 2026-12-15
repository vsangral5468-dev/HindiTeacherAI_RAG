import fitz
import json
import re
import hashlib
from pathlib import Path

ROOT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
PDF = ROOT / "data" / "original_documents" / "9. Atomic Foundations of Matter.pdf"

OUT = (
    ROOT / "data" / "processed_documents" / "visual_intelligence"
    / "page_context" / "pdf_object_audit"
)
OUT.mkdir(parents=True, exist_ok=True)

PAGE_INDEX = 11
TARGETS = [360, 358, 398, 396, 412, 410, 323, 319, 337, 335, 321]

doc = fitz.open(PDF)
page = doc[PAGE_INDEX]

def object_text(xref):
    try:
        return doc.xref_object(xref, compressed=False)
    except Exception as e:
        return f"OBJECT ERROR: {e}"

def stream_info(xref):
    try:
        data = doc.xref_stream(xref)
        if data is None:
            return None
        return {
            "decoded_length": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "first_160_bytes_hex": data[:160].hex(),
            "first_500_bytes_text": data[:500].decode(
                "latin-1", errors="replace"
            )
        }
    except Exception as e:
        return {"error": str(e)}

# Page content streams
content_xrefs = page.get_contents()
contents = []

for xref in content_xrefs:
    data = doc.xref_stream(xref)
    text = data.decode("latin-1", errors="replace") if data else ""
    contents.append({
        "xref": xref,
        "decoded_content": text
    })

# Page resource dictionary
resources = doc.xref_get_key(page.xref, "Resources")

# Images reported by PyMuPDF
page_images = page.get_images(full=True)
image_info = page.get_image_info(xrefs=True)

# Search all indirect objects for references to target XREFs.
references = {}

for target in TARGETS:
    pattern = re.compile(rf"(?<!\d){target}\s+0\s+R(?!\d)")
    found = []

    for xref in range(1, doc.xref_length()):
        try:
            obj = doc.xref_object(xref, compressed=False)
            if pattern.search(obj):
                found.append({
                    "referencing_xref": xref,
                    "object": obj[:3000]
                })
        except Exception:
            continue

    references[str(target)] = found

# Detailed target objects and stream metadata
target_objects = {}

for xref in TARGETS:
    target_objects[str(xref)] = {
        "object": object_text(xref),
        "stream": stream_info(xref)
    }

# Page content stream text file
content_path = OUT / "page12_content_streams.txt"

with content_path.open("w", encoding="utf-8") as f:
    f.write(f"PDF: {PDF}\n")
    f.write(f"PAGE: 12\n")
    f.write(f"PAGE XREF: {page.xref}\n")
    f.write(f"PAGE CONTENT XREFS: {content_xrefs}\n\n")

    f.write("PAGE RESOURCE DICTIONARY\n")
    f.write(str(resources))
    f.write("\n\n")

    for item in contents:
        f.write("=" * 80 + "\n")
        f.write(f"CONTENT XREF {item['xref']}\n")
        f.write("=" * 80 + "\n")
        f.write(item["decoded_content"])
        f.write("\n\n")

report = {
    "source_pdf": str(PDF),
    "page_number": 12,
    "page_xref": page.xref,
    "page_resources": {
        "type": resources[0],
        "value": resources[1]
    },
    "page_content_xrefs": content_xrefs,
    "page_images_full": [
        list(item) for item in page_images
    ],
    "page_image_info": image_info,
    "target_objects": target_objects,
    "references_to_target_objects": references,
    "content_stream_file": str(content_path),
    "source_pdf_modified": False
}

report_path = OUT / "pdf_object_relationship_report.json"
report_path.write_text(
    json.dumps(report, indent=2, default=str),
    encoding="utf-8"
)

print("=" * 60)
print("PDF OBJECT RELATIONSHIP AUDIT COMPLETE")
print("=" * 60)
print("PDF page: 12")
print("Page XREF:", page.xref)
print("Content streams:", content_xrefs)
print("Page images:", len(page_images))
print("Image placements:", len(image_info))

print("\nTARGET OBJECT REFERENCES")
for target, refs in references.items():
    print(f"XREF {target}: referenced by", [
        item["referencing_xref"] for item in refs
    ])

print("\nREPORT:", report_path)
print("CONTENT STREAMS:", content_path)
print("Original PDF modified: NO")

doc.close()
