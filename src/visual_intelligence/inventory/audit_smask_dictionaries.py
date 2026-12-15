import json
from pathlib import Path
import fitz

PROJECT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")

PDF = (
    PROJECT / "data" / "original_documents"
    / "9. Atomic Foundations of Matter.pdf"
)

OUTPUT = (
    PROJECT / "data" / "processed_documents"
    / "visual_intelligence" / "page_context"
    / "smask_test" / "smask_dictionary_audit.json"
)

PAIRS = [
    (360, 358),
    (398, 396),
    (412, 410),
    (323, 319),
    (337, 335),
]

KEYS = [
    "Width",
    "Height",
    "BitsPerComponent",
    "ColorSpace",
    "Filter",
    "Decode",
    "DecodeParms",
    "Matte",
    "Interpolate",
    "ImageMask",
    "SMask",
    "Type",
    "Subtype",
]

def inspect_xref(doc, xref):
    result = {
        "xref": xref,
        "object": doc.xref_object(xref, compressed=False),
        "keys": {},
    }

    for key in KEYS:
        try:
            kind, value = doc.xref_get_key(xref, key)
            if kind != "null":
                result["keys"][key] = {
                    "type": kind,
                    "value": value,
                }
        except Exception as exc:
            result["keys"][key] = {"error": str(exc)}

    return result


def main():
    doc = fitz.open(PDF)
    results = []

    for base_xref, mask_xref in PAIRS:
        base = fitz.Pixmap(doc, base_xref)
        mask = fitz.Pixmap(doc, mask_xref)

        record = {
            "base": inspect_xref(doc, base_xref),
            "soft_mask": inspect_xref(doc, mask_xref),
            "decoded_dimensions": {
                "base": [base.width, base.height],
                "mask": [mask.width, mask.height],
            },
            "base_components": base.n,
            "mask_components": mask.n,
        }

        results.append(record)

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(
        json.dumps(results, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n========== SOFT MASK DICTIONARY AUDIT ==========")

    for item in results:
        print("\nBASE XREF:", item["base"]["xref"])
        print("MASK XREF:", item["soft_mask"]["xref"])
        print("Dimensions:", item["decoded_dimensions"])

        print("BASE DICTIONARY:")
        print(item["base"]["object"])

        print("MASK DICTIONARY:")
        print(item["soft_mask"]["object"])

    print("\nReport:", OUTPUT)
    print("\nDICTIONARY AUDIT COMPLETE")

    doc.close()


if __name__ == "__main__":
    main()
