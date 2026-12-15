import pymupdf
import json
from pathlib import Path

pdf_path = Path(
    r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\original_documents"
    r"\9. Atomic Foundations of Matter.pdf"
)

if not pdf_path.is_file():
    raise FileNotFoundError(pdf_path)

doc = pymupdf.open(pdf_path)

targets = [315, 332, 355, 368]

keys = [
    "Type", "S", "G", "BC", "TR", "CS",
    "I", "K", "BBox", "Resources", "Length"
]

result = {
    "source_pdf": str(pdf_path),
    "page_count": doc.page_count,
    "objects": {}
}

for xref in targets:
    if xref > doc.xref_length() - 1:
        result["objects"][str(xref)] = {
            "error": "XREF outside document range"
        }
        continue

    entry = {
        "object": doc.xref_object(xref, compressed=False),
        "keys": {}
    }

    for key in keys:
        try:
            kind, value = doc.xref_get_key(xref, key)
            entry["keys"][key] = {
                "type": kind,
                "value": value
            }
        except Exception as exc:
            entry["keys"][key] = {
                "error": str(exc)
            }

    try:
        stream = doc.xref_stream(xref)
        entry["stream"] = {
            "exists": stream is not None,
            "decoded_length": len(stream) if stream else 0,
            "first_160_bytes_hex": (
                stream[:160].hex() if stream else None
            )
        }
    except Exception as exc:
        entry["stream_error"] = str(exc)

    result["objects"][str(xref)] = entry

output = Path(
    r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\processed_documents"
    r"\visual_intelligence\page_context\pdf_object_audit"
    r"\softmask_object_inspection.json"
)

output.parent.mkdir(parents=True, exist_ok=True)
output.write_text(
    json.dumps(result, indent=2),
    encoding="utf-8"
)

doc.close()

print("SOFT-MASK OBJECT INSPECTION COMPLETE")
print("PDF:", pdf_path.name)
print("Page count:", result["page_count"])
print("XREFs inspected:", targets)
print("Output:", output)
