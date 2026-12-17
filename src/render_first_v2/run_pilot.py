from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from common import (
    OUTPUT_ROOT,
    PROJECT_ROOT,
    SCHEMA_VERSION,
    atomic_write_bytes,
    atomic_write_json,
    image_output_is_reusable,
    load_pymupdf,
    load_registered_documents,
    relative_to_project,
    sha256_bytes,
    sha256_file,
    safe_document_folder_name,
    utc_now,
)

CHEMISTRY_ID = "DOC_CHEMISTRY_001"
ENGLISH_ID = "DOC_ENGLISH_001"
CHEMISTRY_TEST_PAGE = 12
DEFAULT_DPI = 300


def rect_area(bbox: list[float] | tuple[float, ...]) -> float:
    if len(bbox) < 4:
        return 0.0
    return max(0.0, float(bbox[2]) - float(bbox[0])) * max(
        0.0, float(bbox[3]) - float(bbox[1])
    )


def inspect_page(page: Any) -> dict[str, Any]:
    page_rect = page.rect
    page_area = max(1.0, float(page_rect.width * page_rect.height))
    text = page.get_text("text", sort=True) or ""
    text_dict = page.get_text("dict")
    text_blocks = [
        block for block in text_dict.get("blocks", [])
        if block.get("type") == 0 and any(
            span.get("text", "")
            for line in block.get("lines", [])
            for span in line.get("spans", [])
        )
    ]

    try:
        drawings = page.get_drawings()
    except Exception:
        drawings = []

    try:
        image_info = page.get_image_info(xrefs=True)
    except Exception:
        image_info = []

    useful_images = []
    total_image_area = 0.0
    for item in image_info:
        bbox = item.get("bbox")
        area = rect_area(bbox) if bbox else 0.0
        width = int(item.get("width") or 0)
        height = int(item.get("height") or 0)
        # Filter tiny glyph/marker-sized raster objects from visual-page ranking.
        if area >= 100.0 and width >= 12 and height >= 12:
            total_image_area += min(area, page_area)
            useful_images.append({
                "xref": int(item.get("xref") or 0),
                "bbox": [round(float(v), 3) for v in bbox],
                "width_px": width,
                "height_px": height,
                "colorspace": item.get("colorspace"),
                "has_mask": bool(item.get("has_mask", False)),
            })

    image_coverage = min(1.0, total_image_area / page_area)
    drawing_count = len(drawings)
    text_chars = len(text.strip())
    visual_score = (
        image_coverage * 100.0
        + min(drawing_count, 300) * 1.5
        + len(useful_images) * 6.0
    )

    return {
        "pdf_page_number": page.number + 1,
        "page_width_points": round(float(page_rect.width), 3),
        "page_height_points": round(float(page_rect.height), 3),
        "native_text_character_count": text_chars,
        "native_text_block_count": len(text_blocks),
        "drawing_count": drawing_count,
        "image_placement_count": len(image_info),
        "useful_image_placement_count": len(useful_images),
        "image_coverage_ratio_estimate": round(image_coverage, 5),
        "visual_score": round(visual_score, 3),
        "useful_image_placements": useful_images,
    }


