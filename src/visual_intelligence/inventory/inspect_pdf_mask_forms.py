import pymupdf
import json
from pathlib import Path

pdf_path = Path(
    r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\original_documents"
    r"\9. Atomic Foundations of Matter.pdf"
)

doc = pymupdf.open(pdf_path)

targets = [181, 316, 333, 356, 369]

result = {
    "source_pdf": str(pdf_path),
    "objects": {}
}

for xref in targets:
    item = {
        "object": doc.xref_object(xref, compressed=False),
        "keys": {},
    }

    for key in [
        "Type", "Subtype", "S", "CS", "I", "K",
        "BBox", "Matrix", "Resources", "Group",
        "Filter", "Length"
    ]:
        try:
            kind, value = doc.xref_get_key(xref, key)
            item["keys"][key] = {
                "type": kind,
                "value": value
            }
        except Exception as exc:
            item["keys"][key] = {"error": str(exc)}

    try:
        stream = doc.xref_stream(xref)
        item["stream"] = {
            "exists": stream is not None,
            "decoded_length": len(stream) if stream else 0,
            "decoded_text": (
                stream.decode("latin-1", errors="replace")
                if stream else None
            )
        }
    except Exception as exc:
        item["stream_error"] = str(exc)

    result["objects"][str(xref)] = item

output = Path(
    r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\processed_documents"
    r"\visual_intelligence\page_context\pdf_object_audit"
    r"\mask_form_inspection.json"
)

output.parent.mkdir(parents=True, exist_ok=True)

output.write_text(
    json.dumps(result, indent=2),
    encoding="utf-8"
)

doc.close()

print("MASK FORM INSPECTION COMPLETE")
print("Objects:", targets)
print("Output:", output)
