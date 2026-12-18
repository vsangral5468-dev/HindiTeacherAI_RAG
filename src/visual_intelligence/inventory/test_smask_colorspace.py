"""Manual PDF soft-mask colour-space reconstruction diagnostic.

Run directly with Python. Importing during pytest collection is side-effect free.
"""

import hashlib
import json
from pathlib import Path

import fitz
from PIL import Image, ImageDraw

__test__ = False

PROJECT_ROOT = Path(__file__).resolve().parents[3]
PDF = PROJECT_ROOT / "data" / "original_documents" / "9. Atomic Foundations of Matter.pdf"
OUT = (
    PROJECT_ROOT / "data" / "processed_documents" / "visual_intelligence"
    / "page_context" / "smask_test" / "colorspace_test"
)
PAIRS = [(360, 358), (398, 396), (412, 410), (323, 319), (337, 335)]


def main() -> None:
    if not PDF.is_file():
        raise FileNotFoundError(f"Input PDF not found: {PDF}")
    OUT.mkdir(parents=True, exist_ok=True)

    doc = fitz.open(PDF)
    report = {"pairs": [], "source_pdf_modified": False}
    cards = []
    try:
        for base_xref, mask_xref in PAIRS:
            base = fitz.Pixmap(doc, base_xref)
            mask = fitz.Pixmap(doc, mask_xref)
            rgb = fitz.Pixmap(fitz.csRGB, base)
            base_image = Image.frombytes("RGB", (rgb.width, rgb.height), rgb.samples)
            mask_image = Image.frombytes("L", (mask.width, mask.height), mask.samples)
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
                f"XREF {base_xref}: {base.n} components -> RGB {rgb.n} components | "
                f"base {base.width}x{base.height} | mask {mask.width}x{mask.height}"
            )
    finally:
        doc.close()

    cell_w, cell_h = 280, 190
    columns = 3
    rows = (len(cards) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * cell_w, rows * cell_h), "white")
    draw = ImageDraw.Draw(sheet)

    for index, (label, source_image) in enumerate(cards):
        x = (index % columns) * cell_w
        y = (index // columns) * cell_h
        draw.text((x + 8, y + 8), label, fill="black")
        image = source_image.copy()
        image.thumbnail((cell_w - 20, cell_h - 40))
        sheet.paste(image, (x + (cell_w - image.width) // 2, y + 32))

    sheet_path = OUT / "colorspace_reconstruction.jpg"
    sheet.save(sheet_path, quality=95)
    report["contact_sheet"] = str(sheet_path)
    report_path = OUT / "colorspace_reconstruction_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\\nCOLOUR-SPACE TEST COMPLETE")
    print("Contact sheet:", sheet_path)
    print("Report:", report_path)
    print("Original PDF modified: NO")


if __name__ == "__main__":
    main()
