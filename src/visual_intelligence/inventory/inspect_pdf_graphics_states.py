import fitz
import json
from pathlib import Path

pdf = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\original_documents\9. Atomic Foundations of Matter.pdf")

doc = fitz.open(pdf)

targets = [314, 331, 354, 367]
result = {}

for xref in targets:
    result[str(xref)] = {
        "object": doc.xref_object(xref, compressed=False)
    }

    for key in ["ca", "CA", "BM", "SMask", "AIS", "OP", "op", "OPM"]:
        try:
            kind, value = doc.xref_get_key(xref, key)
            if kind != "null":
                result[str(xref)][key] = {
                    "type": kind,
                    "value": value
                }
        except Exception as exc:
            result[str(xref)][key] = {"error": str(exc)}

out = pdf.parent.parent / "processed_documents" / "visual_intelligence" / "page_context" / "pdf_object_audit"
out.mkdir(parents=True, exist_ok=True)

path = out / "graphics_state_inspection.json"
path.write_text(json.dumps(result, indent=2), encoding="utf-8")

for xref, data in result.items():
    print(f"\n--- GRAPHICS STATE {xref} ---")
    print(data["object"])

print("\nOUTPUT:", path)

doc.close()
