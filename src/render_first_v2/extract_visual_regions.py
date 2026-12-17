from __future__ import annotations

import argparse
import html
import json
import math
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from common import (
    OUTPUT_ROOT,
    PROJECT_ROOT,
    atomic_write_bytes,
    atomic_write_json,
    load_pymupdf,
    load_registered_documents,
    relative_to_project,
    sha256_bytes,
    sha256_file,
    safe_document_folder_name,
    utc_now,
)

ALGORITHM_VERSION = "visual-regions-v1.0"
CHEMISTRY_ID = "DOC_CHEMISTRY_001"
ENGLISH_ID = "DOC_ENGLISH_001"
DOCUMENTS = {"chemistry": CHEMISTRY_ID, "english": ENGLISH_ID}
PILOT_PAGES = {
    CHEMISTRY_ID: [12, 4],
    ENGLISH_ID: [21],
}
DEFAULT_DPI = 300


def rect_area(box: list[float] | tuple[float, ...]) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def valid_box(raw: Any, page_rect: Any) -> list[float] | None:
    # PyMuPDF drawing rectangles are fitz.Rect objects, while image placement
    # boxes are commonly tuples. Support both representations explicitly.
    try:
        if all(hasattr(raw, name) for name in ("x0", "y0", "x1", "y1")):
            values = [raw.x0, raw.y0, raw.x1, raw.y1]
        else:
            values = list(raw)
        if len(values) < 4:
            return None
        x0, y0, x1, y1 = (float(values[i]) for i in range(4))
    except (TypeError, ValueError, AttributeError):
        return None
    if not all(math.isfinite(v) for v in (x0, y0, x1, y1)):
        return None
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    x0 = max(x0, float(page_rect.x0))
    y0 = max(y0, float(page_rect.y0))
    x1 = min(x1, float(page_rect.x1))
    y1 = min(y1, float(page_rect.y1))
    if x1 <= x0 or y1 <= y0:
        return None
    return [x0, y0, x1, y1]


def box_gap(a: list[float], b: list[float]) -> tuple[float, float]:
    dx = max(0.0, a[0] - b[2], b[0] - a[2])
    dy = max(0.0, a[1] - b[3], b[1] - a[3])
    return dx, dy


def boxes_near(a: list[float], b: list[float], gap: float) -> bool:
    dx, dy = box_gap(a, b)
    return dx <= gap and dy <= gap


def union_box(boxes: list[list[float]]) -> list[float]:
    return [
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
    ]


def iou(a: list[float], b: list[float]) -> float:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    intersection = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    denominator = rect_area(a) + rect_area(b) - intersection
    return intersection / denominator if denominator > 0 else 0.0


def extract_text_blocks(page: Any) -> list[dict[str, Any]]:
    result = []
    try:
        text_dict = page.get_text("dict", sort=True)
    except Exception:
        return result
    for block_index, block in enumerate(text_dict.get("blocks", [])):
        if block.get("type") != 0:
            continue
        parts = []
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = span.get("text", "")
                if text:
                    parts.append(str(text))
        value = " ".join(" ".join(parts).split())
        box = valid_box(block.get("bbox"), page.rect)
        if value and box:
            result.append({
                "block_index": block_index,
                "bbox": box,
                "text_preview": value[:160],
                "character_count": len(value),
            })
    return result


