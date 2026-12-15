from __future__ import annotations
import argparse
from collections import Counter
from pathlib import Path
from typing import Any

from . import config
from .common import load_json, resolve_project_path, write_json, write_jsonl

ELIGIBLE_ROLES = {
    "raster_visual_candidate",
    "mixed_diagram_or_illustration_candidate",
    "vector_diagram_or_illustration_candidate",
    "chart_or_graph_candidate",
}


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
    docs = sorted(config.RENDER_FIRST_DIR.glob("DOC_*"))
    for doc_dir in docs:
        manifest_path = doc_dir / "visual_region_analysis_v1" / "analysis_manifest.json"
        if not manifest_path.exists():
            skipped["analysis_manifest_missing"] += 1
            continue
        manifest = load_json(manifest_path)
        document_id = manifest.get("document_id") or doc_dir.name
        source_sha = manifest.get("source_pdf_sha256")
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
                canonical_path = config.CANONICAL_DIR / document_id / f"page_{pdf_page:04d}.json"
                canonical_text = ""
                canonical_sha = None
                if canonical_path.exists():
                    canonical = load_json(canonical_path)
                    canonical_text = (canonical.get("content") or {}).get("text") or ""
                    canonical_sha = (canonical.get("document") or {}).get("sha256")
                if canonical_sha and source_sha and canonical_sha != source_sha:
                    skipped["canonical_source_hash_mismatch"] += 1
                    continue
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
                        "analysis_id": analysis.get("analysis_id"),
                        "native_text_character_count": role_info.get("native_text_character_count"),
                        "page_context": page_context[:1800],
                        "status": "pending_targeted_ocr",
                    })

                if not routing["queue_for_visual"]:
                    if routing["queue_for_ocr"]:
                        skipped["routed_to_targeted_ocr_only"] += 1
                    else:
                        skipped[f"not_vlm_role:{role}"] += 1
                    continue

                if routing["queue_for_ocr"]:
                    skipped["dual_routed_to_targeted_ocr_and_vlm"] += 1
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
        "dual_routed_regions": skipped.get("dual_routed_to_targeted_ocr_and_vlm", 0),
        "ocr_only_regions": skipped.get("routed_to_targeted_ocr_only", 0),
        "jobs_by_role": dict(Counter(j["candidate_visual_role"] for j in jobs)),
        "missing_crop_paths": sum(1 for j in jobs if not j.get("crop_path") or not Path(j["crop_path"]).is_file()),
        "skipped": dict(skipped),
        "output": str(config.VISUAL_JOBS),
        "ocr_output": str(config.OCR_JOBS),
        "policy": "OCR and VLM routing are independent: OCR-needed regions are queued for OCR and remain queued for Qwen when their visual role is eligible; native PDF text is retained as separate context; this step performs no OCR and no VLM calls.",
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
