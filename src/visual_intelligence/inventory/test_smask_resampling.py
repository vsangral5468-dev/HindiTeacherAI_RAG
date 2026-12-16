from pathlib import Path
import json
import hashlib

import fitz
from PIL import Image

PROJECT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")

PDF = (
    PROJECT / "data" / "original_documents"
    / "9. Atomic Foundations of Matter.pdf"
)

OUTPUT = (
    PROJECT / "data" / "processed_documents"
    / "visual_intelligence" / "page_context" / "smask_test"
)

PAIRS = [
    (360, 358),
    (398, 396),
    (412, 410),
    (323, 319),
    (337, 335),
]

RESAMPLERS = {
    "nearest": Image.Resampling.NEAREST,
    "bilinear": Image.Resampling.BILINEAR,
    "bicubic": Image.Resampling.BICUBIC,
    "lanczos": Image.Resampling.LANCZOS,
}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)

    doc = fitz.open(PDF)
    page = doc[11]

    page_pairs = {
        (info[0], info[1])
        for info in page.get_images(full=True)
    }

    report = []
    contact_items = []

    for base_xref, mask_xref in PAIRS:
        name = f"xref_{base_xref}_smask_{mask_xref}"
        folder = OUTPUT / name
        folder.mkdir(parents=True, exist_ok=True)

        record = {
            "base_xref": base_xref,
            "mask_xref": mask_xref,
            "status": "failed",
            "candidates": [],
        }

        try:
            if (base_xref, mask_xref) not in page_pairs:
                raise ValueError("Pair not found on PDF page 12")

            base_pix = fitz.Pixmap(doc, base_xref)
            mask_pix = fitz.Pixmap(doc, mask_xref)

            # Convert the base image into RGB before applying alpha.
            rgb_pix = fitz.Pixmap(fitz.csRGB, base_pix)
            base_image = Image.frombytes(
                "RGB",
                (rgb_pix.width, rgb_pix.height),
                rgb_pix.samples,
            )

            # The soft mask is a grayscale opacity image.
            mask_image = Image.frombytes(
                "L",
                (mask_pix.width, mask_pix.height),
                mask_pix.samples,
            )

            base_path = folder / "base_rgb.png"
            mask_path = folder / "original_mask.png"

            base_image.save(base_path)
            mask_image.save(mask_path)

            record["base_dimensions"] = list(base_image.size)
            record["mask_dimensions"] = list(mask_image.size)
            record["base_sha256"] = sha256(base_path)
            record["mask_sha256"] = sha256(mask_path)

            for method, resampler in RESAMPLERS.items():
                resized_mask = mask_image.resize(
                    base_image.size,
                    resample=resampler,
                )

                composite = base_image.copy().convert("RGBA")
                composite.putalpha(resized_mask)

                candidate_path = folder / f"candidate_{method}.png"
                composite.save(candidate_path)

                record["candidates"].append({
                    "method": method,
                    "path": str(candidate_path),
                    "sha256": sha256(candidate_path),
                })

                contact_items.append({
                    "label": f"{name} | {method}",
                    "path": candidate_path,
                })

            record["status"] = "success"

            print(
                f"[SUCCESS] {name} | "
                f"Base={base_image.size} | "
                f"Mask={mask_image.size} | "
                f"Candidates=4"
            )

        except Exception as exc:
            record["error"] = str(exc)
            print(f"[FAILED] {name}: {exc}")

        report.append(record)

    # Build a contact sheet of the reconstructed candidates.
    if contact_items:
        from PIL import ImageDraw
        import math

        width, height = 300, 220
        label_height = 45
        columns = 3
        rows = math.ceil(len(contact_items) / columns)

        sheet = Image.new(
            "RGB",
            (columns * width, rows * (height + label_height)),
            "white",
        )
        draw = ImageDraw.Draw(sheet)

        for index, item in enumerate(contact_items):
            x = (index % columns) * width
            y = (index // columns) * (height + label_height)

            with Image.open(item["path"]) as image:
                image = image.convert("RGBA")
                image.thumbnail((width - 20, height - 20))

                # White background for visual comparison.
                background = Image.new("RGBA", image.size, "white")
                background.alpha_composite(image)
                sheet.paste(background.convert("RGB"), (x + 10, y + 10))

            draw.text((x + 8, y + height), item["label"], fill="black")

        contact_path = OUTPUT / "mask_resampling_candidates.jpg"
        sheet.save(contact_path, quality=94)
    else:
        contact_path = None

    summary = {
        "source_pdf": str(PDF),
        "pdf_page_number": 12,
        "method": "Pillow mask resampling experiment",
        "pairs_tested": len(PAIRS),
        "successful_pairs": sum(
            r["status"] == "success" for r in report
        ),
        "failed_pairs": sum(
            r["status"] == "failed" for r in report
        ),
        "results": report,
        "contact_sheet": str(contact_path) if contact_path else None,
        "source_pdf_modified": False,
    }

    report_path = OUTPUT / "mask_resampling_report.json"
    report_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    doc.close()

    print("\n========== RESAMPLING TEST ==========")
    print("Pairs:", summary["pairs_tested"])
    print("Successful:", summary["successful_pairs"])
    print("Failed:", summary["failed_pairs"])
    print("Contact sheet:", contact_path)
    print("Report:", report_path)
    print("\nTEST COMPLETE")


if __name__ == "__main__":
    main()
