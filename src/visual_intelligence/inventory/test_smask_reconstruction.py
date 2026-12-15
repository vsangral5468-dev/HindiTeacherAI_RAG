import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import fitz
from PIL import Image, ImageDraw

PROJECT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")

PDF_PATH = (
    PROJECT / "data" / "original_documents"
    / "9. Atomic Foundations of Matter.pdf"
)

OUTPUT = (
    PROJECT / "data" / "processed_documents"
    / "visual_intelligence" / "page_context" / "smask_test"
)

# Unique base-image / soft-mask pairs identified on Chemistry PDF page 12.
PAIRS = [
    (360, 358),
    (398, 396),
    (412, 410),
    (323, 319),
    (337, 335),
]


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def pixmap_to_rgb(pix):
    if pix.colorspace is None:
        return pix

    if pix.colorspace.n == 3 and not pix.alpha:
        return pix

    return fitz.Pixmap(fitz.csRGB, pix)


def save_pixmap(pix, path):
    converted = pixmap_to_rgb(pix)
    converted.save(str(path))
    return converted


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)

    if not PDF_PATH.exists():
        raise FileNotFoundError(f"Original PDF not found: {PDF_PATH}")

    doc = fitz.open(PDF_PATH)

    if len(doc) < 12:
        raise ValueError("PDF does not contain page 12.")

    page = doc[11]

    # Confirm that each base XREF and soft-mask XREF belong to page 12.
    page_pairs = {}
    for info in page.get_images(full=True):
        xref = info[0]
        smask = info[1] if len(info) > 1 else 0
        page_pairs[(xref, smask)] = info

    results = []
    contact_items = []

    print("\n========== SOFT MASK RECONSTRUCTION ==========")

    for base_xref, mask_xref in PAIRS:
        pair_name = f"xref_{base_xref}_smask_{mask_xref}"
        pair_dir = OUTPUT / pair_name
        pair_dir.mkdir(parents=True, exist_ok=True)

        result = {
            "base_xref": base_xref,
            "soft_mask_xref": mask_xref,
            "pair_name": pair_name,
            "page_12_reference_confirmed": (
                (base_xref, mask_xref) in page_pairs
            ),
            "status": "pending",
        }

        try:
            if (base_xref, mask_xref) not in page_pairs:
                raise ValueError(
                    "Pair was not found in page 12 image references."
                )

            base = fitz.Pixmap(doc, base_xref)
            mask = fitz.Pixmap(doc, mask_xref)

            result["base_dimensions"] = [base.width, base.height]
            result["mask_dimensions"] = [mask.width, mask.height]
            result["base_components"] = base.n
            result["mask_components"] = mask.n
            result["base_alpha"] = bool(base.alpha)
            result["mask_alpha"] = bool(mask.alpha)

            base_path = pair_dir / "base_image.png"
            mask_path = pair_dir / "soft_mask.png"
            composite_path = pair_dir / "reconstructed.png"

            base_saved = save_pixmap(base, base_path)
            mask_saved = save_pixmap(mask, mask_path)

            result["base_file"] = str(base_path)
            result["mask_file"] = str(mask_path)

            result["base_sha256"] = sha256_file(base_path)
            result["mask_sha256"] = sha256_file(mask_path)

            if base.width != mask.width or base.height != mask.height:
                raise ValueError(
                    "Base and mask dimensions do not match. "
                    "Composite not generated."
                )

            # PyMuPDF combines the base image and its soft mask.
            composite = fitz.Pixmap(base, mask)
            composite_saved = save_pixmap(composite, composite_path)

            result["composite_dimensions"] = [
                composite.width, composite.height
            ]
            result["composite_components"] = composite.n
            result["composite_alpha"] = bool(composite.alpha)
            result["composite_file"] = str(composite_path)
            result["composite_sha256"] = sha256_file(composite_path)
            result["status"] = "success"

            contact_items.append({
                "label": pair_name + " | BASE",
                "path": base_path,
            })
            contact_items.append({
                "label": pair_name + " | MASK",
                "path": mask_path,
            })
            contact_items.append({
                "label": pair_name + " | RECONSTRUCTED",
                "path": composite_path,
            })

            print(
                f"[SUCCESS] {pair_name} | "
                f"Dimensions: {base.width}x{base.height}"
            )

        except Exception as exc:
            result["status"] = "failed"
            result["error"] = str(exc)
            print(f"[FAILED] {pair_name}: {exc}")

        results.append(result)

    # Build a visual comparison sheet.
    if contact_items:
        thumb_w = 300
        thumb_h = 230
        label_h = 45
        columns = 3
        rows = (len(contact_items) + columns - 1) // columns

        sheet = Image.new(
            "RGB",
            (columns * thumb_w, rows * (thumb_h + label_h)),
            "white",
        )
        draw = ImageDraw.Draw(sheet)

        for index, item in enumerate(contact_items):
            x = (index % columns) * thumb_w
            y = (index // columns) * (thumb_h + label_h)

            with Image.open(item["path"]) as source:
                image = source.convert("RGB")
                image.thumbnail((thumb_w - 20, thumb_h - 20))

            px = x + (thumb_w - image.width) // 2
            py = y + (thumb_h - image.height) // 2

            sheet.paste(image, (px, py))
            draw.text(
                (x + 8, y + thumb_h),
                item["label"],
                fill="black",
            )

        contact_path = OUTPUT / "smask_reconstruction_contact_sheet.jpg"
        sheet.save(contact_path, quality=94)
    else:
        contact_path = None

    report = {
        "test_version": "1.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_pdf": str(PDF_PATH),
        "pdf_page_number": 12,
        "method": "PyMuPDF Pixmap(base, soft_mask)",
        "pairs_tested": len(PAIRS),
        "successful_pairs": sum(
            r["status"] == "success" for r in results
        ),
        "failed_pairs": sum(
            r["status"] == "failed" for r in results
        ),
        "results": results,
        "contact_sheet": str(contact_path) if contact_path else None,
        "source_files_modified": False,
    }

    report_path = OUTPUT / "smask_reconstruction_report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    doc.close()

    print("\n========== TEST SUMMARY ==========")
    print("Pairs tested:", report["pairs_tested"])
    print("Successful:", report["successful_pairs"])
    print("Failed:", report["failed_pairs"])
    print("Output folder:", OUTPUT)
    print("Contact sheet:", contact_path)
    print("Report:", report_path)
    print("\nSOFT-MASK TEST COMPLETE")


if __name__ == "__main__":
    main()
