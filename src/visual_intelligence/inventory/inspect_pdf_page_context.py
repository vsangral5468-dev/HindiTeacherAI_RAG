import json
from pathlib import Path
import fitz

PROJECT = Path(r"E:\AI_Workspace\Projects\HindiTeacherAI_RAG")

PDF_ROOT = PROJECT / "data" / "original_documents"
OUTPUT = (
    PROJECT / "data" / "processed_documents"
    / "visual_intelligence" / "page_context"
)

TARGETS = [
    {
        "document_id": "DOC_BIOLOGY_001",
        "filename": "2. Cell - The Building Block of Life.pdf",
        "pages": [2, 19, 20],
    },
    {
        "document_id": "DOC_CHEMISTRY_001",
        "filename": "9. Atomic Foundations of Matter.pdf",
        "pages": [12, 22],
    },
]

def rect_to_list(rect):
    return [round(float(v), 3) for v in rect]

def matrix_to_list(matrix):
    return [round(float(v), 6) for v in matrix]

def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)

    report = {
        "inspection_version": "1.0",
        "documents": [],
        "errors": [],
        "important_note": (
            "PDF page numbers in this report are 1-based. "
            "Image objects, placements and vector drawings are "
            "recorded separately."
        ),
    }

    for target in TARGETS:
        pdf_path = PDF_ROOT / target["filename"]

        if not pdf_path.exists():
            report["errors"].append({
                "document_id": target["document_id"],
                "error": "PDF file not found",
                "path": str(pdf_path),
            })
            print("[MISSING]", pdf_path)
            continue

        document_result = {
            "document_id": target["document_id"],
            "source_pdf": str(pdf_path),
            "pages": [],
        }

        doc = fitz.open(pdf_path)

        for page_number in target["pages"]:
            if page_number < 1 or page_number > len(doc):
                report["errors"].append({
                    "document_id": target["document_id"],
                    "page": page_number,
                    "error": "Page number outside PDF range",
                })
                continue

            page = doc[page_number - 1]

            page_result = {
                "pdf_page_number": page_number,
                "page_width": round(page.rect.width, 3),
                "page_height": round(page.rect.height, 3),
                "embedded_image_objects": [],
                "vector_drawings": [],
                "text_blocks": [],
            }

            # Record text blocks for page context.
            for block in page.get_text("dict")["blocks"]:
                if block.get("type") == 0:
                    text = "".join(
                        span.get("text", "")
                        for line in block.get("lines", [])
                        for span in line.get("spans", [])
                    ).strip()

                    if text:
                        page_result["text_blocks"].append({
                            "bbox": rect_to_list(block["bbox"]),
                            "text": text,
                        })

            # Record embedded image objects and their actual placements.
            image_records = page.get_images(full=True)

            for image_info in image_records:
                xref = image_info[0]
                smask = image_info[1] if len(image_info) > 1 else 0

                extracted_info = doc.extract_image(xref)

                placements = page.get_image_rects(
                    xref, transform=True
                )

                image_result = {
                    "xref": xref,
                    "soft_mask_xref": smask,
                    "extracted_width": extracted_info.get("width"),
                    "extracted_height": extracted_info.get("height"),
                    "extracted_extension": extracted_info.get("ext"),
                    "colorspace": image_info[5] if len(image_info) > 5 else None,
                    "bits_per_component": image_info[4] if len(image_info) > 4 else None,
                    "resource_name": image_info[7] if len(image_info) > 7 else None,
                    "placement_count": len(placements),
                    "placements": [],
                }

                for rect, transform in placements:
                    image_result["placements"].append({
                        "rect": rect_to_list(rect),
                        "transform": matrix_to_list(transform),
                        "width_on_page": round(rect.width, 3),
                        "height_on_page": round(rect.height, 3),
                    })

                page_result["embedded_image_objects"].append(
                    image_result
                )

            # Record vector drawings separately from image objects.
            for drawing_index, drawing in enumerate(page.get_drawings()):
                page_result["vector_drawings"].append({
                    "drawing_index": drawing_index,
                    "type": drawing.get("type"),
                    "rect": rect_to_list(drawing["rect"])
                    if drawing.get("rect") else None,
                    "items_count": len(drawing.get("items", [])),
                    "fill": drawing.get("fill"),
                    "color": drawing.get("color"),
                    "width": drawing.get("width"),
                })

            # Render original page for human inspection.
            pix = page.get_pixmap(
                matrix=fitz.Matrix(1.5, 1.5),
                colorspace=fitz.csRGB,
                alpha=False,
            )

            render_path = (
                OUTPUT /
                f"{target['document_id']}_page_{page_number:04d}.png"
            )
            pix.save(render_path)

            page_result["rendered_page_path"] = str(render_path)
            page_result["image_object_count"] = len(
                page_result["embedded_image_objects"]
            )
            page_result["vector_drawing_count"] = len(
                page_result["vector_drawings"]
            )
            page_result["text_block_count"] = len(
                page_result["text_blocks"]
            )

            document_result["pages"].append(page_result)

            print(
                f"[OK] {target['document_id']} | "
                f"Page {page_number} | "
                f"Images: {page_result['image_object_count']} | "
                f"Drawings: {page_result['vector_drawing_count']} | "
                f"Text blocks: {page_result['text_block_count']}"
            )

        doc.close()
        report["documents"].append(document_result)

    report_path = OUTPUT / "pdf_page_context_report.json"

    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n========== PDF PAGE CONTEXT INSPECTION ==========")
    print("Documents inspected:", len(report["documents"]))
    print(
        "Pages inspected:",
        sum(len(d["pages"]) for d in report["documents"])
    )
    print("Errors:", len(report["errors"]))
    print("Output folder:", OUTPUT)
    print("Report:", report_path)
    print("\nINSPECTION COMPLETE")


if __name__ == "__main__":
    main()
