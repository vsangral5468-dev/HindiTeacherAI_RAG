from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from common import (
    OUTPUT_ROOT,
    PROJECT_ROOT,
    atomic_write_json,
    load_pymupdf,
    load_registered_documents,
    relative_to_project,
    sha256_bytes,
    sha256_file,
    safe_document_folder_name,
    utc_now,
)

ALGORITHM_VERSION = "visual-region-analysis-v1.0"
CHEMISTRY_ID = "DOC_CHEMISTRY_001"
ENGLISH_ID = "DOC_ENGLISH_001"
DOCUMENTS = {"all": [CHEMISTRY_ID, ENGLISH_ID], "chemistry": [CHEMISTRY_ID], "english": [ENGLISH_ID]}
PILOT_PAGES = {CHEMISTRY_ID: [12, 4], ENGLISH_ID: [21]}
REGION_SCHEMA_VERSION = "visual-regions-v1.0"
MAX_TEXT_CHARS_PER_REGION = 6000
NEAR_TEXT_PADDING_POINTS = 24.0


def rect_area(box: list[float]) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def intersection_area(a: list[float], b: list[float]) -> float:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    return max(0.0, x1 - x0) * max(0.0, y1 - y0)


def box_iou(a: list[float], b: list[float]) -> float:
    inter = intersection_area(a, b)
    denom = rect_area(a) + rect_area(b) - inter
    return inter / denom if denom > 0 else 0.0


def box_gap(a: list[float], b: list[float]) -> tuple[float, float]:
    dx = max(0.0, a[0] - b[2], b[0] - a[2])
    dy = max(0.0, a[1] - b[3], b[1] - a[3])
    return dx, dy


def _safe_rect(raw: Any) -> list[float] | None:
    try:
        if hasattr(raw, "x0"):
            values = [raw.x0, raw.y0, raw.x1, raw.y1]
        else:
            values = list(raw)
        if len(values) < 4:
            return None
        box = [float(values[i]) for i in range(4)]
        if not all(math.isfinite(v) for v in box):
            return None
        x0, x1 = sorted((box[0], box[2]))
        y0, y1 = sorted((box[1], box[3]))
        if x1 <= x0 or y1 <= y0:
            return None
        return [x0, y0, x1, y1]
    except (TypeError, ValueError, AttributeError):
        return None


def extract_native_text_blocks(page: Any) -> list[dict[str, Any]]:
    """Extract selectable PDF text with layout boxes; this is not OCR."""
    try:
        source = page.get_text("dict", sort=True)
    except Exception:
        return []
    blocks: list[dict[str, Any]] = []
    for block_index, block in enumerate(source.get("blocks", [])):
        if block.get("type") != 0:
            continue
        line_texts: list[str] = []
        font_names: Counter[str] = Counter()
        font_sizes: list[float] = []
        span_count = 0
        for line in block.get("lines", []):
            pieces = []
            for span in line.get("spans", []):
                text = str(span.get("text") or "")
                if text:
                    pieces.append(text)
                span_count += 1
                if span.get("font"):
                    font_names[str(span["font"])] += 1
                try:
                    if span.get("size") is not None:
                        font_sizes.append(float(span["size"]))
                except (TypeError, ValueError):
                    pass
            line_text = "".join(pieces).strip()
            if line_text:
                line_texts.append(line_text)
        value = "\n".join(line_texts).strip()
        bbox = _safe_rect(block.get("bbox"))
        if not value or not bbox:
            continue
        blocks.append({
            "block_index": block_index,
            "bbox_points": [round(v, 3) for v in bbox],
            "text": value,
            "character_count": len(value),
            "line_count": len(line_texts),
            "span_count": span_count,
            "font_names": [name for name, _ in font_names.most_common(3)],
            "mean_font_size_points": round(sum(font_sizes) / len(font_sizes), 2) if font_sizes else None,
        })
    return blocks


