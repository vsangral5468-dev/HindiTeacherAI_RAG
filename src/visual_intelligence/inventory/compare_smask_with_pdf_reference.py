import fitz
import json
from pathlib import Path
from PIL import Image, ImageDraw
import hashlib

ROOT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")

PDF = ROOT / "data" / "original_documents" / "9. Atomic Foundations of Matter.pdf"

TEST_DIR = (
    ROOT / "data" / "processed_documents" / "visual_intelligence"
    / "page_context" / "smask_test"
)

OUT = TEST_DIR / "pdf_reference_comparison"
OUT.mkdir(parents=True, exist_ok=True)

PAGE_INDEX = 11  # PDF page 12
XREF_PAIRS = [
    (360, 358),
    (398, 396),
    (412, 410),
    (323, 319),
    (337, 335),
]

METHODS = ["nearest", "bilinear", "bicubic", "lanczos"]

CELL_W = 300
CELL_H = 270
SCALE = 4

doc = fitz.open(PDF)
page = doc[PAGE_INDEX]

report = {
    "source_pdf": str(PDF),
    "pdf_page_number": 12,
    "render_scale": SCALE,
    "source_pdf_modified": False,
    "results": []
}

cards = []

def fit_image(img, max_w, max_h):
    img = img.copy()
    img.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
    return img

for base_xref, mask_xref in XREF_PAIRS:
    pair_dir = TEST_DIR / f"xref_{base_xref}_smask_{mask_xref}"
    candidate_dir = OUT / f"xref_{base_xref}"
    candidate_dir.mkdir(parents=True, exist_ok=True)

    placements = page.get_image_rects(base_xref, transform=True)

    pair_result = {
        "base_xref": base_xref,
        "mask_xref": mask_xref,
        "placement_count": len(placements),
        "placements": []
    }

    if not placements:
        pair_result["status"] = "no_page_placement_found"
        report["results"].append(pair_result)
        continue

    for placement_index, item in enumerate(placements):
        rect, transform = item

        # Render the exact image placement from the original PDF.
        pix = page.get_pixmap(
            matrix=fitz.Matrix(SCALE, SCALE),
            clip=rect,
            alpha=False
        )

        reference = Image.frombytes(
            "RGB",
            [pix.width, pix.height],
            pix.samples
        )

        reference_path = candidate_dir / f"pdf_reference_{placement_index}.png"
        reference.save(reference_path)

        placement_result = {
            "placement_index": placement_index,
            "rect": list(rect),
            "transform": list(transform),
            "reference_path": str(reference_path),
            "reference_dimensions": list(reference.size),
            "candidates": []
        }

        # First card: actual PDF rendering.
        cards.append((
            f"XREF {base_xref} | PDF reference | placement {placement_index}",
            reference
        ))

        for method in METHODS:
            candidate_path = (
                pair_dir / f"candidate_{method}.png"
            )

            if not candidate_path.exists():
                placement_result["candidates"].append({
                    "method": method,
                    "status": "candidate_file_missing"
                })
                continue

            candidate = Image.open(candidate_path).convert("RGBA")

            # Composite transparency over white for fair visual comparison.
            white = Image.new("RGBA", candidate.size, "white")
            white.alpha_composite(candidate)
            candidate_rgb = white.convert("RGB")

            placement_result["candidates"].append({
                "method": method,
                "status": "available",
                "path": str(candidate_path),
                "sha256": hashlib.sha256(
                    candidate_path.read_bytes()
                ).hexdigest(),
                "dimensions": list(candidate.size)
            })

            cards.append((
                f"XREF {base_xref} | {method} | placement {placement_index}",
                candidate_rgb
            ))

        pair_result["placements"].append(placement_result)

    pair_result["status"] = "reference_rendered"
    report["results"].append(pair_result)

doc.close()

# Create comparison contact sheet.
columns = 3
rows = (len(cards) + columns - 1) // columns

sheet = Image.new(
    "RGB",
    (columns * CELL_W, rows * CELL_H),
    "white"
)

draw = ImageDraw.Draw(sheet)

for index, (label, img) in enumerate(cards):
    x = (index % columns) * CELL_W
    y = (index // columns) * CELL_H

    draw.text((x + 8, y + 8), label, fill="black")

    preview = fit_image(img, CELL_W - 20, CELL_H - 55)

    px = x + (CELL_W - preview.width) // 2
    py = y + 35 + (CELL_H - 45 - preview.height) // 2

    sheet.paste(preview, (px, py))

sheet_path = OUT / "pdf_reference_comparison.jpg"
sheet.save(sheet_path, quality=95)

report["contact_sheet"] = str(sheet_path)

report_path = OUT / "pdf_reference_comparison_report.json"
report_path.write_text(
    json.dumps(report, indent=2),
    encoding="utf-8"
)

print("=" * 55)
print("PDF REFERENCE COMPARISON COMPLETE")
print("=" * 55)
print("Page: 12")
print("Pairs tested:", len(XREF_PAIRS))
print("Placements found:", sum(
    r.get("placement_count", 0) for r in report["results"]
))
print("Contact sheet:", sheet_path)
print("Report:", report_path)
print("Original PDF modified: NO")
