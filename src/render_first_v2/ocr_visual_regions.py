from __future__ import annotations

import argparse
import gc
import json
import re
import sys
import traceback
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from common import (
    OUTPUT_ROOT,
    PROJECT_ROOT,
    atomic_write_json,
    load_registered_documents,
    relative_to_project,
    sha256_file,
    utc_now,
)

ENGINE_VERSION = "bodhan-region-ocr-v1.0"
ANALYSIS_VERSION = "visual-region-analysis-v1.0"
CHEMISTRY_ID = "DOC_CHEMISTRY_001"
ENGLISH_ID = "DOC_ENGLISH_001"
DOCUMENTS = {
    "all": [CHEMISTRY_ID, ENGLISH_ID],
    "chemistry": [CHEMISTRY_ID],
    "english": [ENGLISH_ID],
}
PILOT_PAGES = {CHEMISTRY_ID: [12, 4], ENGLISH_ID: [21]}
WORKSPACE_ROOT = PROJECT_ROOT.parent.parent
DEFAULT_MODEL_DIR = WORKSPACE_ROOT / "Models" / "BodhanIndicOCR"


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    try:
        with temp.open("w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
            stream.flush()
        temp.replace(path)
    finally:
        if temp.exists():
            temp.unlink(missing_ok=True)


def safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._") or "region"


def load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise TypeError(f"Expected JSON object: {path}")
    return data


def validate_document_pdf(document: dict[str, Any]) -> None:
    pdf_path = document["pdf_path"]
    if not pdf_path.is_file():
        raise FileNotFoundError(f"Registered PDF missing: {pdf_path}")
    actual = sha256_file(pdf_path)
    if actual != document["sha256"]:
        raise RuntimeError(f"PDF SHA-256 differs from registry: {document['filename']}")


def collect_targets(
    document: dict[str, Any],
    page_numbers: list[int],
    selection: str,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    doc_id = document["id"]
    analysis_root = OUTPUT_ROOT / doc_id / "visual_region_analysis_v1"
    manifest_path = analysis_root / "analysis_manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Visual-region analysis manifest missing: {manifest_path}")

    manifest = load_json(manifest_path)
    if manifest.get("schema_version") != ANALYSIS_VERSION:
        raise RuntimeError(f"Unexpected analysis schema for {doc_id}: {manifest.get('schema_version')}")
    if manifest.get("source_pdf_sha256") != document["sha256"]:
        raise RuntimeError(f"Analysis manifest source PDF hash mismatch: {doc_id}")

    targets: list[dict[str, Any]] = []
    counts = Counter()

    for page_number in page_numbers:
        page_record = manifest.get("pages", {}).get(str(page_number))
        if not page_record or page_record.get("status") != "completed":
            raise RuntimeError(f"Visual analysis page {doc_id} PDF page {page_number} is not completed")

        page_path = PROJECT_ROOT / page_record["page_analysis_path"]
        if not page_path.is_file():
            raise FileNotFoundError(f"Page analysis JSON missing: {page_path}")
        page_hash = sha256_file(page_path)
        if page_hash != page_record.get("page_analysis_sha256"):
            raise RuntimeError(f"Page analysis SHA-256 mismatch: {page_path}")

        page_data = load_json(page_path)
        if page_data.get("source_pdf_sha256") != document["sha256"]:
            raise RuntimeError(f"Page analysis source PDF hash mismatch: {page_path}")
        if int(page_data.get("pdf_page_number", -1)) != page_number:
            raise RuntimeError(f"PDF page number mismatch in {page_path}")

        page_regions = page_data.get("regions", [])
        expected = int(page_data.get("regions_expected", -1))
        if len(page_regions) != expected:
            raise RuntimeError(f"Region count mismatch in {page_path}: expected {expected}, found {len(page_regions)}")

        for page_region in page_regions:
            role = str(page_region.get("candidate_visual_role", "unclassified"))
            needs_ocr = bool(page_region.get("ocr_may_be_needed", False))
            counts["all_regions"] += 1
            counts[f"role:{role}"] += 1
            if needs_ocr:
                counts["ocr_recommended"] += 1

            selected = selection == "all" or (selection == "recommended" and needs_ocr)
            if not selected:
                continue

            analysis_path = PROJECT_ROOT / page_region["analysis_path"]
            if not analysis_path.is_file():
                raise FileNotFoundError(f"Region analysis JSON missing: {analysis_path}")
            analysis_hash = sha256_file(analysis_path)
            if analysis_hash != page_region.get("analysis_sha256"):
                raise RuntimeError(f"Region analysis SHA-256 mismatch: {analysis_path}")
            analysis = load_json(analysis_path)
            if analysis.get("source_pdf_sha256") != document["sha256"]:
                raise RuntimeError(f"Region analysis source PDF hash mismatch: {analysis_path}")
            if int(analysis.get("pdf_page_number", -1)) != page_number:
                raise RuntimeError(f"Region analysis PDF page mismatch: {analysis_path}")

            crop_path = PROJECT_ROOT / page_region["crop_path"]
            if not crop_path.is_file():
                raise FileNotFoundError(f"Region crop missing: {crop_path}")
            crop_hash = sha256_file(crop_path)
            if crop_hash != page_region.get("crop_sha256") or crop_hash != analysis.get("crop_sha256"):
                raise RuntimeError(f"Region crop SHA-256 mismatch: {crop_path}")

            region_id = str(page_region.get("region_id") or analysis.get("region_id") or "unknown")
            region_sequence = int(page_region.get("region_sequence", analysis.get("region_sequence", 0)) or 0)
            targets.append({
                "document_id": doc_id,
                "document_filename": document["filename"],
                "pdf_path": str(document["pdf_path"]),
                "source_pdf_sha256": document["sha256"],
                "pdf_page_number": page_number,
                "region_id": region_id,
                "region_sequence": region_sequence,
                "candidate_visual_role": role,
                "ocr_may_be_needed": needs_ocr,
                "crop_path": relative_to_project(crop_path),
                "crop_absolute_path": crop_path,
                "crop_sha256": crop_hash,
                "analysis_path": relative_to_project(analysis_path),
                "analysis_sha256": analysis_hash,
                "analysis_id": analysis.get("analysis_id"),
                "geometry": analysis.get("geometry", {}),
                "text_association": analysis.get("text_association", {}),
            })

    return targets, dict(counts)


def queue_document_ids(queue_path: Path) -> list[str]:
    """Return stable, unique document IDs represented in a RAG OCR queue."""
    if not queue_path.is_file():
        raise FileNotFoundError(f"RAG OCR job queue missing: {queue_path}")
    document_ids: list[str] = []
    seen: set[str] = set()
    with queue_path.open("r", encoding="utf-8-sig") as stream:
        for line_no, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid OCR queue JSON at {queue_path}:{line_no}") from exc
            if not isinstance(row, dict):
                raise TypeError(f"OCR queue row {line_no} must be an object")
            doc_id = str(row.get("document_id") or "").strip()
            if not doc_id:
                raise ValueError(f"OCR queue row {line_no} has no document_id")
            if doc_id not in seen:
                seen.add(doc_id)
                document_ids.append(doc_id)
    return document_ids


def _resolve_project_file(raw_path: str, label: str) -> Path:
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = PROJECT_ROOT / raw_path.replace("\\", "/")
    resolved = candidate.resolve()
    try:
        resolved.relative_to(PROJECT_ROOT.resolve())
    except ValueError as exc:
        raise RuntimeError(f"{label} path escapes the project root: {raw_path}") from exc
    return resolved


def collect_queued_targets(
    queue_path: Path,
    documents: dict[str, dict[str, Any]],
    selected_pages: dict[str, list[int]],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, int]]]:
    """Load RAG V2 OCR jobs and revalidate every source, analysis and crop before OCR."""
    if not queue_path.is_file():
        raise FileNotFoundError(f"RAG OCR job queue missing: {queue_path}")

    page_scope = {doc_id: set(pages) for doc_id, pages in selected_pages.items()}
    counts: dict[str, Counter] = {doc_id: Counter() for doc_id in documents}
    targets: list[dict[str, Any]] = []

    with queue_path.open("r", encoding="utf-8-sig") as stream:
        for line_no, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            try:
                job = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid OCR queue JSON at {queue_path}:{line_no}") from exc
            if not isinstance(job, dict):
                raise TypeError(f"OCR queue row {line_no} must be an object")

            doc_id = str(job.get("document_id") or "")
            if doc_id not in documents:
                continue
            try:
                page_number = int(job.get("pdf_page_number"))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"OCR queue row {line_no} has an invalid page number") from exc
            if page_number not in page_scope.get(doc_id, set()):
                continue

            document = documents[doc_id]
            counts[doc_id]["all_regions"] += 1
            counts[doc_id]["ocr_recommended"] += 1

            if job.get("source_pdf_sha256") != document["sha256"]:
                raise RuntimeError(f"OCR queue source hash mismatch: {doc_id} page {page_number}")
            if job.get("status") != "pending_targeted_ocr":
                raise RuntimeError(f"OCR queue row {line_no} is not a pending targeted OCR job")

            region_id = str(job.get("region_id") or "")
            if not region_id:
                raise ValueError(f"OCR queue row {line_no} has no region_id")

            analysis_path = _resolve_project_file(str(job.get("analysis_path") or ""), "analysis")
            crop_path = _resolve_project_file(str(job.get("crop_path") or ""), "crop")
            if not analysis_path.is_file() or not crop_path.is_file():
                raise FileNotFoundError(f"OCR queue row {line_no} references a missing analysis or crop")

            analysis_hash = sha256_file(analysis_path)
            if not job.get("analysis_sha256") or analysis_hash != job["analysis_sha256"]:
                raise RuntimeError(f"OCR queue analysis SHA-256 mismatch: {analysis_path}")
            analysis = load_json(analysis_path)
            if (
                analysis.get("document_id") != doc_id
                or int(analysis.get("pdf_page_number", -1)) != page_number
                or analysis.get("source_pdf_sha256") != document["sha256"]
                or str(analysis.get("region_id") or "") != region_id
            ):
                raise RuntimeError(f"OCR queue analysis identity mismatch: {analysis_path}")
            if job.get("analysis_id") and analysis.get("analysis_id") != job["analysis_id"]:
                raise RuntimeError(f"OCR queue analysis_id mismatch: {analysis_path}")

            crop_hash = sha256_file(crop_path)
            if (
                not job.get("crop_sha256")
                or crop_hash != job["crop_sha256"]
                or crop_hash != analysis.get("crop_sha256")
            ):
                raise RuntimeError(f"OCR queue crop SHA-256 mismatch: {crop_path}")

            region_sequence = int(
                analysis.get("region_sequence", job.get("region_sequence", 0)) or 0
            )
            targets.append({
                "document_id": doc_id,
                "document_filename": job.get("document_filename") or document["filename"],
                "pdf_path": str(document["pdf_path"]),
                "source_pdf_sha256": document["sha256"],
                "pdf_page_number": page_number,
                "region_id": region_id,
                "region_sequence": region_sequence,
                "candidate_visual_role": job.get("candidate_visual_role") or "unclassified",
                "ocr_may_be_needed": True,
                "crop_path": relative_to_project(crop_path),
                "crop_absolute_path": crop_path,
                "crop_sha256": crop_hash,
                "analysis_path": relative_to_project(analysis_path),
                "analysis_sha256": analysis_hash,
                "analysis_id": analysis.get("analysis_id"),
                "geometry": analysis.get("geometry", {}),
                "text_association": analysis.get("text_association", {}),
            })

    return targets, {doc_id: dict(value) for doc_id, value in counts.items()}