def associate_text(region_bbox: list[float], blocks: list[dict[str, Any]]) -> dict[str, Any]:
    inside: list[dict[str, Any]] = []
    nearby: list[dict[str, Any]] = []
    for block in blocks:
        bbox = block["bbox_points"]
        area = rect_area(bbox)
        overlap = intersection_area(region_bbox, bbox)
        overlap_ratio = overlap / area if area > 0 else 0.0
        center_x = (bbox[0] + bbox[2]) / 2
        center_y = (bbox[1] + bbox[3]) / 2
        center_inside = region_bbox[0] <= center_x <= region_bbox[2] and region_bbox[1] <= center_y <= region_bbox[3]
        dx, dy = box_gap(region_bbox, bbox)
        row = {
            **block,
            "overlap_area_points2": round(overlap, 3),
            "text_block_overlap_ratio": round(overlap_ratio, 4),
            "distance_x_points": round(dx, 3),
            "distance_y_points": round(dy, 3),
        }
        if overlap_ratio >= 0.10 or center_inside:
            row["relationship"] = "inside_or_overlapping"
            inside.append(row)
        elif dx <= NEAR_TEXT_PADDING_POINTS and dy <= NEAR_TEXT_PADDING_POINTS:
            row["relationship"] = "nearby_context"
            nearby.append(row)
    inside.sort(key=lambda r: (r["bbox_points"][1], r["bbox_points"][0]))
    nearby.sort(key=lambda r: (r["distance_x_points"] + r["distance_y_points"], r["bbox_points"][1], r["bbox_points"][0]))
    return {"inside_or_overlapping": inside, "nearby_context": nearby}


def find_table_boxes(page: Any) -> tuple[list[list[float]], str]:
    """Use PyMuPDF table detection when available; absence is reported, not fatal."""
    finder = getattr(page, "find_tables", None)
    if not callable(finder):
        return [], "unsupported_by_installed_pymupdf"
    try:
        found = finder()
        tables = getattr(found, "tables", []) or []
        boxes = []
        for table in tables:
            bbox = _safe_rect(getattr(table, "bbox", None))
            if bbox:
                boxes.append([round(v, 3) for v in bbox])
        return boxes, "available"
    except Exception as exc:
        return [], f"error:{type(exc).__name__}:{str(exc)[:180]}"


def summarize_primitives(region_meta: dict[str, Any]) -> dict[str, Any]:
    primitives = region_meta.get("primitives", [])
    kind_counts = Counter(str(item.get("kind", "unknown")) for item in primitives)
    drawing_types = Counter(str(item.get("drawing_type", "unknown")) for item in primitives if item.get("kind") == "vector_drawing")
    masked_images = sum(1 for item in primitives if item.get("kind") == "image_placement" and item.get("has_mask"))
    return {
        "primitive_count_recorded": len(primitives),
        "primitive_kind_counts": dict(kind_counts),
        "vector_drawing_type_counts": dict(drawing_types),
        "vector_drawing_count": kind_counts.get("vector_drawing", 0),
        "image_placement_count": kind_counts.get("image_placement", 0),
        "masked_image_placement_count": masked_images,
        "image_xrefs": sorted({int(item.get("xref", 0)) for item in primitives if item.get("kind") == "image_placement" and int(item.get("xref", 0) or 0) > 0}),
    }