def collect_visual_primitives(page: Any) -> tuple[list[dict[str, Any]], dict[str, int]]:
    page_rect = page.rect
    page_area = max(1.0, float(page_rect.width * page_rect.height))
    primitives: list[dict[str, Any]] = []
    counts = {
        "vector_drawings_seen": 0,
        "vector_drawings_excluded_background_or_rule": 0,
        "image_placements_seen": 0,
        "image_placements_excluded_invalid_or_background": 0,
    }

    try:
        drawings = page.get_drawings()
    except Exception:
        drawings = []
    counts["vector_drawings_seen"] = len(drawings)

    for index, drawing in enumerate(drawings):
        box = valid_box(drawing.get("rect"), page_rect)
        if not box:
            continue
        width = box[2] - box[0]
        height = box[3] - box[1]
        area = rect_area(box)
        page_width = float(page_rect.width)
        page_height = float(page_rect.height)
        # Ignore near-page-sized background fills and long, thin page rules.
        is_background = area >= page_area * 0.72
        is_horizontal_rule = width >= page_width * 0.82 and height <= 2.2
        is_vertical_rule = height >= page_height * 0.82 and width <= 2.2
        if is_background or is_horizontal_rule or is_vertical_rule:
            counts["vector_drawings_excluded_background_or_rule"] += 1
            continue
        primitives.append({
            "kind": "vector_drawing",
            "source_index": index,
            "bbox": box,
            "area_points2": round(area, 3),
            "drawing_type": drawing.get("type"),
            "item_count": len(drawing.get("items", [])),
            "fill_color": drawing.get("fill"),
            "stroke_color": drawing.get("color"),
        })

    try:
        image_info = page.get_image_info(xrefs=True)
    except Exception:
        image_info = []
    counts["image_placements_seen"] = len(image_info)
    for index, item in enumerate(image_info):
        box = valid_box(item.get("bbox"), page_rect)
        if not box:
            counts["image_placements_excluded_invalid_or_background"] += 1
            continue
        area = rect_area(box)
        if area >= page_area * 0.72:
            counts["image_placements_excluded_invalid_or_background"] += 1
            continue
        primitives.append({
            "kind": "image_placement",
            "source_index": index,
            "bbox": box,
            "area_points2": round(area, 3),
            "xref": int(item.get("xref") or 0),
            "width_px": int(item.get("width") or 0),
            "height_px": int(item.get("height") or 0),
            "colorspace": item.get("colorspace"),
            "has_mask": bool(item.get("has_mask", False)),
        })

    return primitives, counts


def cluster_primitives(primitives: list[dict[str, Any]], gap: float) -> list[list[dict[str, Any]]]:
    if not primitives:
        return []
    order = sorted(range(len(primitives)), key=lambda i: primitives[i]["bbox"][0])
    parent = list(range(len(primitives)))
    rank = [0] * len(primitives)

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra == rb:
            return
        if rank[ra] < rank[rb]:
            ra, rb = rb, ra
        parent[rb] = ra
        if rank[ra] == rank[rb]:
            rank[ra] += 1

    for pos, first_index in enumerate(order):
        first = primitives[first_index]["bbox"]
        limit = first[2] + gap
        for second_index in order[pos + 1:]:
            second = primitives[second_index]["bbox"]
            if second[0] > limit:
                break
            if boxes_near(first, second, gap):
                union(first_index, second_index)

    groups: dict[int, list[dict[str, Any]]] = {}
    for index, item in enumerate(primitives):
        groups.setdefault(find(index), []).append(item)
    return sorted(groups.values(), key=lambda group: (
        min(item["bbox"][1] for item in group),
        min(item["bbox"][0] for item in group),
    ))