def output_paths(target: dict[str, Any]) -> tuple[Path, Path]:
    base = OUTPUT_ROOT / target["document_id"] / "visual_region_ocr_v1" / "pages" / f"page_{target['pdf_page_number']:04d}"
    stem = f"region_{target['region_sequence']:03d}_{safe_name(target['region_id'])}"
    return base / f"{stem}.ocr.json", base / f"{stem}.md"


def load_existing(path: Path, target: dict[str, Any], model_dir: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        record = load_json(path)
        if (
            record.get("engine_version") == ENGINE_VERSION
            and record.get("source_pdf_sha256") == target["source_pdf_sha256"]
            and record.get("crop_sha256") == target["crop_sha256"]
            and record.get("analysis_sha256") == target["analysis_sha256"]
            and record.get("model_dir") == str(model_dir)
            and record.get("status") == "completed"
        ):
            return record
    except Exception:
        return None
    return None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run Bodhan IndicOCR on existing render-first visual-region crops."
    )
    parser.add_argument("--document", choices=("all", "chemistry", "english"), default="all")
    parser.add_argument(
        "--document-id", action="append", default=None,
        help="Additional stable document ID filter; may be supplied more than once.",
    )
    parser.add_argument("--pilot", action="store_true", help="OCR all five regions on Chemistry 12/4 and English 21.")
    parser.add_argument("--selection", choices=("recommended", "all"), default="recommended")
    parser.add_argument(
        "--jobs-file", type=Path, default=None,
        help="Optional RAG V2 OCR JSONL queue. Every source, analysis and crop hash is revalidated.",
    )
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--force", action="store_true", help="Re-run selected OCR regions, replacing only V1 OCR outputs.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    queue_path = None
    if args.jobs_file:
        queue_path = args.jobs_file
        if not queue_path.is_absolute():
            queue_path = PROJECT_ROOT / queue_path
        queue_path = queue_path.resolve()
        document_ids = queue_document_ids(queue_path)
        if args.document_id:
            requested_ids = set(args.document_id)
            document_ids = [doc_id for doc_id in document_ids if doc_id in requested_ids]
        elif args.document != "all":
            allowed_ids = set(DOCUMENTS[args.document])
            document_ids = [doc_id for doc_id in document_ids if doc_id in allowed_ids]
        if not document_ids:
            raise RuntimeError("No document IDs in the OCR queue matched the requested filters.")
    elif args.document_id:
        document_ids = list(dict.fromkeys(args.document_id))
    else:
        document_ids = DOCUMENTS[args.document]

    if not args.model_dir.is_dir():
        raise FileNotFoundError(f"Bodhan model directory not found: {args.model_dir}")
    if not (args.model_dir / "indic_ocr.py").is_file():
        raise FileNotFoundError(f"indic_ocr.py not found in model directory: {args.model_dir}")

    documents = load_registered_documents(document_ids)
    selected_pages: dict[str, list[int]] = {}
    all_targets: list[dict[str, Any]] = []
    document_counts: dict[str, dict[str, int]] = {}

    # Complete read-only preflight for all requested input artifacts before any OCR outputs are written.
    for doc_id in document_ids:
        document = documents[doc_id]
        validate_document_pdf(document)
        page_count = int(document["page_count"])
        if args.pilot and doc_id not in PILOT_PAGES:
            raise ValueError(
                f"--pilot is defined only for the legacy Chemistry/English pilot documents, not {doc_id}."
            )
        pages = PILOT_PAGES[doc_id] if args.pilot else list(range(1, page_count + 1))
        if any(page < 1 or page > page_count for page in pages):
            raise ValueError(f"Pilot page selection is outside registered page count for {doc_id}")
        selected_pages[doc_id] = pages
        if not args.jobs_file:
            selection = "all" if args.pilot else args.selection
            targets, counts = collect_targets(document, pages, selection)
            document_counts[doc_id] = counts
            all_targets.extend(targets)

    if queue_path is not None:
        all_targets, document_counts = collect_queued_targets(
            queue_path, documents, selected_pages
        )

    # Reject duplicate identities before writing.
    identity_keys = [(t["document_id"], t["pdf_page_number"], t["region_id"]) for t in all_targets]
    if len(identity_keys) != len(set(identity_keys)):
        raise RuntimeError("Duplicate document/page/region identities found in OCR target set")

    pending: list[dict[str, Any]] = []
    resumed = 0
    for target in all_targets:
        json_path, _ = output_paths(target)
        existing = None if args.force else load_existing(json_path, target, args.model_dir)
        if existing is not None:
            resumed += 1
        else:
            pending.append(target)

    print("=" * 78)
    print("HINDITEACHERAI_RAG — VISUAL REGION OCR V1")
    print(f"Project:       {PROJECT_ROOT}")
    print(f"Documents:     {', '.join(document_ids)}")
    print(f"Pages:         {sum(len(v) for v in selected_pages.values())}")
    print(f"Selection:     {'all pilot regions' if args.pilot else args.selection}")
    for doc_id in document_ids:
        counts = document_counts[doc_id]
        print(f"INPUT {doc_id}: total_regions={counts.get('all_regions', 0)} | ocr_recommended={counts.get('ocr_recommended', 0)}")
    print(f"OCR targets:   {len(all_targets)}")
    print(f"Pending:       {len(pending)}")
    print(f"Resumable:     {resumed}")
    print(f"Model:         {args.model_dir}")
    print("Device:        CPU")
    print(f"Mode:          {'PLAN ONLY' if args.plan_only else ('FORCE' if args.force else 'RESUME')}")
    print("=" * 78)

    if args.plan_only:
        print("PLAN ONLY: all source PDFs, region analyses and crop hashes passed preflight. No OCR model loaded and no OCR outputs written.")
        return 0
    if not all_targets:
        print("NO OCR TARGETS: no regions matched the selected OCR policy. No model loaded; no outputs written.")
        return 0
    if not pending:
        print("All selected visual regions already have matching completed OCR outputs.")
        return 0

    sys.path.insert(0, str(args.model_dir.resolve()))
    try:
        from indic_ocr import IndicOCR
    except Exception as exc:
        raise RuntimeError(f"Could not import Bodhan IndicOCR from {args.model_dir}: {type(exc).__name__}: {exc}") from exc

    print("Loading Bodhan IndicOCR on CPU...")
    parser = IndicOCR.from_pretrained(str(args.model_dir), device="cpu")
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_root = OUTPUT_ROOT / "visual_region_ocr_runs"
    run_root.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "schema_version": ENGINE_VERSION,
        "run_id": run_id,
        "started_at": utc_now(),
        "documents": document_ids,
        "selected_pages": selected_pages,
        "selection_policy": (
            "rag_v2_ocr_jobs" if queue_path is not None
            else ("all_pilot_regions" if args.pilot else args.selection)
        ),
        "model_dir": str(args.model_dir),
        "device": "cpu",
        "target_count": len(all_targets),
        "newly_processed": 0,
        "resumed": resumed,
        "failed": 0,
        "empty_text": 0,
        "failures": [],
        "registry_modified": False,
        "original_pdfs_modified": False,
        "render_and_region_crops_modified": False,
        "visual_region_analysis_modified": False,
        "v1_modified": False,
        "qdrant_modified": False,
    }

    # Maintain one resumable manifest per document. These are new V1 OCR outputs only.
    doc_manifests: dict[str, dict[str, Any]] = {}
    doc_manifest_paths: dict[str, Path] = {}
    for doc_id in document_ids:
        out_root = OUTPUT_ROOT / doc_id / "visual_region_ocr_v1"
        out_root.mkdir(parents=True, exist_ok=True)
        manifest_path = out_root / "ocr_manifest.json"
        old_manifest: dict[str, Any] = {}
        if manifest_path.is_file():
            try:
                old_manifest = load_json(manifest_path)
            except Exception:
                old_manifest = {}
        if old_manifest.get("schema_version") != ENGINE_VERSION or old_manifest.get("source_pdf_sha256") != documents[doc_id]["sha256"]:
            old_manifest = {
                "schema_version": ENGINE_VERSION,
                "document_id": doc_id,
                "document_filename": documents[doc_id]["filename"],
                "source_pdf_sha256": documents[doc_id]["sha256"],
                "model_dir": str(args.model_dir),
                "created_at": utc_now(),
                "updated_at": utc_now(),
                "regions": {},
            }
        old_manifest["model_dir"] = str(args.model_dir)
        doc_manifests[doc_id] = old_manifest
        doc_manifest_paths[doc_id] = manifest_path

    for index, target in enumerate(all_targets, start=1):
        json_path, md_path = output_paths(target)
        old = None if args.force else load_existing(json_path, target, args.model_dir)
        if old is not None:
            continue

        print(f"OCR {index}/{len(all_targets)} | {target['document_id']} | PDF page {target['pdf_page_number']} | {target['region_id']}")
        started = datetime.now(timezone.utc)
        try:
            result = parser.parse(str(target["crop_absolute_path"]))
            if not isinstance(result, dict):
                raise TypeError(f"IndicOCR.parse returned {type(result).__name__}, expected dict")
            markdown = str(result.get("markdown") or "")
            safe_result = json.loads(json.dumps(result, ensure_ascii=False, default=str))
            record = {
                "schema_version": ENGINE_VERSION,
                "engine_version": ENGINE_VERSION,
                "status": "completed",
                "created_at": utc_now(),
                "document_id": target["document_id"],
                "document_filename": target["document_filename"],
                "source_pdf_sha256": target["source_pdf_sha256"],
                "pdf_page_number": target["pdf_page_number"],
                "region_id": target["region_id"],
                "region_sequence": target["region_sequence"],
                "candidate_visual_role": target["candidate_visual_role"],
                "ocr_may_be_needed": target["ocr_may_be_needed"],
                "crop_path": target["crop_path"],
                "crop_sha256": target["crop_sha256"],
                "analysis_path": target["analysis_path"],
                "analysis_sha256": target["analysis_sha256"],
                "analysis_id": target["analysis_id"],
                "geometry": target["geometry"],
                "native_text_association": target["text_association"],
                "engine": "Bodhan IndicOCR",
                "model_dir": str(args.model_dir),
                "device": "cpu",
                "recognized_text": markdown,
                "recognized_character_count": len(markdown),
                "recognized_block_count": len(safe_result.get("blocks", [])) if isinstance(safe_result.get("blocks"), list) else None,
                "has_recognized_text": bool(markdown.strip()),
                "processing_started_at": started.isoformat(),
                "processing_finished_at": utc_now(),
                "raw_result": safe_result,
            }
            atomic_write_text(md_path, markdown)
            record["markdown_path"] = relative_to_project(md_path)
            record["markdown_sha256"] = sha256_file(md_path)
            atomic_write_json(json_path, record)
            manifest_key = f"{target['pdf_page_number']}:{target['region_id']}"
            doc_manifests[target["document_id"]]["regions"][manifest_key] = {
                "status": "completed",
                "pdf_page_number": target["pdf_page_number"],
                "region_id": target["region_id"],
                "region_sequence": target["region_sequence"],
                "candidate_visual_role": target["candidate_visual_role"],
                "crop_path": target["crop_path"],
                "crop_sha256": target["crop_sha256"],
                "analysis_path": target["analysis_path"],
                "analysis_sha256": target["analysis_sha256"],
                "ocr_json_path": relative_to_project(json_path),
                "ocr_json_sha256": sha256_file(json_path),
                "markdown_path": relative_to_project(md_path),
                "markdown_sha256": record["markdown_sha256"],
                "recognized_character_count": len(markdown),
                "has_recognized_text": bool(markdown.strip()),
            }
            doc_manifests[target["document_id"]]["updated_at"] = utc_now()
            atomic_write_json(doc_manifest_paths[target["document_id"]], doc_manifests[target["document_id"]])
            report["newly_processed"] += 1
            if not markdown.strip():
                report["empty_text"] += 1
            print(f"  completed | chars={len(markdown)} | blocks={record['recognized_block_count']} | text={'yes' if markdown.strip() else 'no'}")
        except Exception as exc:
            report["failed"] += 1
            failure = {
                "document_id": target["document_id"],
                "pdf_page_number": target["pdf_page_number"],
                "region_id": target["region_id"],
                "error_type": type(exc).__name__,
                "error": str(exc),
                "traceback": traceback.format_exc(limit=5),
            }
            report["failures"].append(failure)
            manifest_key = f"{target['pdf_page_number']}:{target['region_id']}"
            doc_manifests[target["document_id"]]["regions"][manifest_key] = {
                "status": "failed",
                "pdf_page_number": target["pdf_page_number"],
                "region_id": target["region_id"],
                "crop_path": target["crop_path"],
                "crop_sha256": target["crop_sha256"],
                "analysis_path": target["analysis_path"],
                "analysis_sha256": target["analysis_sha256"],
                "error_type": type(exc).__name__,
                "error": str(exc),
            }
            doc_manifests[target["document_id"]]["updated_at"] = utc_now()
            atomic_write_json(doc_manifest_paths[target["document_id"]], doc_manifests[target["document_id"]])
            print(f"  FAILED | {type(exc).__name__}: {exc}")
        finally:
            gc.collect()

    report["finished_at"] = utc_now()
    report["status"] = "completed" if report["failed"] == 0 else "partial"
    report_path = run_root / f"visual_region_ocr_{run_id}.json"
    atomic_write_json(report_path, report)
    print("=" * 78)
    print(f"VISUAL REGION OCR STATUS: {report['status'].upper()}")
    print(f"OCR targets:       {report['target_count']}")
    print(f"Newly processed:   {report['newly_processed']}")
    print(f"Resumed:           {report['resumed']}")
    print(f"Failed:            {report['failed']}")
    print(f"Empty OCR text:    {report['empty_text']}")
    print(f"Run report:        {report_path}")
    print("Registry / original PDFs / render crops / region analysis / V1 / Qdrant: UNCHANGED")
    print("OCR engine: Bodhan IndicOCR on CPU")
    print("=" * 78)
    return 0 if report["failed"] == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
