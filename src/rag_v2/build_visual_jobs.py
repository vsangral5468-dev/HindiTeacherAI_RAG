from __future__ import annotations
import argparse
import hashlib
from collections import Counter
from pathlib import Path
from typing import Any

from . import config
from .common import load_json, resolve_project_path, write_json, write_jsonl
from src.render_first_v2.common import safe_document_folder_name

ELIGIBLE_ROLES = {
    "raster_visual_candidate",
    "mixed_diagram_or_illustration_candidate",
    "vector_diagram_or_illustration_candidate",
    "chart_or_graph_candidate",
}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def build_full_page_fallback_job(
    document_id: str,
    document_filename: str,
    source_sha: str | None,
    pdf_page: int,
    render_manifest: dict[str, Any] | None,
    page_context: str,
) -> tuple[dict[str, Any] | None, str]:
    """Build a Qwen job from a verified full-page render when no region is eligible."""
    if not source_sha:
        return None, "source_hash_missing"
    if not isinstance(render_manifest, dict):
        return None, "render_manifest_missing"
    if render_manifest.get("source_pdf_sha256") != source_sha:
        return None, "source_hash_mismatch"

    page_record = (render_manifest.get("pages") or {}).get(str(pdf_page))
    if not isinstance(page_record, dict) or page_record.get("status") != "completed":
        return None, "page_render_missing"

    image_path = resolve_project_path(config.PROJECT_ROOT, page_record.get("image_path"))
    metadata_path = resolve_project_path(config.PROJECT_ROOT, page_record.get("metadata_path"))
    if not image_path or not image_path.is_file() or not metadata_path or not metadata_path.is_file():
        return None, "render_artifact_missing"

    try:
        metadata = load_json(metadata_path)
        render = metadata.get("render") or {}
        actual_image_sha = _sha256_file(image_path)
    except (OSError, ValueError, TypeError):
        return None, "render_artifact_invalid"

    try:
        metadata_page = int(metadata.get("pdf_page_number", -1))
    except (TypeError, ValueError):
        return None, "render_metadata_identity_mismatch"
    if (
        metadata.get("document_id") != document_id
        or metadata_page != pdf_page
        or metadata.get("source_pdf_sha256") != source_sha
        or render_manifest.get("document_id") not in (None, document_id)
    ):
        return None, "render_metadata_identity_mismatch"

    expected_image_sha = page_record.get("image_sha256")
    if (
        not expected_image_sha
        or actual_image_sha != expected_image_sha
        or actual_image_sha != render.get("image_sha256")
    ):
        return None, "render_image_hash_mismatch"

    return {
        "job_id": f"{document_id}:p{pdf_page:04d}:fullpage",
        "document_id": document_id,
        "document_filename": metadata.get("document_filename") or document_filename,
        "source_pdf_sha256": source_sha,
        "pdf_page_number": pdf_page,
        "page_index_zero_based": pdf_page - 1,
        "region_id": "fullpage",
        "region_sequence": 0,
        "candidate_visual_role": "full_page_fallback",
        "classification_strength": "fallback",
        "classification_is_heuristic": False,
        "native_text_character_count": len(page_context),
        "ocr_may_be_needed": False,
        "crop_path": str(image_path),
        "crop_sha256": actual_image_sha,
        "analysis_path": str(metadata_path),
        "analysis_id": None,
        "geometry": {
            "scope": "full_page",
            "page_rect_points": metadata.get("page_rect_points"),
            "image_width_px": render.get("image_width_px"),
            "image_height_px": render.get("image_height_px"),
            "dpi": render.get("dpi"),
        },
        "native_text_association": {
            "source": "canonical_page_text",
            "context_character_count": len(page_context),
        },
        "page_context": page_context[:3000],
        "visual_scope": "full_page",
        "status": "pending",
    }, "ok"


def route_region(role: str, ocr_may_be_needed: bool) -> dict[str, bool]:
    """Return independent OCR and VLM routing decisions for one visual region.

    OCR and visual interpretation are complementary evidence paths. A region
    that needs OCR must not be excluded from Qwen when its role is VLM-eligible.
    """
    return {
        "queue_for_visual": role in ELIGIBLE_ROLES,
        "queue_for_ocr": bool(ocr_may_be_needed),
    }