def make_candidates(
    page: Any,
    gap_points: float,
    label_padding_points: float,
    crop_padding_points: float,
    min_area_points2: float,
    min_dimension_points: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    primitives, counts = collect_visual_primitives(page)
    groups = cluster_primitives(primitives, gap_points)
    text_blocks = extract_text_blocks(page)
    page_area = max(1.0, float(page.rect.width * page.rect.height))
    candidates = []
    rejected = []

    for group_index, group in enumerate(groups, start=1):
        visual_box = union_box([item["bbox"] for item in group])
        visual_area = rect_area(visual_box)
        width = visual_box[2] - visual_box[0]
        height = visual_box[3] - visual_box[1]
        kinds = {item["kind"] for item in group}
        # A single object is retained only when it is substantial; small pieces
        # are retained when they form a multi-object cluster.
        substantial_single = (
            len(group) == 1
            and visual_area >= max(min_area_points2 * 2.5, 450.0)
            and width >= min_dimension_points
            and height >= min_dimension_points
        )
        multi_object_region = (
            len(group) >= 2
            and visual_area >= min_area_points2
            and width >= min_dimension_points
            and height >= min_dimension_points
        )
        if not (substantial_single or multi_object_region):
            rejected.append({
                "cluster_index": group_index,
                "reason": "below_minimum_visual_extent_or_single_object_threshold",
                "primitive_count": len(group),
                "bbox_points": [round(v, 3) for v in visual_box],
                "area_points2": round(visual_area, 3),
            })
            continue

        attached_labels = []
        crop_box = list(visual_box)
        for text_block in text_blocks:
            text_box = text_block["bbox"]
            dx, dy = box_gap(visual_box, text_box)
            text_area = rect_area(text_box)
            # Keep nearby short labels, not surrounding paragraphs.
            label_is_small = (
                text_block["character_count"] <= 160
                and text_area <= max(1800.0, visual_area * 1.25)
            )
            if dx <= label_padding_points and dy <= label_padding_points and label_is_small:
                attached_labels.append(text_block)
                crop_box = union_box([crop_box, text_box])

        page_rect = page.rect
        padded = [
            max(float(page_rect.x0), crop_box[0] - crop_padding_points),
            max(float(page_rect.y0), crop_box[1] - crop_padding_points),
            min(float(page_rect.x1), crop_box[2] + crop_padding_points),
            min(float(page_rect.y1), crop_box[3] + crop_padding_points),
        ]
        padded_area_ratio = rect_area(padded) / page_area
        if padded_area_ratio >= 0.78:
            rejected.append({
                "cluster_index": group_index,
                "reason": "candidate_covers_too_much_of_page",
                "primitive_count": len(group),
                "bbox_points": [round(v, 3) for v in padded],
                "area_ratio": round(padded_area_ratio, 5),
            })
            continue

        if kinds == {"vector_drawing"}:
            hint = "vector_drawing_group"
        elif kinds == {"image_placement"}:
            hint = "raster_image_group"
        else:
            hint = "mixed_raster_vector_group"

        vector_indices = sorted(
            item["source_index"] for item in group if item["kind"] == "vector_drawing"
        )
        image_indices = sorted(
            item["source_index"] for item in group if item["kind"] == "image_placement"
        )
        candidates.append({
            "cluster_index": group_index,
            "bbox_visual_points": [round(v, 3) for v in visual_box],
            "bbox_crop_points": [round(v, 3) for v in padded],
            "visual_area_points2": round(visual_area, 3),
            "page_area_ratio": round(visual_area / page_area, 6),
            "primitive_count": len(group),
            "vector_drawing_indices": vector_indices,
            "image_placement_indices": image_indices,
            "attached_text_blocks": attached_labels,
            "region_type_hint": hint,
            "primitives": group,
        })

    # Merge overlapping candidate crops after padding to avoid duplicate regions.
    merged: list[dict[str, Any]] = []
    for candidate in sorted(candidates, key=lambda item: rect_area(item["bbox_crop_points"]), reverse=True):
        matched = None
        for existing in merged:
            if iou(candidate["bbox_crop_points"], existing["bbox_crop_points"]) >= 0.28:
                matched = existing
                break
        if matched is None:
            merged.append(candidate)
        else:
            matched["bbox_visual_points"] = union_box([
                matched["bbox_visual_points"], candidate["bbox_visual_points"]
            ])
            matched["bbox_crop_points"] = union_box([
                matched["bbox_crop_points"], candidate["bbox_crop_points"]
            ])
            matched["visual_area_points2"] = round(
                rect_area(matched["bbox_visual_points"]), 3
            )
            matched["page_area_ratio"] = round(
                matched["visual_area_points2"] / page_area, 6
            )
            matched["primitive_count"] += candidate["primitive_count"]
            matched["vector_drawing_indices"] = sorted(set(
                matched["vector_drawing_indices"] + candidate["vector_drawing_indices"]
            ))
            matched["image_placement_indices"] = sorted(set(
                matched["image_placement_indices"] + candidate["image_placement_indices"]
            ))
            matched["attached_text_blocks"].extend(candidate["attached_text_blocks"])
            matched["primitives"].extend(candidate["primitives"])
            if matched["region_type_hint"] != candidate["region_type_hint"]:
                matched["region_type_hint"] = "mixed_raster_vector_group"

    merged = sorted(merged, key=lambda item: (
        item["bbox_crop_points"][1], item["bbox_crop_points"][0]
    ))
    for sequence, candidate in enumerate(merged, start=1):
        candidate["region_sequence"] = sequence
        # Remove duplicate attached label blocks.
        seen_labels = set()
        unique_labels = []
        for label in candidate["attached_text_blocks"]:
            key = label["block_index"]
            if key not in seen_labels:
                seen_labels.add(key)
                unique_labels.append(label)
        candidate["attached_text_blocks"] = unique_labels

    diagnostics = {
        **counts,
        "visual_primitives_accepted": len(primitives),
        "visual_clusters": len(groups),
        "candidate_regions": len(merged),
        "rejected_clusters": rejected,
        "text_blocks_seen": len(text_blocks),
        "group_gap_points": gap_points,
        "label_padding_points": label_padding_points,
        "crop_padding_points": crop_padding_points,
        "minimum_region_area_points2": min_area_points2,
        "minimum_region_dimension_points": min_dimension_points,
    }
    return merged, diagnostics


def load_page_inputs(document: dict[str, Any], page_number: int) -> tuple[dict, Path, Path]:
    doc_root = OUTPUT_ROOT / safe_document_folder_name(document["id"])
    manifest_path = doc_root / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Render manifest missing: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("source_pdf_sha256") != document["sha256"]:
        raise RuntimeError(f"Render manifest source hash mismatch: {document['id']}")
    record = manifest.get("pages", {}).get(str(page_number))
    if not record or record.get("status") != "completed":
        raise RuntimeError(f"Page {page_number} is not marked completed in render manifest")
    image_path = PROJECT_ROOT / record["image_path"]
    metadata_path = PROJECT_ROOT / record["metadata_path"]
    if not image_path.is_file() or not metadata_path.is_file():
        raise FileNotFoundError(f"Rendered page image or metadata missing for {document['id']} page {page_number}")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    render = metadata.get("render", {})
    if metadata.get("document_id") != document["id"]:
        raise RuntimeError("Rendered metadata document ID mismatch")
    if metadata.get("pdf_page_number") != page_number:
        raise RuntimeError("Rendered metadata PDF page number mismatch")
    if metadata.get("source_pdf_sha256") != document["sha256"]:
        raise RuntimeError("Rendered metadata source PDF hash mismatch")
    actual_image_hash = sha256_file(image_path)
    if actual_image_hash != render.get("image_sha256") or actual_image_hash != record.get("image_sha256"):
        raise RuntimeError(f"Rendered page image hash mismatch: {document['id']} page {page_number}")
    return metadata, image_path, metadata_path


def stable_region_id(document_id: str, page_number: int, candidate: dict[str, Any], source_hash: str) -> str:
    payload = {
        "algorithm": ALGORITHM_VERSION,
        "document_id": document_id,
        "page": page_number,
        "source_hash": source_hash,
        "bbox": [round(v, 1) for v in candidate["bbox_crop_points"]],
        "vector_indices": candidate["vector_drawing_indices"],
        "image_indices": candidate["image_placement_indices"],
    }
    return sha256_bytes(json.dumps(payload, sort_keys=True).encode("utf-8"))[:12]


def render_region_crop(pymupdf: Any, page: Any, candidate: dict[str, Any], dpi: int) -> tuple[bytes, int, int]:
    box = candidate["bbox_crop_points"]
    clip = pymupdf.Rect(box[0], box[1], box[2], box[3])
    scale = dpi / 72.0
    pix = page.get_pixmap(
        matrix=pymupdf.Matrix(scale, scale),
        colorspace=pymupdf.csRGB,
        alpha=False,
        clip=clip,
        annots=True,
    )
    return pix.tobytes("png"), int(pix.width), int(pix.height)


def write_review_html(output_root: Path, rows: list[dict[str, Any]], run_id: str) -> Path:
    review_dir = output_root / "region_review"
    review_dir.mkdir(parents=True, exist_ok=True)
    cards = []
    for row in rows:
        crop_abs = PROJECT_ROOT / row["crop_path"]
        meta_abs = PROJECT_ROOT / row["metadata_path"]
        crop_rel = Path(__import__("os").path.relpath(crop_abs, review_dir)).as_posix()
        meta_rel = Path(__import__("os").path.relpath(meta_abs, review_dir)).as_posix()
        title = f"{row['document_id']} — PDF page {row['pdf_page_number']} — Region {row['region_sequence']}"
        caption = (
            f"{row['region_type_hint']} | {row['primitive_count']} primitives | "
            f"bbox {row['bbox_crop_points']} points | {row['width_px']}×{row['height_px']} px"
        )
        cards.append(
            '<article><h3>' + html.escape(title) + '</h3>'
            + '<p>' + html.escape(caption) + '</p>'
            + '<a href="' + html.escape(crop_rel) + '"><img src="' + html.escape(crop_rel) + '" loading="lazy"></a>'
            + '<p><a href="' + html.escape(meta_rel) + '">Region metadata</a></p></article>'
        )
    doc = "<!doctype html><html><head><meta charset='utf-8'><title>Visual Region Review</title>"
    doc += "<style>body{font-family:Arial,sans-serif;margin:24px;background:#f5f5f5}h1{font-size:22px}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:18px}article{background:white;border:1px solid #ddd;border-radius:8px;padding:14px}img{max-width:100%;height:auto;border:1px solid #ccc;background:white}p{font-size:13px;color:#555;overflow-wrap:anywhere}</style>"
    doc += "</head><body><h1>Render-First V2 — Visual Region Review</h1>"
    doc += "<p>These are geometric candidate crops, not semantic classifications. Review against the original PDF before using them for indexing.</p>"
    doc += "<p>Run: " + html.escape(run_id) + " | regions: " + str(len(rows)) + "</p><main>"
    doc += "".join(cards) + "</main></body></html>"
    path = review_dir / f"index_{run_id}.html"
    path.write_text(doc, encoding="utf-8")
    return path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Detect and crop geometric visual regions from render-first V2 source PDFs.")
    parser.add_argument("--document", choices=("all", "chemistry", "english"), default="all",
                        help="Legacy alias for the original Chemistry/English selection.")
    parser.add_argument("--document-id", action="append", default=None,
                        help="Registered stable document ID from htdoc.documents; repeat for multiple IDs.")
    parser.add_argument("--pilot", action="store_true",
                        help="Process legacy pilot pages only; unavailable for arbitrary registered IDs.")
    parser.add_argument("--dpi", type=int, default=DEFAULT_DPI)
    parser.add_argument("--gap-points", type=float, default=12.0)
    parser.add_argument("--label-padding-points", type=float, default=20.0)
    parser.add_argument("--crop-padding-points", type=float, default=8.0)
    parser.add_argument("--min-area-points2", type=float, default=160.0)
    parser.add_argument("--min-dimension-points", type=float, default=12.0)
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--force", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not 150 <= args.dpi <= 600:
        raise ValueError("DPI must be between 150 and 600.")
    if min(args.gap_points, args.label_padding_points, args.crop_padding_points) < 0:
        raise ValueError("Point distances cannot be negative.")
    if args.min_area_points2 <= 0 or args.min_dimension_points <= 0:
        raise ValueError("Minimum region size thresholds must be positive.")

    if args.document_id:
        if args.document != "all":
            raise ValueError("Use either --document-id or the legacy --document selector, not both.")
        document_ids = list(dict.fromkeys(value.strip() for value in args.document_id))
        if any(not value for value in document_ids):
            raise ValueError("--document-id values must be non-empty.")
        if args.pilot and any(value not in PILOT_PAGES for value in document_ids):
            raise ValueError("--pilot is only defined for the legacy Chemistry/English IDs; omit it for a registered document.")
    elif args.document == "all":
        document_ids = [CHEMISTRY_ID, ENGLISH_ID]
    else:
        document_ids = [DOCUMENTS[args.document]]
    documents = load_registered_documents(document_ids)
    pymupdf = load_pymupdf()

    selected: dict[str, list[int]] = {}
    for document_id in document_ids:
        if args.pilot:
            selected[document_id] = [p for p in PILOT_PAGES[document_id]]
        else:
            selected[document_id] = list(range(1, int(documents[document_id]["page_count"]) + 1))

    print("=" * 78)
    print("HINDITEACHERAI_RAG — VISUAL REGION DETECTION V1")
    print(f"Project:       {PROJECT_ROOT}")
    print(f"Output:        {OUTPUT_ROOT}")
    print(f"Documents:     {', '.join(document_ids)}")
    print(f"Pages:         {sum(len(v) for v in selected.values())}")
    print(f"DPI:           {args.dpi}")
    print(f"Mode:          {'PLAN ONLY' if args.plan_only else ('FORCE' if args.force else 'RESUME')} ")
    print(f"Pilot pages:   {args.pilot}")
    print("=" * 78)

    # Complete source and render preflight for selected pages before output writes.
    handles = {}
    try:
        for document_id in document_ids:
            document = documents[document_id]
            if not document["pdf_path"].is_file():
                raise FileNotFoundError(document["pdf_path"])
            if sha256_file(document["pdf_path"]) != document["sha256"]:
                raise RuntimeError(f"Source PDF hash differs from registry: {document['filename']}")
            pdf = pymupdf.open(document["pdf_path"])
            handles[document_id] = pdf
            if len(pdf) != int(document["page_count"]):
                raise RuntimeError(f"PDF page count differs from registry: {document['filename']}")
            for page_number in selected[document_id]:
                if page_number < 1 or page_number > len(pdf):
                    raise ValueError(f"Invalid page {page_number} for {document_id}")
                page_meta, _, _ = load_page_inputs(document, page_number)
                if int(page_meta.get("render", {}).get("dpi", 0)) != args.dpi:
                    raise RuntimeError(f"Render DPI mismatch for {document_id} page {page_number}")
            print(f"PREFLIGHT OK | {document_id} | pages={len(pdf)} | selected={selected[document_id]}")

        if args.plan_only:
            print("PLAN ONLY: source PDFs and full-page renders validated; no region crops or manifests written.")
            return 0

        run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        report = {
            "schema_version": ALGORITHM_VERSION,
            "run_id": run_id,
            "started_at": utc_now(),
            "dpi": args.dpi,
            "parameters": {
                "gap_points": args.gap_points,
                "label_padding_points": args.label_padding_points,
                "crop_padding_points": args.crop_padding_points,
                "min_area_points2": args.min_area_points2,
                "min_dimension_points": args.min_dimension_points,
            },
            "selected_pages": selected,
            "page_results": [],
            "failures": [],
            "registry_modified": False,
            "original_pdfs_modified": False,
            "full_page_renders_modified": False,
            "v1_outputs_modified": False,
        }
        review_rows = []

        for document_id in document_ids:
            document = documents[document_id]
            pdf = handles[document_id]
            doc_regions_root = OUTPUT_ROOT / safe_document_folder_name(document_id) / "visual_regions_v1"
            doc_regions_root.mkdir(parents=True, exist_ok=True)
            manifest_path = doc_regions_root / "manifest.json"
            manifest = {
                "schema_version": ALGORITHM_VERSION,
                "document_id": document_id,
                "source_pdf_sha256": document["sha256"],
                "dpi": args.dpi,
                "pages": {},
            }
            if manifest_path.is_file() and not args.force:
                try:
                    old = json.loads(manifest_path.read_text(encoding="utf-8"))
                    if old.get("schema_version") == ALGORITHM_VERSION and old.get("source_pdf_sha256") == document["sha256"] and old.get("dpi") == args.dpi:
                        manifest = old
                except Exception:
                    pass

            for page_number in selected[document_id]:
                try:
                    page_meta, page_image_path, page_metadata_path = load_page_inputs(document, page_number)
                    page = pdf[page_number - 1]
                    candidates, diagnostics = make_candidates(
                        page,
                        args.gap_points,
                        args.label_padding_points,
                        args.crop_padding_points,
                        args.min_area_points2,
                        args.min_dimension_points,
                    )
                    page_dir = doc_regions_root / f"page_{page_number:04d}"
                    page_dir.mkdir(parents=True, exist_ok=True)
                    region_records = []

                    for candidate in candidates:
                        region_id = stable_region_id(document_id, page_number, candidate, document["sha256"])
                        sequence = candidate["region_sequence"]
                        crop_path = page_dir / f"region_{sequence:03d}_{region_id}.png"
                        region_meta_path = page_dir / f"region_{sequence:03d}_{region_id}.json"
                        reusable = False
                        if not args.force and crop_path.is_file() and region_meta_path.is_file():
                            try:
                                old_meta = json.loads(region_meta_path.read_text(encoding="utf-8"))
                                reusable = (
                                    old_meta.get("algorithm_version") == ALGORITHM_VERSION
                                    and old_meta.get("source_pdf_sha256") == document["sha256"]
                                    and old_meta.get("full_page_image_sha256") == page_meta["render"]["image_sha256"]
                                    and old_meta.get("crop_sha256") == sha256_file(crop_path)
                                )
                            except Exception:
                                reusable = False

                        if reusable:
                            old_meta = json.loads(region_meta_path.read_text(encoding="utf-8"))
                            crop_hash = old_meta["crop_sha256"]
                            crop_width = int(old_meta["crop_width_px"])
                            crop_height = int(old_meta["crop_height_px"])
                            resumed = True
                        else:
                            crop_bytes, crop_width, crop_height = render_region_crop(pymupdf, page, candidate, args.dpi)
                            crop_hash = sha256_bytes(crop_bytes)
                            atomic_write_bytes(crop_path, crop_bytes)
                            region_meta = {
                                "algorithm_version": ALGORITHM_VERSION,
                                "document_id": document_id,
                                "document_filename": document["filename"],
                                "source_pdf_path": relative_to_project(document["pdf_path"]),
                                "source_pdf_sha256": document["sha256"],
                                "pdf_page_number": page_number,
                                "page_index_zero_based": page_number - 1,
                                "full_page_image_path": relative_to_project(page_image_path),
                                "full_page_metadata_path": relative_to_project(page_metadata_path),
                                "full_page_image_sha256": page_meta["render"]["image_sha256"],
                                "dpi": args.dpi,
                                "colorspace": "RGB",
                                "alpha": False,
                                "region_id": region_id,
                                "region_sequence": sequence,
                                "region_type_hint": candidate["region_type_hint"],
                                "bbox_visual_points": candidate["bbox_visual_points"],
                                "bbox_crop_points": candidate["bbox_crop_points"],
                                "visual_area_points2": candidate["visual_area_points2"],
                                "page_area_ratio": candidate["page_area_ratio"],
                                "crop_width_px": crop_width,
                                "crop_height_px": crop_height,
                                "crop_path": relative_to_project(crop_path),
                                "crop_sha256": crop_hash,
                                "vector_drawing_indices": candidate["vector_drawing_indices"],
                                "image_placement_indices": candidate["image_placement_indices"],
                                "attached_text_blocks": candidate["attached_text_blocks"],
                                "primitive_count": candidate["primitive_count"],
                                "primitives": candidate["primitives"],
                                "created_at": utc_now(),
                            }
                            atomic_write_json(region_meta_path, region_meta)
                            resumed = False

                        record = {
                            "region_id": region_id,
                            "region_sequence": sequence,
                            "region_type_hint": candidate["region_type_hint"],
                            "bbox_crop_points": candidate["bbox_crop_points"],
                            "crop_path": relative_to_project(crop_path),
                            "metadata_path": relative_to_project(region_meta_path),
                            "crop_sha256": crop_hash,
                            "width_px": crop_width,
                            "height_px": crop_height,
                            "primitive_count": candidate["primitive_count"],
                            "resumed": resumed,
                        }
                        region_records.append(record)
                        review_rows.append({"document_id": document_id, "pdf_page_number": page_number, **record})

                    page_record = {
                        "status": "completed",
                        "pdf_page_number": page_number,
                        "full_page_image_path": relative_to_project(page_image_path),
                        "full_page_metadata_path": relative_to_project(page_metadata_path),
                        "full_page_image_sha256": page_meta["render"]["image_sha256"],
                        "region_count": len(region_records),
                        "diagnostics": diagnostics,
                        "regions": region_records,
                        "source_pdf_sha256": document["sha256"],
                    }
                    page_manifest_path = page_dir / "page_regions.json"
                    atomic_write_json(page_manifest_path, page_record)
                    manifest["pages"][str(page_number)] = {
                        "status": "completed",
                        "region_count": len(region_records),
                        "page_manifest_path": relative_to_project(page_manifest_path),
                        "full_page_image_sha256": page_meta["render"]["image_sha256"],
                    }
                    report["page_results"].append({
                        "document_id": document_id,
                        "pdf_page_number": page_number,
                        "region_count": len(region_records),
                        "diagnostics": diagnostics,
                    })
                    print(f"PROCESSED {document_id} page {page_number}: {len(region_records)} candidate regions | primitives={diagnostics['visual_primitives_accepted']}")
                except Exception as exc:
                    report["failures"].append({
                        "document_id": document_id,
                        "pdf_page_number": page_number,
                        "error_type": type(exc).__name__,
                        "error": str(exc),
                    })
                    print(f"FAILED {document_id} page {page_number}: {type(exc).__name__}: {exc}", file=sys.stderr)

            manifest["updated_at"] = utc_now()
            atomic_write_json(manifest_path, manifest)

        report["finished_at"] = utc_now()
        report["pages_requested"] = sum(len(pages) for pages in selected.values())
        report["pages_processed"] = len(report["page_results"])
        report["regions_detected"] = sum(row["region_count"] for row in report["page_results"])
        report["failures_count"] = len(report["failures"])
        report["status"] = "completed" if not report["failures"] else "partial"
        run_dir = OUTPUT_ROOT / "region_detection_runs"
        run_dir.mkdir(parents=True, exist_ok=True)
        report_path = run_dir / f"region_detection_{run_id}.json"
        atomic_write_json(report_path, report)
        review_path = write_review_html(OUTPUT_ROOT, review_rows, run_id)

        print("=" * 78)
        print(f"REGION DETECTION STATUS: {report['status'].upper()}")
        print(f"Pages requested:          {report['pages_requested']}")
        print(f"Pages processed:          {report['pages_processed']}")
        print(f"Candidate regions:        {report['regions_detected']}")
        print(f"Failures:                 {report['failures_count']}")
        print(f"Run report:               {report_path}")
        print(f"Visual review HTML:       {review_path}")
        print("Registry database:        UNCHANGED")
        print("Original PDFs:            UNCHANGED")
        print("Full-page renders:        UNCHANGED")
        print("V1 extraction:            UNCHANGED")
        print("Qdrant:                   UNCHANGED")
        print("=" * 78)
        return 0 if not report["failures"] else 2

    finally:
        for pdf in handles.values():
            try:
                pdf.close()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