def choose_sample_pages(pymupdf: Any, chemistry: dict, english: dict) -> tuple[list[dict], dict]:
    chemistry_path: Path = chemistry["pdf_path"]
    english_path: Path = english["pdf_path"]

    if not chemistry_path.is_file():
        raise FileNotFoundError(chemistry_path)
    if not english_path.is_file():
        raise FileNotFoundError(english_path)

    chem_hash = sha256_file(chemistry_path)
    english_hash = sha256_file(english_path)
    if chem_hash != chemistry["sha256"]:
        raise RuntimeError(
            f"Chemistry PDF hash differs from registry: {chemistry_path.name}. "
            "No outputs were written. Check whether the source PDF changed."
        )
    if english_hash != english["sha256"]:
        raise RuntimeError(
            f"English PDF hash differs from registry: {english_path.name}. "
            "No outputs were written. Check whether the source PDF changed."
        )

    chemistry_doc = pymupdf.open(chemistry_path)
    english_doc = pymupdf.open(english_path)
    try:
        if len(chemistry_doc) != int(chemistry["page_count"]):
            raise RuntimeError("Chemistry PDF page count differs from registry.")
        if len(english_doc) != int(english["page_count"]):
            raise RuntimeError("English PDF page count differs from registry.")
        if len(chemistry_doc) < CHEMISTRY_TEST_PAGE:
            raise RuntimeError("Chemistry PDF does not contain page 12.")

        english_profiles = [inspect_page(page) for page in english_doc]
        chemistry_profiles = [inspect_page(page) for page in chemistry_doc]

        # Choose the most visually complex English page based on actual page
        # objects, excluding tiny 5x5-style raster marks from the image score.
        visual_candidates = sorted(
            english_profiles,
            key=lambda row: (
                row["visual_score"],
                row["drawing_count"],
                row["native_text_character_count"],
            ),
            reverse=True,
        )
        visual_page = visual_candidates[0]

        # Choose a dense text page distinct from the two visual test pages.
        excluded = {CHEMISTRY_TEST_PAGE, visual_page["pdf_page_number"]}
        text_candidates = [
            (ENGLISH_ID, row) for row in english_profiles
            if row["pdf_page_number"] not in excluded
        ] + [
            (CHEMISTRY_ID, row) for row in chemistry_profiles
            if row["pdf_page_number"] != CHEMISTRY_TEST_PAGE
        ]
        text_document_id, text_page = max(
            text_candidates,
            key=lambda item: (
                item[1]["native_text_character_count"],
                item[1]["native_text_block_count"],
            ),
        )

        selected = [
            {
                "document_id": CHEMISTRY_ID,
                "pdf_page_number": CHEMISTRY_TEST_PAGE,
                "reason": "Known Chemistry page with the previously observed diagram/mask issue.",
                "profile": chemistry_profiles[CHEMISTRY_TEST_PAGE - 1],
            },
            {
                "document_id": ENGLISH_ID,
                "pdf_page_number": visual_page["pdf_page_number"],
                "reason": "English page ranked highest for non-trivial raster placements and vector drawings.",
                "profile": visual_page,
            },
        ]
        selected.append({
            "document_id": text_document_id,
            "pdf_page_number": text_page["pdf_page_number"],
            "reason": "Text-heavy page ranked by native text character count; distinct from the other selected page for that document.",
            "profile": text_page,
        })

        profiling = {
            "chemistry": {
                "filename": chemistry["filename"],
                "page_count": len(chemistry_doc),
                "pdf_sha256": chem_hash,
                "profiles": chemistry_profiles,
            },
            "english": {
                "filename": english["filename"],
                "page_count": len(english_doc),
                "pdf_sha256": english_hash,
                "profiles": english_profiles,
            },
        }
        return selected, profiling
    finally:
        chemistry_doc.close()
        english_doc.close()


def summarize_vector_drawings(page: Any) -> list[dict[str, Any]]:
    result = []
    try:
        drawings = page.get_drawings()
    except Exception:
        drawings = []

    for index, drawing in enumerate(drawings):
        bbox = drawing.get("rect")
        result.append({
            "drawing_index": index,
            "type": drawing.get("type"),
            "bbox": [round(float(v), 3) for v in bbox] if bbox else None,
            "stroke_color": drawing.get("color"),
            "fill_color": drawing.get("fill"),
            "stroke_width": drawing.get("width"),
            "item_count": len(drawing.get("items", [])),
        })
    return result


def extract_image_placement_metadata(page: Any) -> list[dict[str, Any]]:
    try:
        placements = page.get_image_info(xrefs=True)
    except Exception:
        placements = []

    result = []
    for index, item in enumerate(placements):
        bbox = item.get("bbox")
        result.append({
            "placement_index": index,
            "xref": int(item.get("xref") or 0),
            "bbox": [round(float(v), 3) for v in bbox] if bbox else None,
            "width_px": int(item.get("width") or 0),
            "height_px": int(item.get("height") or 0),
            "colorspace": item.get("colorspace"),
            "has_mask": bool(item.get("has_mask", False)),
        })
    return result


