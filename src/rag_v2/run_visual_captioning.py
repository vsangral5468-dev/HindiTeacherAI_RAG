from __future__ import annotations
import argparse
import base64
import hashlib
import json
import mimetypes
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config
from .common import load_json, read_jsonl, write_json
from src.render_first_v2.common import safe_document_folder_name

PROMPT_VERSION = "qwen-visual-evidence-v1.1-qwen3.5-9b"

SYSTEM_PROMPT = """You are a careful visual-evidence extractor for a school textbook RAG system.
Describe only what is visibly supported by the supplied crop and the explicitly supplied page text.
Do not invent labels, objects, arrows, values, or causal relationships. Separate what is visible from scientific interpretation.
Do not provide hidden reasoning or a chain of thought. Return one compact valid JSON object only."""

USER_TEMPLATE = """/no_think
Analyze this textbook {visual_target}. Return a JSON object with exactly these keys:
{{
  "visual_summary": "2-4 concise sentences describing what is visibly shown",
  "objects": ["visible objects/components"],
  "observed_labels": ["labels or text actually readable in the image"],
  "relationships": ["visible spatial, directional, or process relationships"],
  "scientific_explanation": "brief explanation supported by the image and page context; state when context is needed",
  "uncertainties": ["details that are unclear or cannot be confirmed"]
}}

Document: {document_filename}
Document ID: {document_id}
PDF page: {pdf_page_number}
Region ID: {region_id}
Candidate role (heuristic, not ground truth): {candidate_visual_role}

Nearby selectable page text (context only; do not claim every word is printed inside the crop):
{page_context}

Keep the response compact. Use empty arrays rather than guessing. Do not include Markdown fences."""