def classify_region(
    region_meta: dict[str, Any],
    text_links: dict[str, list[dict[str, Any]]],
    overlapping_tables: list[dict[str, Any]],
) -> dict[str, Any]:
    stats = summarize_primitives(region_meta)
    vectors = stats["vector_drawing_count"]
    images = stats["image_placement_count"]
    inside_blocks = text_links["inside_or_overlapping"]
    inside_text = " ".join(row["text"] for row in inside_blocks)
    chars = len(inside_text)
    digits = sum(ch.isdigit() for ch in inside_text)
    numeric_share = digits / max(1, chars)
    alnum = sum(ch.isalnum() for ch in inside_text)
    alpha_share = sum(ch.isalpha() for ch in inside_text) / max(1, chars)
    signals: list[str] = []

    if overlapping_tables:
        candidate = "table_candidate"
        strength = "moderate" if max(x["iou"] for x in overlapping_tables) >= 0.25 else "low"
        signals.append("PyMuPDF table detector returned a table bbox overlapping this visual region")
    elif vectors >= 5 and chars >= 8 and numeric_share >= 0.12:
        candidate = "chart_or_graph_candidate"
        strength = "low"
        signals.extend(["multiple vector drawing primitives", "native text contains a noticeable numeric proportion"])
    elif images > 0 and vectors == 0:
        candidate = "raster_visual_candidate"
        strength = "low"
        signals.append("candidate is composed of raster image placements without recorded vector drawings")
    elif vectors > 0 and images > 0:
        candidate = "mixed_diagram_or_illustration_candidate"
        strength = "low"
        signals.append("candidate combines vector drawing and raster image placements")
    elif vectors > 0:
        candidate = "vector_diagram_or_illustration_candidate"
        strength = "low"
        signals.append("candidate contains vector drawing primitives")
    elif images > 0:
        candidate = "raster_visual_candidate"
        strength = "low"
        signals.append("candidate contains raster image placements")
    else:
        candidate = "unclassified_visual_candidate"
        strength = "low"
        signals.append("no interpretable primitive composition was recorded")

    if chars == 0 and images > 0:
        ocr_recommended = True
        signals.append("no selectable native PDF text overlaps this image-containing region; OCR may be needed")
    else:
        ocr_recommended = False
    if alpha_share > 0.65 and chars >= 20:
        signals.append("overlapping native text is predominantly alphabetic")
    if digits >= 3:
        signals.append("overlapping native text contains numeric characters")

    return {
        "candidate_visual_role": candidate,
        "classification_strength": strength,
        "classification_is_heuristic": True,
        "signals": signals,
        "native_text_character_count": chars,
        "native_text_digit_share": round(numeric_share, 4),
        "native_text_alpha_share": round(alpha_share, 4),
        "ocr_may_be_needed": ocr_recommended,
    }


def load_region_inputs(document: dict[str, Any], page_number: int) -> tuple[dict, list[dict], Path]:
    doc_root = OUTPUT_ROOT / safe_document_folder_name(document["id"]) / "visual_regions_v1"
    manifest_path = doc_root / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Visual-region manifest missing: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != REGION_SCHEMA_VERSION:
        raise RuntimeError(f"Unexpected visual-region schema version for {document['id']}")
    if manifest.get("source_pdf_sha256") != document["sha256"]:
        raise RuntimeError(f"Visual-region manifest source hash mismatch: {document['id']}")
    page_record = manifest.get("pages", {}).get(str(page_number))
    if not page_record or page_record.get("status") != "completed":
        raise RuntimeError(f"Visual-region page {page_number} not complete for {document['id']}")
    page_manifest_path = PROJECT_ROOT / page_record["page_manifest_path"]
    if not page_manifest_path.is_file():
        raise FileNotFoundError(f"Page-region manifest missing: {page_manifest_path}")
    page_manifest = json.loads(page_manifest_path.read_text(encoding="utf-8"))
    if int(page_manifest.get("pdf_page_number", -1)) != page_number:
        raise RuntimeError("Page-region manifest PDF page number mismatch")
    if page_manifest.get("source_pdf_sha256") != document["sha256"]:
        raise RuntimeError("Page-region manifest source PDF hash mismatch")
    regions = page_manifest.get("regions", [])
    if len(regions) != int(page_record.get("region_count", -1)):
        raise RuntimeError("Visual-region page count differs from document manifest")
    return page_manifest, regions, page_manifest_path