def render_one_page(
    pymupdf: Any,
    document: dict,
    page_number: int,
    reason: str,
    profile: dict,
    dpi: int,
    force: bool,
) -> dict:
    source_pdf: Path = document["pdf_path"]
    source_hash = document["sha256"]
    doc_folder = safe_document_folder_name(document["id"])
    doc_output = OUTPUT_ROOT / doc_folder
    pages_dir = doc_output / "pages"
    image_path = pages_dir / f"page_{page_number:04d}.png"
    metadata_path = pages_dir / f"page_{page_number:04d}.json"
    manifest_path = doc_output / "manifest.json"

    if not source_pdf.is_file():
        raise FileNotFoundError(source_pdf)
    if sha256_file(source_pdf) != source_hash:
        raise RuntimeError(
            f"Source PDF changed after page profiling: {source_pdf.name}. "
            "No render will be written for this page."
        )

    manifest = {"schema_version": SCHEMA_VERSION, "document_id": document["id"], "source_pdf_sha256": source_hash, "dpi": dpi, "pages": {}}
    if manifest_path.is_file():
        try:
            existing_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if (
                existing_manifest.get("source_pdf_sha256") == source_hash
                and existing_manifest.get("dpi") == dpi
                and isinstance(existing_manifest.get("pages"), dict)
            ):
                manifest = existing_manifest
        except (OSError, json.JSONDecodeError):
            pass

    if not force and image_output_is_reusable(
        image_path, metadata_path, source_hash, dpi
    ):
        page_meta = json.loads(metadata_path.read_text(encoding="utf-8"))
        if (
            page_meta.get("document_id") == document["id"]
            and page_meta.get("pdf_page_number") == page_number
        ):
            manifest["pages"][str(page_number)] = {
                "status": "completed",
                "image_path": relative_to_project(image_path),
                "metadata_path": relative_to_project(metadata_path),
                "image_sha256": page_meta["render"]["image_sha256"],
                "resumed": True,
            }
            atomic_write_json(manifest_path, manifest)
            print(f"SKIP existing verified render: {document['id']} page {page_number}")
            return manifest["pages"][str(page_number)]

    pdf = pymupdf.open(source_pdf)
    try:
        if len(pdf) != int(document["page_count"]):
            raise RuntimeError(
                f"Page count mismatch for {document['filename']}: "
                f"registry={document['page_count']} actual={len(pdf)}"
            )
        if page_number < 1 or page_number > len(pdf):
            raise ValueError(f"Page {page_number} is outside the PDF range.")

        page = pdf[page_number - 1]
        scale = dpi / 72.0
        pixmap = page.get_pixmap(
            matrix=pymupdf.Matrix(scale, scale),
            colorspace=pymupdf.csRGB,
            alpha=False,
            annots=True,
        )
        png_bytes = pixmap.tobytes("png")
        image_hash = sha256_bytes(png_bytes)
        atomic_write_bytes(image_path, png_bytes)

        text = page.get_text("text", sort=True) or ""
        text_dict = page.get_text("dict")
        text_blocks = [
            block for block in text_dict.get("blocks", [])
            if block.get("type") == 0 and any(
                span.get("text", "")
                for line in block.get("lines", [])
                for span in line.get("spans", [])
            )
        ]
        drawings = summarize_vector_drawings(page)
        image_placements = extract_image_placement_metadata(page)
        canonical_candidate = (
            PROJECT_ROOT / "data" / "processed_documents" / "canonical_pages"
            / doc_folder / f"page_{page_number:04d}.json"
        )
        native_candidate = (
            PROJECT_ROOT / "data" / "processed_documents" / "native_extraction"
            / doc_folder / f"page_{page_number:04d}.json"
        )

        page_meta = {
            "schema_version": SCHEMA_VERSION,
            "document_id": document["id"],
            "knowledge_base_id": document["knowledge_base_id"],
            "document_filename": document["filename"],
            "source_pdf_path": relative_to_project(source_pdf),
            "source_pdf_sha256": source_hash,
            "pdf_page_number": page_number,
            "page_index_zero_based": page_number - 1,
            "page_rect_points": [round(float(v), 4) for v in page.rect],
            "page_rotation": int(page.rotation),
            "render": {
                "renderer": "PyMuPDF",
                "dpi": dpi,
                "colorspace": "RGB",
                "alpha": False,
                "annotations_included": True,
                "image_path": relative_to_project(image_path),
                "image_width_px": int(pixmap.width),
                "image_height_px": int(pixmap.height),
                "image_sha256": image_hash,
            },
            "page_profile": profile,
            "selection_reason": reason,
            "native_text": {
                "extraction_method": "PyMuPDF page text layer; diagnostic only",
                "character_count": len(text.strip()),
                "text_block_count": len(text_blocks),
                "text_sha256": sha256_bytes(text.encode("utf-8")),
                "canonical_page_json": (
                    relative_to_project(canonical_candidate)
                    if canonical_candidate.is_file() else None
                ),
                "native_extraction_json": (
                    relative_to_project(native_candidate)
                    if native_candidate.is_file() else None
                ),
                "full_text_duplicated_here": False,
            },
            "visual_components": {
                "vector_drawing_count": len(drawings),
                "vector_drawings": drawings,
                "image_placement_count": len(image_placements),
                "image_placements": image_placements,
                "embedded_images_extracted": False,
                "visual_source_of_truth": "full-page-render",
            },
            "created_at": utc_now(),
        }
        atomic_write_json(metadata_path, page_meta)

        record = {
            "status": "completed",
            "image_path": relative_to_project(image_path),
            "metadata_path": relative_to_project(metadata_path),
            "image_sha256": image_hash,
            "image_width_px": int(pixmap.width),
            "image_height_px": int(pixmap.height),
            "resumed": False,
        }
        manifest["schema_version"] = SCHEMA_VERSION
        manifest["document_id"] = document["id"]
        manifest["document_filename"] = document["filename"]
        manifest["source_pdf_sha256"] = source_hash
        manifest["dpi"] = dpi
        manifest["updated_at"] = utc_now()
        manifest.setdefault("pages", {})[str(page_number)] = record
        atomic_write_json(manifest_path, manifest)

        print(
            f"RENDERED {document['id']} page {page_number}: "
            f"{pixmap.width}x{pixmap.height}px | "
            f"text_chars={len(text.strip())} | "
            f"drawings={len(drawings)} | image_placements={len(image_placements)}"
        )
        return record
    finally:
        pdf.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Pilot the render-first visual pipeline on representative English/Chemistry PDF pages."
    )
    parser.add_argument("--dpi", type=int, default=DEFAULT_DPI)
    parser.add_argument(
        "--force", action="store_true",
        help="Re-render selected pages even when verified outputs already exist."
    )
    parser.add_argument(
        "--plan-only", action="store_true",
        help="Profile PDFs and print selected pages without writing rendered outputs."
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.dpi < 150 or args.dpi > 600:
        raise ValueError("DPI must be between 150 and 600 for this pilot.")

    pymupdf = load_pymupdf()
    documents = load_registered_documents([CHEMISTRY_ID, ENGLISH_ID])
    selected, profiling = choose_sample_pages(
        pymupdf, documents[CHEMISTRY_ID], documents[ENGLISH_ID]
    )

    # The text-heavy selection is already included as the third selected-page
    # record. Derive the audit fields from that record rather than referring
    # to local variables that only exist inside choose_sample_pages().
    text_page_selection = next(
        (
            item for item in selected
            if item.get("reason", "").startswith("Text-heavy page ranked")
        ),
        None,
    )
    if text_page_selection is None:
        raise RuntimeError("The page selector did not return a text-heavy test page.")
    text_document_id = text_page_selection["document_id"]
    text_page = text_page_selection["profile"]

    print("=" * 76)
    print("HINDITEACHERAI_RAG — RENDER-FIRST V2 PILOT")
    print(f"Project: {PROJECT_ROOT}")
    print(f"Output:  {OUTPUT_ROOT}")
    print(f"DPI:     {args.dpi}")
    print("=" * 76)
    for item in selected:
        profile = item["profile"]
        print(
            f"{item['document_id']} | PDF page {item['pdf_page_number']} | "
            f"{item['reason']}"
        )
        print(
            f"  text={profile['native_text_character_count']} chars, "
            f"drawings={profile['drawing_count']}, "
            f"useful_images={profile['useful_image_placement_count']}, "
            f"visual_score={profile['visual_score']}"
        )

    if args.plan_only:
        print("\nPLAN ONLY: no files written and no database changes made.")
        return 0

    summary = {
        "schema_version": SCHEMA_VERSION,
        "run_started_at": utc_now(),
        "dpi": args.dpi,
        "project_root": str(PROJECT_ROOT),
        "output_root": str(OUTPUT_ROOT),
        "source_documents": {
            document_id: {
                "filename": documents[document_id]["filename"],
                "relative_path": relative_to_project(documents[document_id]["pdf_path"]),
                "sha256": documents[document_id]["sha256"],
                "page_count": int(documents[document_id]["page_count"]),
            }
            for document_id in [CHEMISTRY_ID, ENGLISH_ID]
        },
        "selected_pages": selected,
        "selection_audit": {
            "english_top_visual_candidates": sorted(
                profiling["english"]["profiles"],
                key=lambda row: row["visual_score"],
                reverse=True,
            )[:5],
            "text_heavy_page": {
                "document_id": text_document_id,
                "pdf_page_number": text_page["pdf_page_number"],
                "native_text_character_count": text_page["native_text_character_count"],
                "native_text_block_count": text_page["native_text_block_count"],
            },
            "chemistry_fixed_test_page": CHEMISTRY_TEST_PAGE,
        },
        "render_results": [],
        "database_modified": False,
        "original_pdfs_modified": False,
        "existing_extraction_outputs_modified": False,
    }

    failures = []
    for item in selected:
        document = documents[item["document_id"]]
        try:
            result = render_one_page(
                pymupdf=pymupdf,
                document=document,
                page_number=int(item["pdf_page_number"]),
                reason=item["reason"],
                profile=item["profile"],
                dpi=args.dpi,
                force=args.force,
            )
            summary["render_results"].append({
                "document_id": item["document_id"],
                "pdf_page_number": item["pdf_page_number"],
                **result,
            })
        except Exception as exc:
            failures.append({
                "document_id": item["document_id"],
                "pdf_page_number": item["pdf_page_number"],
                "error_type": type(exc).__name__,
                "error": str(exc),
            })
            print(
                f"FAILED {item['document_id']} page {item['pdf_page_number']}: "
                f"{type(exc).__name__}: {exc}",
                file=sys.stderr,
            )

    summary["failures"] = failures
    summary["run_finished_at"] = utc_now()
    summary["status"] = "completed" if not failures else "partial"
    run_dir = OUTPUT_ROOT / "pilot_runs"
    run_dir.mkdir(parents=True, exist_ok=True)
    run_file = run_dir / f"pilot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    atomic_write_json(run_file, summary)

    print("\n" + "=" * 76)
    print(f"PILOT STATUS: {summary['status'].upper()}")
    print(f"Successful outputs: {len(summary['render_results'])}")
    print(f"Failures:           {len(failures)}")
    print(f"Run report:         {run_file}")
    print("Database changes:   NONE")
    print("Original PDFs:      UNCHANGED")
    print("V1 outputs:         UNCHANGED")
    print("=" * 76)
    return 0 if not failures else 2


if __name__ == "__main__":
    raise SystemExit(main())