def _content_text(message: dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
        return "\n".join(parts).strip()
    return ""


def _parse_json(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    try:
        value = json.loads(cleaned)
        return value if isinstance(value, dict) else None
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start >= 0 and end > start:
            try:
                value = json.loads(cleaned[start:end + 1])
                return value if isinstance(value, dict) else None
            except json.JSONDecodeError:
                return None
    return None


def _build_user_prompt(job: dict[str, Any]) -> str:
    return USER_TEMPLATE.format_map({
        "document_filename": job.get("document_filename") or "unknown",
        "document_id": job["document_id"],
        "pdf_page_number": job["pdf_page_number"],
        "region_id": job["region_id"],
        "visual_target": "page as a whole" if job.get("visual_scope") == "full_page" else "visual region",
        "candidate_visual_role": job.get("candidate_visual_role", "unknown"),
        "page_context": (job.get("page_context") or "[No selectable page text available]")[:1800],
    })


def _post_image(image_path: Path, job: dict[str, Any], timeout: int) -> dict[str, Any]:
    mime = mimetypes.guess_type(image_path.name)[0] or "image/png"
    image64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    prompt = _build_user_prompt(job)
    body = {
        "model": config.VISION_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image64}"}},
            ]},
        ],
        "temperature": 0.1,
        "max_tokens": 1000,
        "stream": False,
        "reasoning_effort": "none",
    }
    request = urllib.request.Request(
        config.LLAMA_CHAT_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _normalise_visual(parsed: dict[str, Any]) -> dict[str, Any]:
    keys = ["visual_summary", "objects", "observed_labels", "relationships", "scientific_explanation", "uncertainties"]
    out: dict[str, Any] = {}
    for key in keys:
        value = parsed.get(key)
        if key in {"objects", "observed_labels", "relationships", "uncertainties"}:
            if isinstance(value, str):
                value = [value]
            out[key] = [str(x).strip() for x in (value or []) if str(x).strip()] if isinstance(value, list) else []
        else:
            out[key] = str(value or "").strip()
    if not out["visual_summary"]:
        raise ValueError("visual_summary is missing")
    return out


def _output_path(job: dict[str, Any]) -> Path:
    safe_doc_id = safe_document_folder_name(job["document_id"])
    return (
        config.VISUAL_EVIDENCE_DIR
        / safe_doc_id
        / f"page_{int(job['pdf_page_number']):04d}"
        / f"region_{job['region_id']}.json"
    )


def _is_matching_complete(job: dict[str, Any]) -> bool:
    path = _output_path(job)
    if not path.exists():
        return False
    try:
        existing = load_json(path)
        return (
            existing.get("status") == "complete" and
            existing.get("crop_sha256") == job.get("crop_sha256") and
            existing.get("prompt_version") == PROMPT_VERSION and
            existing.get("configured_model", existing.get("model")) == config.VISION_MODEL
        )
    except Exception:
        return False


def _select_pending_jobs(jobs: list[dict[str, Any]], limit: int | None,
                         document_id: str | None = None,
                         page: int | None = None) -> tuple[list[dict[str, Any]], int, int]:
    """Apply the limit to PENDING jobs, not the first N queue rows.

    Returns (pending_jobs_to_run, already_complete_in_scope, matching_jobs_in_scope).
    This makes repeated --limit batches advance through the queue safely.
    """
    scoped = []
    for job in jobs:
        if document_id and job.get("document_id") != document_id:
            continue
        if page is not None and int(job.get("pdf_page_number", -1)) != page:
            continue
        scoped.append(job)
    complete_count = sum(1 for job in scoped if _is_matching_complete(job))
    pending = [job for job in scoped if not _is_matching_complete(job)]
    if limit is not None:
        pending = pending[:limit]
    return pending, complete_count, len(scoped)


def process(limit: int | None, document_id: str | None, page: int | None,
            timeout: int, dry_run: bool = False) -> dict[str, Any]:
    if not config.VISUAL_JOBS.exists():
        raise FileNotFoundError(f"Visual job queue missing: {config.VISUAL_JOBS}. Run build_visual_jobs first.")
    jobs = read_jsonl(config.VISUAL_JOBS)
    selected, existing_count, scoped_count = _select_pending_jobs(jobs, limit, document_id, page)
    if not scoped_count:
        raise RuntimeError("No visual jobs matched the requested filters.")

    if dry_run:
        report = {
            "schema_version": "rag-visual-run-v1.1",
            "matching_jobs_in_scope": scoped_count,
            "already_complete_matching_crop": existing_count,
            "pending_jobs_in_scope": scoped_count - existing_count,
            "pending_jobs_selected": len(selected),
            "limit_applies_to": "pending_jobs_only",
            "dry_run": True,
        }
        print("========== QWEN VISUAL QUEUE PREVIEW ==========")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return report

    if not selected:
        report = {
            "schema_version": "rag-visual-run-v1.1",
            "matching_jobs_in_scope": scoped_count,
            "already_complete_matching_crop": existing_count,
            "pending_jobs_in_scope": 0,
            "selected": 0,
            "results": {"complete": 0, "partial": 0, "failed": 0, "skipped_existing": existing_count},
            "records": [],
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        print("========== QWEN VISUAL BATCH SUMMARY ==========")
        print(json.dumps(report["results"], indent=2))
        print("No pending jobs in this scope.")
        return report

    results = {"complete": 0, "partial": 0, "failed": 0, "skipped_existing": existing_count}
    run_records = []
    print(f"Matching jobs: {scoped_count} | already complete: {existing_count} | selected pending: {len(selected)}")
    for index, job in enumerate(selected, 1):
        image_path = Path(job["crop_path"]) if job.get("crop_path") else None
        out_path = _output_path(job)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if not image_path or not image_path.is_file():
            record = {
                "schema_version": "rag-visual-evidence-v1.0", "status": "failed",
                "failure_reason": "crop_file_missing", "job": job,
                "processed_at": datetime.now(timezone.utc).isoformat(),
            }
            write_json(out_path, record)
            results["failed"] += 1
            run_records.append({"job_id": job["job_id"], "status": "failed", "output": str(out_path)})
            print(f"[{index}/{len(selected)}] FAIL crop missing: {job['job_id']}")
            continue

        started = time.perf_counter()
        try:
            image_bytes = image_path.read_bytes()
            actual_crop_sha = hashlib.sha256(image_bytes).hexdigest()
            if job.get("crop_sha256") and actual_crop_sha != job["crop_sha256"]:
                raise ValueError("crop_sha256_mismatch: image bytes differ from analyzed region")
            response = _post_image(image_path, job, timeout)
            choice = (response.get("choices") or [{}])[0]
            message = choice.get("message") or {}
            finish_reason = choice.get("finish_reason")
            content = _content_text(message)
            if finish_reason == "length" or not content:
                record = {
                    "schema_version": "rag-visual-evidence-v1.0", "status": "partial",
                    "failure_reason": "generation_truncated_or_no_final_content",
                    "finish_reason": finish_reason,
                    "final_content_length": len(content),
                    "reasoning_content_present": bool(message.get("reasoning_content")),
                    "job": job,
                    "model": response.get("model", config.VISION_MODEL),
                    "configured_model": config.VISION_MODEL,
                    "usage": response.get("usage"), "timings": response.get("timings"),
                    "processed_at": datetime.now(timezone.utc).isoformat(),
                }
                results["partial"] += 1
            else:
                parsed = _parse_json(content)
                if parsed is None:
                    raise ValueError("Model final content is not valid JSON")
                visual = _normalise_visual(parsed)
                record = {
                    "schema_version": "rag-visual-evidence-v1.0", "status": "complete",
                    "evidence_type": "model_visual_interpretation", "visual": visual,
                    "document_id": job["document_id"],
                    "document_filename": job.get("document_filename"),
                    "source_pdf_sha256": job.get("source_pdf_sha256"),
                    "pdf_page_number": job["pdf_page_number"],
                    "region_id": job["region_id"],
                    "visual_scope": job.get("visual_scope", "region"),
                    "crop_sha256": job.get("crop_sha256"),
                    "crop_path": job.get("crop_path"),
                    "analysis_path": job.get("analysis_path"),
                    "candidate_visual_role": job.get("candidate_visual_role"),
                    "classification_is_heuristic": job.get("classification_is_heuristic", True),
                    "native_text_association": job.get("native_text_association"),
                    "page_context": job.get("page_context"),
                    "model": response.get("model", config.VISION_MODEL),
                    "configured_model": config.VISION_MODEL,
                    "prompt_version": PROMPT_VERSION,
                    "finish_reason": finish_reason,
                    "usage": response.get("usage"), "timings": response.get("timings"),
                    "elapsed_seconds": round(time.perf_counter() - started, 3),
                    "processed_at": datetime.now(timezone.utc).isoformat(),
                    "indexing_policy": "Model-generated visual evidence only; never merge into native PDF text.",
                }
                results["complete"] += 1
            write_json(out_path, record)
            run_records.append({"job_id": job["job_id"], "status": record["status"], "output": str(out_path)})
            print(f"[{index}/{len(selected)}] {record['status'].upper()}: {job['job_id']} ({time.perf_counter()-started:.1f}s)")
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError, OSError, json.JSONDecodeError) as exc:
            record = {
                "schema_version": "rag-visual-evidence-v1.0", "status": "failed",
                "failure_reason": f"{type(exc).__name__}: {str(exc)[:500]}",
                "job": job, "processed_at": datetime.now(timezone.utc).isoformat(),
            }
            write_json(out_path, record)
            results["failed"] += 1
            run_records.append({"job_id": job["job_id"], "status": "failed", "output": str(out_path)})
            print(f"[{index}/{len(selected)}] FAILED: {job['job_id']} :: {exc}")

    report = {
        "schema_version": "rag-visual-run-v1.1",
        "matching_jobs_in_scope": scoped_count,
        "already_complete_matching_crop": existing_count,
        "pending_jobs_in_scope": scoped_count - existing_count,
        "selected": len(selected),
        "results": results, "records": run_records,
        "vision_endpoint": config.LLAMA_CHAT_URL, "vision_model": config.VISION_MODEL,
        "prompt_version": PROMPT_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "policy": "Only complete, parseable final responses are indexable; limits apply to pending jobs only.",
    }
    report_path = config.REPORT_DIR / f"visual_run_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    write_json(report_path, report)
    print("========== QWEN VISUAL BATCH SUMMARY ==========")
    print(json.dumps(results, indent=2))
    print("Batch report:", report_path)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Qwen on queued textbook visual crops in resumable batches.")
    parser.add_argument("--limit", type=int, default=3, help="Number of pending jobs to process (not total queue rows).")
    parser.add_argument("--all", action="store_true", help="Process all matching pending jobs.")
    parser.add_argument("--document-id")
    parser.add_argument("--page", type=int)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--dry-run", action="store_true", help="Preview pending jobs without calling Qwen.")
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be at least 1")
    process(None if args.all else args.limit, args.document_id, args.page, args.timeout, args.dry_run)