def make_analysis_record(
    document: dict[str, Any], page_number: int, region_record: dict[str, Any],
    region_meta: dict[str, Any], crop_hash: str, page_text_blocks: list[dict[str, Any]],
    table_boxes: list[list[float]], table_status: str, page_rect: list[float],
) -> dict[str, Any]:
    bbox = _safe_rect(region_meta.get("bbox_crop_points"))
    visual_bbox = _safe_rect(region_meta.get("bbox_visual_points"))
    if not bbox or not visual_bbox:
        raise ValueError("Region bbox is missing or malformed")
    links = associate_text(bbox, page_text_blocks)
    matched_tables = []
    for idx, table_box in enumerate(table_boxes, start=1):
        overlap = box_iou(bbox, table_box)
        if overlap > 0.01 or intersection_area(bbox, table_box) > 0:
            matched_tables.append({"table_index": idx, "bbox_points": table_box, "iou": round(overlap, 4)})
    role = classify_region(region_meta, links, matched_tables)
    geometry = {
        "bbox_crop_points": [round(v, 3) for v in bbox],
        "bbox_visual_points": [round(v, 3) for v in visual_bbox],
        "width_points": round(bbox[2] - bbox[0], 3),
        "height_points": round(bbox[3] - bbox[1], 3),
        "aspect_ratio_width_over_height": round((bbox[2] - bbox[0]) / max(0.001, bbox[3] - bbox[1]), 4),
        "page_area_ratio": region_meta.get("page_area_ratio"),
        "page_rect_points": [round(v, 3) for v in page_rect],
        "crop_width_px": int(region_meta.get("crop_width_px", 0)),
        "crop_height_px": int(region_meta.get("crop_height_px", 0)),
        "dpi": int(region_meta.get("dpi", 0)),
    }
    text_char_count = sum(row["character_count"] for row in links["inside_or_overlapping"])
    context_char_count = sum(row["character_count"] for row in links["nearby_context"])
    text_joined = "\n".join(row["text"] for row in links["inside_or_overlapping"])
    context_joined = "\n".join(row["text"] for row in links["nearby_context"])
    truncated = False
    if len(text_joined) > MAX_TEXT_CHARS_PER_REGION:
        text_joined = text_joined[:MAX_TEXT_CHARS_PER_REGION]
        truncated = True
    context_limit = max(0, MAX_TEXT_CHARS_PER_REGION - len(text_joined))
    if len(context_joined) > context_limit:
        context_joined = context_joined[:context_limit]
        truncated = True
    analysis_identity = {
        "algorithm_version": ALGORITHM_VERSION,
        "document_id": document["id"],
        "pdf_page_number": page_number,
        "region_id": region_meta.get("region_id"),
        "source_pdf_sha256": document["sha256"],
        "crop_sha256": crop_hash,
    }
    analysis_id = sha256_bytes(json.dumps(analysis_identity, sort_keys=True).encode("utf-8"))[:16]
    return {
        "schema_version": ALGORITHM_VERSION,
        "analysis_id": analysis_id,
        "created_at": utc_now(),
        "document_id": document["id"],
        "document_filename": document["filename"],
        "source_pdf_sha256": document["sha256"],
        "pdf_page_number": page_number,
        "page_index_zero_based": page_number - 1,
        "region_id": region_meta.get("region_id"),
        "region_sequence": region_meta.get("region_sequence"),
        "region_type_hint_from_detector": region_meta.get("region_type_hint"),
        "crop_path": region_record["crop_path"],
        "crop_sha256": crop_hash,
        "region_metadata_path": region_record["metadata_path"],
        "geometry": geometry,
        "primitive_summary": summarize_primitives(region_meta),
        "text_association": {
            "source": "native_selectable_pdf_text_only",
            "ocr_performed": False,
            "inside_or_overlapping_blocks": links["inside_or_overlapping"],
            "nearby_context_blocks": links["nearby_context"],
            "inside_text": text_joined,
            "nearby_context_text": context_joined,
            "inside_character_count": text_char_count,
            "nearby_context_character_count": context_char_count,
            "text_truncated_for_storage": truncated,
        },
        "table_detection": {
            "engine": "PyMuPDF page.find_tables when available",
            "status": table_status,
            "tables_overlapping_region": matched_tables,
        },
        "heuristic_classification": role,
        "limitations": [
            "This is geometric and metadata-assisted analysis, not visual semantic recognition.",
            "A chart/table/diagram hint is not a confirmed semantic label.",
            "Scanned labels embedded only as pixels are not read by native text extraction.",
            "OCR and vision-language model analysis are deliberately not run in this batch.",
        ],
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Enrich existing visual region crops with native PDF text, geometry and conservative type hints.")
    parser.add_argument("--document", choices=("all", "chemistry", "english"), default="all",
                        help="Legacy alias for the original Chemistry/English selection.")
    parser.add_argument("--document-id", action="append", default=None,
                        help="Registered stable document ID from htdoc.documents; repeat for multiple IDs.")
    parser.add_argument("--pilot", action="store_true",
                        help="Analyze legacy pilot pages only; unavailable for arbitrary registered IDs.")
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--force", action="store_true", help="Rebuild analysis JSON only; region crops remain untouched.")
    return parser.parse_args()


def _load_existing_analysis(path: Path, source_hash: str, crop_hash: str) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
        if (old.get("schema_version") == ALGORITHM_VERSION
                and old.get("source_pdf_sha256") == source_hash
                and old.get("crop_sha256") == crop_hash):
            return old
    except Exception:
        return None
    return None


def main() -> int:
    args = parse_args()
    if args.document_id:
        if args.document != "all":
            raise ValueError("Use either --document-id or the legacy --document selector, not both.")
        document_ids = list(dict.fromkeys(value.strip() for value in args.document_id))
        if any(not value for value in document_ids):
            raise ValueError("--document-id values must be non-empty.")
        if args.pilot and any(value not in PILOT_PAGES for value in document_ids):
            raise ValueError("--pilot is only defined for the legacy Chemistry/English IDs; omit it for a registered document.")
    else:
        document_ids = DOCUMENTS[args.document]
    documents = load_registered_documents(document_ids)
    pymupdf = load_pymupdf()
    selected_pages: dict[str, list[int]] = {}
    for document_id in document_ids:
        page_count = int(documents[document_id]["page_count"])
        selected_pages[document_id] = PILOT_PAGES[document_id] if args.pilot else list(range(1, page_count + 1))

    # Preflight every selected source/region page and all region/crop hashes before writing anything.
    handles: dict[str, Any] = {}
    page_inputs: dict[tuple[str, int], tuple[dict, list[dict], Path]] = {}
    total_regions = 0
    try:
        for document_id in document_ids:
            document = documents[document_id]
            if not document["pdf_path"].is_file():
                raise FileNotFoundError(document["pdf_path"])
            if sha256_file(document["pdf_path"]) != document["sha256"]:
                raise RuntimeError(f"Source PDF hash mismatch against registry: {document['filename']}")
            pdf = pymupdf.open(document["pdf_path"])
            handles[document_id] = pdf
            if len(pdf) != int(document["page_count"]):
                raise RuntimeError(f"Page count mismatch against registry: {document['filename']}")
            for page_number in selected_pages[document_id]:
                if page_number < 1 or page_number > len(pdf):
                    raise ValueError(f"Invalid PDF page {page_number} for {document_id}")
                page_manifest, regions, page_manifest_path = load_region_inputs(document, page_number)
                for record in regions:
                    crop_path = PROJECT_ROOT / record["crop_path"]
                    meta_path = PROJECT_ROOT / record["metadata_path"]
                    if not crop_path.is_file() or not meta_path.is_file():
                        raise FileNotFoundError(f"Missing candidate crop or metadata: {record.get('region_id')}")
                    if sha256_file(crop_path) != record.get("crop_sha256"):
                        raise RuntimeError(f"Crop SHA-256 mismatch: {record.get('region_id')}")
                    region_meta = json.loads(meta_path.read_text(encoding="utf-8"))
                    if region_meta.get("source_pdf_sha256") != document["sha256"]:
                        raise RuntimeError(f"Crop source PDF provenance mismatch: {record.get('region_id')}")
                    if region_meta.get("crop_sha256") != record.get("crop_sha256"):
                        raise RuntimeError(f"Crop metadata hash mismatch: {record.get('region_id')}")
                page_inputs[(document_id, page_number)] = (page_manifest, regions, page_manifest_path)
                total_regions += len(regions)
            print(f"PREFLIGHT OK | {document_id} | pages={len(selected_pages[document_id])} | pdf_pages={len(pdf)}")

        print("=" * 78)
        print("HINDITEACHERAI_RAG — VISUAL REGION ANALYSIS V1")
        print(f"Project:       {PROJECT_ROOT}")
        print(f"Documents:     {', '.join(document_ids)}")
        print(f"Pages:         {sum(len(v) for v in selected_pages.values())}")
        print(f"Candidate regions: {total_regions}")
        print(f"Mode:          {'PLAN ONLY' if args.plan_only else ('FORCE ANALYSIS' if args.force else 'RESUME')}")
        print("Outputs:       separate visual_region_analysis_v1 folders")
        print("=" * 78)
        if args.plan_only:
            print("PLAN ONLY: preflight passed. No analysis files written.")
            return 0

        run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        run_report: dict[str, Any] = {
            "schema_version": ALGORITHM_VERSION,
            "run_id": run_id,
            "started_at": utc_now(),
            "documents": document_ids,
            "selected_pages": selected_pages,
            "candidate_regions_requested": total_regions,
            "regions_analyzed": 0,
            "regions_resumed": 0,
            "regions_failed": 0,
            "candidate_role_counts": {},
            "failures": [],
            "registry_modified": False,
            "original_pdfs_modified": False,
            "rendered_pages_modified": False,
            "visual_region_v1_modified": False,
            "v1_outputs_modified": False,
            "qdrant_modified": False,
            "ocr_performed": False,
            "vlm_performed": False,
        }
        role_counts: Counter[str] = Counter()
        review_rows: list[dict[str, Any]] = []

        for document_id in document_ids:
            document = documents[document_id]
            output_doc_root = OUTPUT_ROOT / safe_document_folder_name(document_id) / "visual_region_analysis_v1"
            output_doc_root.mkdir(parents=True, exist_ok=True)
            analysis_manifest_path = output_doc_root / "analysis_manifest.json"
            if analysis_manifest_path.is_file():
                try:
                    analysis_manifest = json.loads(analysis_manifest_path.read_text(encoding="utf-8"))
                except Exception:
                    analysis_manifest = {}
            else:
                analysis_manifest = {}
            if analysis_manifest.get("schema_version") != ALGORITHM_VERSION or analysis_manifest.get("source_pdf_sha256") != document["sha256"]:
                analysis_manifest = {
                    "schema_version": ALGORITHM_VERSION,
                    "document_id": document_id,
                    "document_filename": document["filename"],
                    "source_pdf_sha256": document["sha256"],
                    "created_at": utc_now(),
                    "updated_at": utc_now(),
                    "pages": {},
                }

            pdf = handles[document_id]
            for page_number in selected_pages[document_id]:
                page_manifest, region_records, source_page_manifest_path = page_inputs[(document_id, page_number)]
                page = pdf[page_number - 1]
                text_blocks = extract_native_text_blocks(page)
                table_boxes, table_status = find_table_boxes(page)
                page_rect = [float(page.rect.x0), float(page.rect.y0), float(page.rect.x1), float(page.rect.y1)]
                page_out_dir = output_doc_root / f"pages" / f"page_{page_number:04d}"
                page_out_dir.mkdir(parents=True, exist_ok=True)
                analysis_region_records: list[dict[str, Any]] = []
                page_failures: list[dict[str, Any]] = []

                for record in region_records:
                    region_id = str(record.get("region_id") or "unknown")
                    crop_path = PROJECT_ROOT / record["crop_path"]
                    region_meta_path = PROJECT_ROOT / record["metadata_path"]
                    region_meta = json.loads(region_meta_path.read_text(encoding="utf-8"))
                    crop_hash = sha256_file(crop_path)
                    analysis_path = page_out_dir / f"region_{int(record.get('region_sequence', 0)):03d}_{region_id}.analysis.json"
                    old = None if args.force else _load_existing_analysis(analysis_path, document["sha256"], crop_hash)
                    try:
                        if old is not None:
                            analysis = old
                            resumed = True
                            run_report["regions_resumed"] += 1
                        else:
                            analysis = make_analysis_record(
                                document, page_number, record, region_meta, crop_hash,
                                text_blocks, table_boxes, table_status, page_rect,
                            )
                            atomic_write_json(analysis_path, analysis)
                            resumed = False
                            run_report["regions_analyzed"] += 1
                        role = analysis["heuristic_classification"]["candidate_visual_role"]
                        role_counts[role] += 1
                        analysis_region_records.append({
                            "region_id": region_id,
                            "region_sequence": int(record.get("region_sequence", 0)),
                            "analysis_id": analysis["analysis_id"],
                            "analysis_path": relative_to_project(analysis_path),
                            "analysis_sha256": sha256_file(analysis_path),
                            "crop_path": record["crop_path"],
                            "crop_sha256": crop_hash,
                            "candidate_visual_role": role,
                            "classification_strength": analysis["heuristic_classification"]["classification_strength"],
                            "ocr_may_be_needed": analysis["heuristic_classification"]["ocr_may_be_needed"],
                            "resumed": resumed,
                        })
                        review_rows.append({
                            "document_id": document_id,
                            "pdf_page_number": page_number,
                            **analysis_region_records[-1],
                        })
                    except Exception as exc:
                        page_failures.append({
                            "region_id": region_id,
                            "error_type": type(exc).__name__,
                            "error": str(exc),
                        })
                        run_report["regions_failed"] += 1

                page_analysis = {
                    "schema_version": ALGORITHM_VERSION,
                    "document_id": document_id,
                    "pdf_page_number": page_number,
                    "source_pdf_sha256": document["sha256"],
                    "source_page_regions_manifest": relative_to_project(source_page_manifest_path),
                    "source_page_regions_manifest_sha256": sha256_file(source_page_manifest_path),
                    "native_text_blocks_seen": len(text_blocks),
                    "table_detection_status": table_status,
                    "tables_detected_on_page": len(table_boxes),
                    "regions_expected": len(region_records),
                    "regions_analyzed_or_resumed": len(analysis_region_records),
                    "regions_failed": len(page_failures),
                    "regions": analysis_region_records,
                    "failures": page_failures,
                    "created_at": utc_now(),
                }
                page_analysis_path = page_out_dir / "page_analysis.json"
                atomic_write_json(page_analysis_path, page_analysis)
                analysis_manifest["pages"][str(page_number)] = {
                    "status": "completed" if not page_failures and len(analysis_region_records) == len(region_records) else "partial",
                    "region_count": len(region_records),
                    "analyzed_region_count": len(analysis_region_records),
                    "failed_region_count": len(page_failures),
                    "page_analysis_path": relative_to_project(page_analysis_path),
                    "page_analysis_sha256": sha256_file(page_analysis_path),
                }
                print(f"ANALYZED {document_id} page {page_number}: {len(analysis_region_records)}/{len(region_records)} regions | text_blocks={len(text_blocks)} | table_detection={table_status}")

            analysis_manifest["updated_at"] = utc_now()
            atomic_write_json(analysis_manifest_path, analysis_manifest)

        run_report["finished_at"] = utc_now()
        run_report["candidate_role_counts"] = dict(role_counts)
        run_report["regions_total_accounted"] = run_report["regions_analyzed"] + run_report["regions_resumed"] + run_report["regions_failed"]
        run_report["status"] = "completed" if run_report["regions_failed"] == 0 and run_report["regions_total_accounted"] == total_regions else "partial"
        runs_dir = OUTPUT_ROOT / "region_analysis_runs"
        runs_dir.mkdir(parents=True, exist_ok=True)
        report_path = runs_dir / f"region_analysis_{run_id}.json"
        atomic_write_json(report_path, run_report)
        review_path = write_review_html(review_rows, run_id)
        print("=" * 78)
        print(f"REGION ANALYSIS STATUS: {run_report['status'].upper()}")
        print(f"Candidate regions: {total_regions}")
        print(f"Newly analyzed:    {run_report['regions_analyzed']}")
        print(f"Resumed:           {run_report['regions_resumed']}")
        print(f"Failed:            {run_report['regions_failed']}")
        print(f"Role hints:        {dict(role_counts)}")
        print(f"Run report:        {report_path}")
        print(f"Visual review:     {review_path}")
        print("Registry:          UNCHANGED")
        print("Original PDFs:     UNCHANGED")
        print("Render/crop data:  UNCHANGED")
        print("V1 / Qdrant:       UNCHANGED")
        print("OCR / VLM:         NOT RUN")
        print("=" * 78)
        return 0 if run_report["status"] == "completed" else 2
    finally:
        for pdf in handles.values():
            try:
                pdf.close()
            except Exception:
                pass


def write_review_html(rows: list[dict[str, Any]], run_id: str) -> Path:
    review_dir = OUTPUT_ROOT / "region_analysis_review"
    review_dir.mkdir(parents=True, exist_ok=True)
    cards = []
    for row in rows:
        crop_abs = PROJECT_ROOT / row["crop_path"]
        analysis_abs = PROJECT_ROOT / row["analysis_path"]
        crop_rel = Path(__import__("os").path.relpath(crop_abs, review_dir)).as_posix()
        analysis_rel = Path(__import__("os").path.relpath(analysis_abs, review_dir)).as_posix()
        title = f"{row['document_id']} — PDF page {row['pdf_page_number']} — Region {row['region_sequence']}"
        caption = f"{row['candidate_visual_role']} | {row['classification_strength']} heuristic | OCR may be needed: {row['ocr_may_be_needed']}"
        cards.append(
            "<article><h3>" + html.escape(title) + "</h3><p>" + html.escape(caption) + "</p>"
            + "<a href='" + html.escape(crop_rel) + "'><img src='" + html.escape(crop_rel) + "' loading='lazy'></a>"
            + "<p><a href='" + html.escape(analysis_rel) + "'>Analysis JSON</a></p></article>"
        )
    doc = "<!doctype html><html><head><meta charset='utf-8'><title>Visual Region Analysis Review</title>"
    doc += "<style>body{font-family:Arial,sans-serif;margin:24px;background:#f5f5f5}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:18px}article{background:white;border:1px solid #ddd;border-radius:8px;padding:14px}img{max-width:100%;height:auto;border:1px solid #ccc;background:white}p{font-size:13px;color:#555;overflow-wrap:anywhere}</style>"
    doc += "</head><body><h1>Render-First V2 — Region Analysis Review</h1>"
    doc += "<p>Heuristic type hints and native selectable PDF text associations. Not AI visual recognition; no OCR or VLM was run.</p>"
    doc += f"<p>Run: {html.escape(run_id)} | regions: {len(rows)}</p><main>" + "".join(cards) + "</main></body></html>"
    path = review_dir / f"index_{run_id}.html"
    path.write_text(doc, encoding="utf-8")
    return path


if __name__ == "__main__":
    raise SystemExit(main())
