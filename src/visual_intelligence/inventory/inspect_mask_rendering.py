import fitz
import json
from pathlib import Path

pdf = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\original_documents\9. Atomic Foundations of Matter.pdf")
doc = fitz.open(pdf)

objects = [179, 181, 317, 316, 333, 356, 369, 319, 335, 358]
result = {}

for xref in objects:
    entry = {
        "object": doc.xref_object(xref, compressed=False),
        "stream": None
    }

    try:
        stream = doc.xref_stream(xref)
        if stream is not None:
            entry["stream"] = stream.decode("latin-1", errors="replace")
    except Exception as exc:
        entry["stream_error"] = str(exc)

    result[str(xref)] = entry

out = (
    pdf.parent.parent
    / "processed_documents"
    / "visual_intelligence"
    / "page_context"
    / "pdf_object_audit"
)
out.mkdir(parents=True, exist_ok=True)

output = out / "mask_rendering_inspection.json"
output.write_text(json.dumps(result, indent=2), encoding="utf-8")

for xref, entry in result.items():
    print(f"\n========== OBJECT {xref} ==========")
    print(entry["object"])

    if entry["stream"] is not None:
        print("--- DECODED STREAM ---")
        print(entry["stream"][:12000])

    if entry.get("stream_error"):
        print("STREAM ERROR:", entry["stream_error"])

print("\nOUTPUT:", output)
doc.close()
