"""Step21C dry-run CLI with explicit Bodhan IndicOCR integration for scanned PDFs."""
from __future__ import annotations
import argparse, hashlib, json, os, sys, tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SUPPORTED = {".pdf", ".docx", ".xlsx", ".csv"}

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()

def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True, default=str)
            stream.write("\n"); stream.flush(); os.fsync(stream.fileno())
        os.replace(temp_name, path)
    except Exception:
        try: os.unlink(temp_name)
        except OSError: pass
        raise

def build_report(source: Path, *, title=None, document_type="unknown",
                 language_code="und", metadata=None, csv_encoding="utf-8-sig",
                 csv_delimiter=None, xlsx_include_empty=False,
                 ocr_model_path=None, ocr_dpi=150) -> dict[str, Any]:
    if not source.exists() or not source.is_file():
        raise ValueError(f"Source file does not exist or is not a regular file: {source}")
    suffix = source.suffix.lower()
    if suffix not in SUPPORTED:
        raise ValueError(f"Unsupported format {suffix or '[no extension]'}. Supported: PDF, DOCX, XLSX, CSV. Legacy DOC/XLS conversion is not attempted.")
    before = sha256_file(source)
    ocr_details = None
    if suffix == ".pdf" and ocr_model_path:
        from src.ingestion_v3.government_bridge.ocr_bridge import build_ocr_dry_run
        ocr_result = build_ocr_dry_run(
            source, ocr_model_path, dpi=ocr_dpi, language_code=language_code,
            document_type=document_type, title=title, metadata=metadata or {},
        )
        if ocr_result["source"]["sha256"] != before or not ocr_result["source"]["unchanged"]:
            raise RuntimeError("Source SHA-256 changed during OCR; refusing report.")
        manifest = ocr_result.get("manifest")
        if not manifest:
            raise RuntimeError(
                "OCR completed without producing evidence. Inspect OCR page report; "
                "do not persist an empty document."
            )
        mapped = ocr_result["postgres_records"]
        ocr_details = {
            "engine": "Bodhan IndicOCR", "device": "cpu", "dpi": ocr_dpi,
            "timing_seconds": ocr_result["timing_seconds"],
            "pages_total": ocr_result["page_count"],
            "pages_native_text_skipped": ocr_result["pages_native_text_skipped"],
            "pages_ocr_attempted": ocr_result["pages_ocr_attempted"],
            "page_results": ocr_result["pages"],
        }
    else:
        from src.ingestion_v3.government_bridge.adapter_bridge import build_manifest_from_path
        from src.ingestion_v3.government_bridge.postgres_mapping import manifest_to_postgres_records
        manifest = build_manifest_from_path(
            source, title=title, document_type=document_type, language_code=language_code,
            metadata=metadata or {}, csv_encoding=csv_encoding,
            csv_delimiter=csv_delimiter, xlsx_include_empty=xlsx_include_empty,
        )
        mapped = manifest_to_postgres_records(manifest)
    after = sha256_file(source)
    if before != after:
        raise RuntimeError("Source SHA-256 changed during ingestion; report not produced.")
    if manifest["document"]["source_sha256"] != before:
        raise RuntimeError("Manifest source SHA-256 mismatch; refusing report.")
    doc, evidence, pages = mapped["document"], mapped["evidence"], mapped["pages"]
    method_counts, evidence_type_counts = {}, {}
    for item in evidence:
        method = str((item.get("provenance") or {}).get("extraction_method") or "unknown")
        method_counts[method] = method_counts.get(method, 0) + 1
        typ = str(item.get("evidence_type") or "unknown")
        evidence_type_counts[typ] = evidence_type_counts.get(typ, 0) + 1
    if suffix == ".pdf" and not pages and not evidence:
        raise RuntimeError("PDF produced zero page/evidence records. Use --ocr-model for scanned PDFs.")
    return {
        "schema": "step21c-ingestion-dry-run-v2",
        "status": "DRY_RUN_SUCCESS" if evidence else "REVIEW_REQUIRED",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": {"filename": source.name, "absolute_path": str(source.resolve()),
                   "extension": suffix, "size_bytes": source.stat().st_size,
                   "sha256": before, "unchanged_after_processing": True},
        "document": {"title": doc["title"], "stable_key": doc["stable_key"],
                     "document_type": doc["document_type"], "language_code": doc["language_code"],
                     "mime_type": doc["mime_type"], "metadata": doc["metadata"],
                     "search_text_characters": len(doc["search_text"])},
        "extraction": {"page_records": len(pages), "evidence_records": len(evidence),
                       "unpaged_evidence_records": sum(1 for e in evidence if e.get("page_number") is None),
                       "evidence_types": evidence_type_counts, "extraction_methods": method_counts,
                       "verification_status": "unverified",
                       "page_numbers": [p["page_number"] for p in pages]},
        "ocr": ocr_details,
        "safety": {"dry_run_only": True, "postgresql_connected": False,
                   "postgresql_writes": False, "qdrant_connected": False,
                   "qdrant_writes": False, "ocr_invoked_by_step21c": bool(ocr_details),
                   "source_modified": False, "canonical_files_written": False,
                   "commit_mode_available": False},
        "manifest": manifest, "mapping_summary": mapped["summary"],
    }

def make_parser():
    p = argparse.ArgumentParser(prog="step21c-ingest",
        description="Dry-run government document ingestion. No DB/Qdrant writes.")
    p.add_argument("source")
    p.add_argument("--report", required=True)
    p.add_argument("--title")
    p.add_argument("--document-type", default="unknown")
    p.add_argument("--language", default="und", dest="language_code")
    p.add_argument("--metadata-json")
    p.add_argument("--csv-encoding", default="utf-8-sig")
    p.add_argument("--csv-delimiter")
    p.add_argument("--xlsx-include-empty", action="store_true")
    p.add_argument("--ocr-model", help="Local Bodhan IndicOCR model directory; PDF only")
    p.add_argument("--ocr-dpi", type=int, default=150)
    return p

def main(argv=None):
    args = make_parser().parse_args(argv)
    source, report_path = Path(args.source).expanduser().resolve(), Path(args.report).expanduser().resolve()
    try:
        metadata = {}
        if args.metadata_json:
            metadata = json.loads(Path(args.metadata_json).read_text(encoding="utf-8-sig"))
            if not isinstance(metadata, dict): raise ValueError("--metadata-json must contain a JSON object")
        if source == report_path: raise ValueError("Report path cannot overwrite the source document")
        if args.ocr_model and source.suffix.lower() != ".pdf": raise ValueError("--ocr-model is supported only for PDF")
        report = build_report(source, title=args.title, document_type=args.document_type,
            language_code=args.language_code, metadata=metadata, csv_encoding=args.csv_encoding,
            csv_delimiter=args.csv_delimiter, xlsx_include_empty=args.xlsx_include_empty,
            ocr_model_path=args.ocr_model, ocr_dpi=args.ocr_dpi)
        _atomic_json(report_path, report)
        print(json.dumps({"status": report["status"], "source": report["source"]["filename"],
            "sha256": report["source"]["sha256"], "pages": report["extraction"]["page_records"],
            "evidence": report["extraction"]["evidence_records"], "ocr_invoked": report["safety"]["ocr_invoked_by_step21c"],
            "report": str(report_path), "postgresql_writes": False, "qdrant_writes": False},
            ensure_ascii=False, indent=2))
        return 0 if report["status"] == "DRY_RUN_SUCCESS" else 3
    except Exception as exc:
        print(f"INGESTION_DRY_RUN_FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
