from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Phase 2E Step 7: full ingestion bridge dry run; no DB writes."
    )
    parser.add_argument(
        "--source",
        default=str(PROJECT_ROOT / "data" / "input_documents" / "show order.pdf"),
        help="Path to a source file. Defaults to the existing show order.pdf."
    )
    args = parser.parse_args()
    source = Path(args.source).expanduser().resolve()

    report = {
        "step": "Phase 2E Step 7",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": str(source),
        "status": "FAIL",
        "checks": {},
        "counts": {},
        "safety": {
            "source_modified": False,
            "postgresql_connected": False,
            "postgresql_writes": False,
            "qdrant_accessed": False,
            "ocr_or_vision_run": False,
        },
    }

    try:
        if not source.is_file():
            raise FileNotFoundError(f"Source file does not exist: {source}")
        suffix = source.suffix.lower()
        if suffix not in {".pdf", ".docx", ".xlsx", ".csv"}:
            raise ValueError(f"Unsupported Phase 2E Step 7 format: {suffix}")

        before_hash = sha256_file(source)
        report["source_sha256_before"] = before_hash
        report["checks"]["source_exists_and_hashable"] = "PASS"

        from src.ingestion_v3.adapters.dispatch import parse
        from src.ingestion_v3.government_bridge.contract import (
            build_document_manifest,
            validate_document_manifest,
        )
        from src.ingestion_v3.government_bridge.postgres_mapping import (
            map_manifest_to_postgres,
        )

        parsed = parse(source)
        report["checks"]["v3_adapter_parse"] = "PASS"
        report["counts"]["parsed_evidence_units"] = len(parsed.evidence_units)

        manifest = build_document_manifest(parsed)
        validate_document_manifest(manifest)
        report["checks"]["manifest_build_and_validation"] = "PASS"
        report["counts"]["manifest_pages"] = len(manifest.get("pages", []))
        report["counts"]["manifest_evidence"] = len(manifest.get("evidence", []))

        mapped = map_manifest_to_postgres(manifest)
        report["checks"]["postgres_record_mapping"] = "PASS"
        report["counts"]["mapped_document_records"] = 1 if mapped.get("document") else 0
        report["counts"]["mapped_page_records"] = len(mapped.get("pages", []))
        report["counts"]["mapped_evidence_records"] = len(mapped.get("evidence", []))

        # Ensure stable IDs and source provenance exist in mapped output.
        doc = mapped.get("document") or {}
        if not doc.get("stable_key"):
            raise RuntimeError("Mapped document is missing stable_key.")
        if doc.get("source_sha256") != before_hash:
            raise RuntimeError("Mapped source SHA256 does not match original source.")
        evidence_ids = [item.get("evidence_id") for item in mapped.get("evidence", [])]
        if len(evidence_ids) != len(set(evidence_ids)) or any(not x for x in evidence_ids):
            raise RuntimeError("Mapped evidence IDs are missing or duplicated.")
        report["checks"]["stable_identity_and_source_provenance"] = "PASS"

        after_hash = sha256_file(source)
        report["source_sha256_after"] = after_hash
        if after_hash != before_hash:
            raise RuntimeError("Source file changed during dry run.")
        report["checks"]["source_unchanged"] = "PASS"

        report["status"] = "PASS"
        report["safety"]["source_modified"] = False
        report["safety"]["postgresql_connected"] = False
        report["safety"]["postgresql_writes"] = False
        report["safety"]["qdrant_accessed"] = False
        report["safety"]["ocr_or_vision_run"] = False
        return_code = 0

    except Exception as exc:
        report["error_type"] = type(exc).__name__
        report["error"] = str(exc)
        return_code = 1

    report_path = PROJECT_ROOT / "data" / "processed" / "phase2e_step7_dry_run_report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = report_path.with_suffix(report_path.suffix + ".tmp")
    temp_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_path.replace(report_path)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"REPORT_FILE={report_path}")
    return return_code


if __name__ == "__main__":
    raise SystemExit(main())
