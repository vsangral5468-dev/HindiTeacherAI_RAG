import fitz
import json
from pathlib import Path

ROOT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
PDF = ROOT / "data" / "original_documents" / "9. Atomic Foundations of Matter.pdf"

OUT = ROOT / "data" / "processed_documents" / "visual_intelligence" / "page_context" / "pdf_object_audit"
OUT.mkdir(parents=True, exist_ok=True)

doc = fitz.open(PDF)

objects = [179, 321, 322, 323, 324, 335, 337, 338, 358, 360, 361, 370]

report = {}

for xref in objects:
    item = {
        "xref": xref,
        "object": doc.xref_object(xref, compressed=False)
    }

    try:
        stream = doc.xref_stream(xref)

        if stream is not None:
            item["stream_length"] = len(stream)
            item["stream_hex"] = stream.hex()
            item["stream_text"] = stream[:500].decode(
                "latin-1", errors="replace"
            )

    except Exception as exc:
        item["stream_error"] = str(exc)

    report[str(xref)] = item

path = OUT / "indexed_palette_inspection.json"

path.write_text(
    json.dumps(report, indent=2),
    encoding="utf-8"
)

print("INDEXED COLOUR-SPACE INSPECTION COMPLETE")
print("Output:", path)

for xref in [179, 321, 322, 323, 324, 337, 338]:
    print(f"\n--- XREF {xref} ---")
    print(report[str(xref)]["object"])

    if "stream_length" in report[str(xref)]:
        print("Decoded stream length:", report[str(xref)]["stream_length"])

doc.close()
