import fitz
import json
import re
from pathlib import Path

pdf = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG\data\original_documents\9. Atomic Foundations of Matter.pdf")
doc = fitz.open(pdf)

targets = [315, 332, 355, 368]
keys = ["S", "G", "BC", "TR", "Type", "CS", "I", "K"]
result = {}

def inspect_object(xref):
    data = {
        "xref": xref,
        "object": doc.xref_object(xref, compressed=False),
        "keys": {}
    }

    for key in keys:
        try:
            kind, value = doc.xref_get_key(xref, key)
            if kind != "null":
                data["keys"][key] = {"type": kind, "value": value}
        except Exception as exc:
            data["keys"][key] = {"error": str(exc)}

    return data

for xref in targets:
    mask = inspect_object(xref)
    result[str(xref)] = {"mask": mask, "group_form": None}

    g = mask["keys"].get("G", {})
    value = g.get("value", "")
    match = re.search(r"(\d+)\s+0\s+R", value)

    if match:
        group_xref = int(match.group(1))
        result[str(xref)]["group_form"] = inspect_object(group_xref)

out = (
    pdf.parent.parent
    / "processed_documents"
    / "visual_intelligence"
    / "page_context"
    / "pdf_object_audit"
)
out.mkdir(parents=True, exist_ok=True)

output = out / "soft_mask_inspection.json"
output.write_text(json.dumps(result, indent=2), encoding="utf-8")

for xref, data in result.items():
    print(f"\n========== SOFT MASK {xref} ==========")
    print(data["mask"]["object"])

    if data["group_form"]:
        print("\n--- REFERENCED FORM ---")
        print(data["group_form"]["object"])

print("\nOUTPUT:", output)
doc.close()