def build() -> dict[str, Any]:
    config.ensure_dirs()
    jobs = []
    ocr_jobs = []
    skipped = Counter()
    dual_routed_regions = 0
    ocr_only_regions = 0
    full_page_fallbacks = 0
    docs = sorted(path for path in config.RENDER_FIRST_DIR.iterdir() if path.is_dir()) if config.RENDER_FIRST_DIR.is_dir() else []
    for doc_dir in docs:
        manifest_path = doc_dir / "visual_region_analysis_v1" / "analysis_manifest.json"
        if not manifest_path.exists():
            skipped["analysis_manifest_missing"] += 1
            continue
        manifest = load_json(manifest_path)
        document_id = manifest.get("document_id") or doc_dir.name
        source_sha = manifest.get("source_pdf_sha256")
        render_manifest_path = doc_dir / "manifest.json"
        render_manifest = load_json(render_manifest_path) if render_manifest_path.is_file() else None
        page_manifest = manifest.get("pages") or {}
        for page_key, page_status in page_manifest.items():
            if page_status.get("status") != "completed":
                skipped["page_analysis_not_completed"] += int(page_status.get("region_count") or 0)
                continue
            page_analysis_path = resolve_project_path(config.PROJECT_ROOT, page_status.get("page_analysis_path"))
            if not page_analysis_path or not page_analysis_path.is_file():
                skipped["page_analysis_missing"] += 1
                continue
            page_analysis = load_json(page_analysis_path)
            pdf_page = int(page_analysis.get("pdf_page_number") or page_key)
            visual_jobs_before_page = len(jobs)

            # Stable IDs (for example sha256:<digest>) are database identities,
            # not Windows paths. Use the same sanitized folder as render_first_v2.
            canonical_path = (
                config.CANONICAL_DIR
                / safe_document_folder_name(document_id)
                / f"page_{pdf_page:04d}.json"
            )
            canonical_text = ""
            canonical_sha = None
            if canonical_path.exists():
                canonical = load_json(canonical_path)
                canonical_text = (canonical.get("content") or {}).get("text") or ""
                canonical_sha = (canonical.get("document") or {}).get("sha256")
            if canonical_sha and source_sha and canonical_sha != source_sha:
                skipped["canonical_source_hash_mismatch"] += 1
                continue

            for region in page_analysis.get("regions") or []:
                region_id = region.get("region_id")
                analysis_path = resolve_project_path(config.PROJECT_ROOT, region.get("analysis_path"))
                if not analysis_path or not analysis_path.is_file():
                    skipped["region_analysis_missing"] += 1
                    continue
                analysis = load_json(analysis_path)
                if analysis.get("document_id") != document_id or int(analysis.get("pdf_page_number", -1)) != pdf_page:
                    skipped["identity_mismatch"] += 1
                    continue
                role_info = analysis.get("heuristic_classification") or {}
                role = role_info.get("candidate_visual_role") or region.get("candidate_visual_role") or "unknown"
                analysis_sha = analysis.get("source_pdf_sha256")
                if source_sha and analysis_sha != source_sha:
                    skipped["source_hash_mismatch"] += 1
                    continue
                crop_path = resolve_project_path(config.PROJECT_ROOT, analysis.get("crop_path") or region.get("crop_path"))
                text_assoc = analysis.get("text_association") or {}
                page_context = (text_assoc.get("inside_text") or "").strip()
                nearby = (text_assoc.get("nearby_context_text") or "").strip()
                if not page_context:
                    page_context = canonical_text[:1800]
                if nearby:
                    page_context = (page_context + "\n\nNearby page text:\n" + nearby).strip()
                routing = route_region(role, role_info.get("ocr_may_be_needed", False))
                if routing["queue_for_ocr"]:
                    ocr_jobs.append({
                        "job_id": f"{document_id}:p{pdf_page:04d}:r{region_id}:ocr",
                        "document_id": document_id,
                        "document_filename": analysis.get("document_filename"),
                        "source_pdf_sha256": source_sha,
                        "pdf_page_number": pdf_page,
                        "region_id": region_id,
                        "candidate_visual_role": role,
                        "crop_path": str(crop_path) if crop_path else None,
                        "crop_sha256": analysis.get("crop_sha256"),
                        "analysis_path": str(analysis_path),
                        "analysis_sha256": _sha256_file(analysis_path),
                        "analysis_id": analysis.get("analysis_id"),
                        "region_sequence": analysis.get("region_sequence"),
                        "native_text_character_count": role_info.get("native_text_character_count"),
                        "page_context": page_context[:1800],
                        "status": "pending_targeted_ocr",
                    })

                if not routing["queue_for_visual"]:
                    if routing["queue_for_ocr"]:
                        ocr_only_regions += 1
                    else:
                        skipped[f"not_vlm_role:{role}"] += 1
                    continue

                if routing["queue_for_ocr"]:
                    dual_routed_regions += 1
                jobs.append({
                    "job_id": f"{document_id}:p{pdf_page:04d}:r{region_id}",
                    "document_id": document_id,
                    "document_filename": analysis.get("document_filename"),
                    "source_pdf_sha256": analysis.get("source_pdf_sha256") or source_sha,
                    "pdf_page_number": pdf_page,
                    "page_index_zero_based": analysis.get("page_index_zero_based"),
                    "region_id": region_id,
                    "region_sequence": analysis.get("region_sequence"),
                    "candidate_visual_role": role,
                    "classification_strength": role_info.get("classification_strength"),
                    "classification_is_heuristic": role_info.get("classification_is_heuristic", True),
                    "native_text_character_count": role_info.get("native_text_character_count"),
                    "ocr_may_be_needed": role_info.get("ocr_may_be_needed"),
                    "crop_path": str(crop_path) if crop_path else None,
                    "crop_sha256": analysis.get("crop_sha256"),
                    "analysis_path": str(analysis_path),
                    "analysis_id": analysis.get("analysis_id"),
                    "geometry": analysis.get("geometry"),
                    "native_text_association": text_assoc,
                    "page_context": page_context[:3000],
                    "status": "pending",
                })

            # If no region on this page is eligible for Qwen, use the verified
            # full-page render. This recovers scanned pages and figures missed
            # by geometric region detection without replacing the original detector.
            if len(jobs) == visual_jobs_before_page:
                fallback_job, fallback_status = build_full_page_fallback_job(
                    document_id,
                    str(manifest.get("document_filename") or doc_dir.name),
                    source_sha,
                    pdf_page,
                    render_manifest,
                    canonical_text,
                )
                if fallback_job is not None:
                    jobs.append(fallback_job)
                    full_page_fallbacks += 1
                else:
                    skipped[f"full_page_fallback_{fallback_status}"] += 1

    # Mixed/vector/chart records first, then raster; stable order after priority.
    priority = {
        "chart_or_graph_candidate": 100,
        "mixed_diagram_or_illustration_candidate": 95,
        "vector_diagram_or_illustration_candidate": 90,
        "raster_visual_candidate": 80,
    }
    jobs.sort(key=lambda j: (-priority.get(j["candidate_visual_role"], 0), j["document_id"], j["pdf_page_number"], j["region_sequence"] or 0))
    write_jsonl(config.VISUAL_JOBS, jobs)
    write_jsonl(config.OCR_JOBS, ocr_jobs)
    report = {
        "schema_version": "rag-visual-jobs-v1.0",
        "jobs": len(jobs),
        "targeted_ocr_jobs": len(ocr_jobs),
        "dual_routed_regions": dual_routed_regions,
        "ocr_only_regions": ocr_only_regions,
        "full_page_fallback_jobs": full_page_fallbacks,
        "jobs_by_role": dict(Counter(j["candidate_visual_role"] for j in jobs)),
        "missing_crop_paths": sum(1 for j in jobs if not j.get("crop_path") or not Path(j["crop_path"]).is_file()),
        "skipped": dict(skipped),
        "output": str(config.VISUAL_JOBS),
        "ocr_output": str(config.OCR_JOBS),
        "policy": "OCR and VLM routing are independent; OCR-needed regions remain queued for Qwen when eligible. Pages with no eligible visual regions receive a source-hash-verified full-page Qwen fallback when a completed render is available. Native PDF text is retained as context; this step performs no OCR and no VLM calls.",
    }
    write_json(config.REPORT_DIR / "visual_job_report.json", report)
    print("========== RAG V2 VISUAL JOB QUEUE ==========")
    print("VLM jobs:", len(jobs))
    print("Targeted OCR jobs:", len(ocr_jobs))
    print("By role:", report["jobs_by_role"])
    print("Missing crop paths:", report["missing_crop_paths"])
    print("Skipped:", report["skipped"])
    print("VLM queue:", config.VISUAL_JOBS)
    print("OCR queue:", config.OCR_JOBS)
    return report


if __name__ == "__main__":
    build()
