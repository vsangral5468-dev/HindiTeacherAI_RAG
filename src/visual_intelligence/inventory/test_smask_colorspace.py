import fitz
import json
from pathlib import Path
from PIL import Image, ImageDraw
import hashlib

ROOT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")
PDF = ROOT / "data" / "original_documents" / "9. Atomic Foundations of Matter.pdf"

OUT = (
    ROOT / "data" / "processed_documents" / "visual_intelligence"
    / "page_context" / "smask_test" / "colorspace_test"
)
OUT.mkdir(parents=True, exist_ok=True)

PAIRS = [
    (360, 358),
    (398, 396),
    (412, 410),
    (323, 319),
    (337, 335),
]

doc = fitz.open(PDF)
report = {"pairs": [], "source_pdf_modified": False}
cards = []

for base_xref, mask_xref in PAIRS:
    base = fitz.Pixmap(doc, base_xref)
    mask = fitz.Pixmap(doc, mask_xref)

    # Explicitly convert the PDF base image to RGB.
    rgb = fitz.Pixmap(fitz.csRGB, base)

    base_image = Image.frombytes(
        "RGB", (rgb.width, rgb.height), rgb.samples
    )

    mask_image = Image.frombytes(
        "L", (mask.width, mask.height), mask.samples
    )

    # Scale the grayscale soft mask to the base image dimensions.
    resized_mask = mask_image.resize(
        base_image.size, Image.Resampling.BILINEAR
    )

    reconstructed = base_image.convert("RGBA")
    reconstructed.putalpha(resized_mask)

    folder = OUT / f"xref_{base_xref}_smask_{mask_xref}"
    folder.mkdir(parents=True, exist_ok=True)

    rgb_path = folder / "base_converted_rgb.png"
    mask_path = folder / "mask_original.png"
    result_path = folder / "reconstructed_rgba.png"

    base_image.save(rgb_path)
    mask_image.save(mask_path)
    reconstructed.save(result_path)

    # White-background preview.
    preview = Image.new("RGBA", reconstructed.size, "white")
    preview.alpha_composite(reconstructed)
    preview = preview.convert("RGB")

    cards.extend([
        (f"Base {base_xref} converted RGB", base_image),
        (f"Mask {mask_xref} original", mask_image.convert("RGB")),
        (f"Reconstructed {base_xref}", preview),
    ])

    report["pairs"].append({
        "base_xref": base_xref,
        "mask_xref": mask_xref,
        "base_original_colorspace": str(base.colorspace),
        "base_original_components": base.n,
        "base_dimensions": [base.width, base.height],
        "converted_colorspace": str(rgb.colorspace),
        "converted_components": rgb.n,
        "mask_dimensions": [mask.width, mask.height],
        "output_dimensions": list(reconstructed.size),
        "rgb_sha256": hashlib.sha256(rgb_path.read_bytes()).hexdigest(),
        "result_sha256": hashlib.sha256(result_path.read_bytes()).hexdigest(),
        "rgb_path": str(rgb_path),
        "mask_path": str(mask_path),
        "result_path": str(result_path),
    })

    print(
        f"XREF {base_xref}: "
        f"{base.n} components -> RGB {rgb.n} components | "
        f"base {base.width}x{base.height} | "
        f"mask {mask.width}x{mask.height}"
    )

doc.close()

# Contact sheet
cell_w, cell_h = 280, 190
columns = 3
rows = (len(cards) + columns - 1) // columns

sheet = Image.new("RGB", (columns * cell_w, rows * cell_h), "white")
draw = ImageDraw.Draw(sheet)

for i, (label, image) in enumerate(cards):
    x = (i % columns) * cell_w
    y = (i // columns) * cell_h
    draw.text((x + 8, y + 8), label, fill="black")

    image = image.copy()
    image.thumbnail((cell_w - 20, cell_h - 40))
    sheet.paste(image, (x + (cell_w-image.width)//2, y + 32))

sheet_path = OUT / "colorspace_reconstruction.jpg"
sheet.save(sheet_path, quality=95)

report["contact_sheet"] = str(sheet_path)

report_path = OUT / "colorspace_reconstruction_report.json"
report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

print("\nCOLOUR-SPACE TEST COMPLETE")
print("Contact sheet:", sheet_path)
print("Report:", report_path)
print("Original PDF modified: NO")
