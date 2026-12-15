"""Synthetic CSV/XLSX stress and local staging integrity/replay verification.

No real documents, PostgreSQL, Qdrant, OCR, or language models are accessed.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import re
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.ingestion_v3.streaming import iter_csv_records, iter_xlsx_records, sha256_file
from src.ingestion_v3.staging import LocalBatchStager, iter_staged_records


def rss_bytes() -> int | None:
    try:
        import psutil  # optional; no installation is attempted
        return int(psutil.Process(os.getpid()).memory_info().rss)
    except Exception:
        return None


def write_csv_fixture(path: Path, rows: int) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["record_id", "name", "category", "remarks"])
        for i in range(rows):
            writer.writerow([i + 1, f"Synthetic Name {i+1}", f"Category {i % 20}", f"Synthetic test row {i+1}"])


def write_xlsx_fixture(path: Path, rows: int) -> None:
    try:
        from openpyxl import Workbook
    except ImportError as exc:
        raise RuntimeError("XLSX stress fixture requires openpyxl in the active environment") from exc
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("SyntheticData")
    sheet.append(["record_id", "name", "category", "remarks"])
    for i in range(rows):
        sheet.append([i + 1, f"Synthetic Name {i+1}", f"Category {i % 20}", f"Synthetic test row {i+1}"])
    workbook.save(path)
    workbook.close()


def consume_and_stage(label: str, source: Path, iterator: Iterable, staging_root: Path, batch_size: int) -> dict:
    start = time.perf_counter()
    stager = LocalBatchStager(staging_root, label, source, batch_size=batch_size)
    manifest = stager.stage(iterator)
    staged_count = sum(1 for _ in iter_staged_records(stager.root))
    elapsed = time.perf_counter() - start
    if manifest.get("status") != "COMPLETE":
        raise RuntimeError(f"{label}: staging status was not COMPLETE")
    if staged_count != manifest.get("record_count"):
        raise RuntimeError(f"{label}: staged count mismatch: {staged_count} vs {manifest.get('record_count')}")
    return {
        "status": "PASS",
        "source_file": source.name,
        "source_sha256": sha256_file(source),
        "record_count": manifest["record_count"],
        "batch_count": manifest.get("batch_count", len(manifest.get("committed_batches", []))),
        "staged_record_count_verified": staged_count,
        "elapsed_seconds": round(elapsed, 3),
        "batch_size": batch_size,
    }


def verify_replay(source: Path, staging_root: Path, batch_size: int) -> dict:
    """Stage a synthetic iterator that fails after committed batches, then replay."""
    from src.ingestion_v3.streaming import StreamRecord
    label = "recovery_replay"
    stager = LocalBatchStager(staging_root, label, source, batch_size=batch_size)
    total = 2 * batch_size + 3

    def interrupted():
        for i in range(total):
            if i == 2 * batch_size + 1:
                raise RuntimeError("SIMULATED_INTERRUPTION_FOR_REPLAY_TEST")
            yield StreamRecord("csv", f"recovery:row={i+1}:column=1", f"synthetic-{i}", i+1, 1)

    def complete():
        for i in range(total):
            yield StreamRecord("csv", f"recovery:row={i+1}:column=1", f"synthetic-{i}", i+1, 1)

    interrupted_as_expected = False
    try:
        stager.stage(interrupted())
    except RuntimeError as exc:
        if "SIMULATED_INTERRUPTION_FOR_REPLAY_TEST" not in str(exc):
            raise
        interrupted_as_expected = True
    if not interrupted_as_expected:
        raise RuntimeError("Recovery test did not simulate an interruption")
    partial = json.loads(stager.manifest_path.read_text(encoding="utf-8"))
    if partial.get("status") != "IN_PROGRESS":
        raise RuntimeError("Interrupted staging manifest was not IN_PROGRESS")
    final = stager.stage(complete())
    count = sum(1 for _ in iter_staged_records(stager.root))
    if final.get("status") != "COMPLETE" or count != total:
        raise RuntimeError("Replay did not complete with expected record count")
    return {"status": "PASS", "interrupted_manifest_status": partial["status"], "final_status": final["status"], "expected_records": total, "verified_records": count}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv-rows", type=int, default=500_000)
    parser.add_argument("--xlsx-rows", type=int, default=100_000)
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--skip-xlsx", action="store_true")
    parser.add_argument(
        "--run-id",
        default=time.strftime("run_%Y%m%d_%H%M%S"),
        help="Unique safe run identifier. Defaults to the current date/time.",
    )
    args = parser.parse_args()
    if args.csv_rows < 0 or args.xlsx_rows < 0 or not (1 <= args.batch_size <= 100_000):
        parser.error("row counts must be non-negative and batch-size must be 1..100000")

    if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", args.run_id) or args.run_id in {".", ".."}:
        parser.error("--run-id must contain 1-80 safe filename characters")

    out_dir = PROJECT_ROOT / "data" / "test_artifacts" / "phase1_4"
    out_dir.mkdir(parents=True, exist_ok=True)
    runs_root = out_dir / "runs"
    runs_root.mkdir(parents=True, exist_ok=True)
    run_root = runs_root / args.run_id
    # Never overwrite or delete an existing run: it may contain recovery evidence.
    if run_root.exists():
        parser.error(f"run directory already exists; choose a new --run-id: {run_root}")
    run_root.mkdir(parents=False, exist_ok=False)
    report_path = out_dir / f"phase1_4_stress_report_{args.run_id}.json"

    report = {
        "phase": "1.4",
        "run_id": args.run_id,
        "run_directory": str(run_root),
        "status": "RUNNING",
        "python": sys.version,
        "platform": platform.platform(),
        "requested_csv_data_rows": args.csv_rows,
        "requested_xlsx_data_rows": None if args.skip_xlsx else args.xlsx_rows,
        "batch_size": args.batch_size,
        "rss_before_bytes": rss_bytes(),
        "tests": {},
        "notes": ["Synthetic data only.", "RSS is sampled before/after only; this is not peak-memory profiling or a hard RAM limit.", "No PostgreSQL, Qdrant, OCR, models, or user documents are accessed."],
    }
    started = time.perf_counter()
    try:
        csv_path = run_root / "synthetic_stress.csv"
        print(f"[1/3] Generating synthetic CSV ({args.csv_rows:,} data rows)...", flush=True)
        write_csv_fixture(csv_path, args.csv_rows)
        print("[2/3] Streaming and staging CSV evidence records...", flush=True)
        report["tests"]["csv"] = consume_and_stage("csv_stress", csv_path, iter_csv_records(csv_path), run_root / "staging", args.batch_size)
        expected_csv = args.csv_rows * 4
        if report["tests"]["csv"]["record_count"] != expected_csv:
            raise RuntimeError(f"CSV record count mismatch: expected {expected_csv}, got {report['tests']['csv']['record_count']}")

        if not args.skip_xlsx:
            xlsx_path = run_root / "synthetic_stress.xlsx"
            print(f"[3/3] Generating and streaming synthetic XLSX ({args.xlsx_rows:,} data rows)...", flush=True)
            write_xlsx_fixture(xlsx_path, args.xlsx_rows)
            report["tests"]["xlsx"] = consume_and_stage("xlsx_stress", xlsx_path, iter_xlsx_records(xlsx_path), run_root / "staging", args.batch_size)
            expected_xlsx = (args.xlsx_rows + 1) * 4
            if report["tests"]["xlsx"]["record_count"] != expected_xlsx:
                raise RuntimeError(f"XLSX record count mismatch: expected {expected_xlsx}, got {report['tests']['xlsx']['record_count']}")

        # Tiny immutable synthetic source used solely by the replay simulation.
        recovery_source = run_root / "recovery_source.txt"
        recovery_source.write_text("synthetic recovery fixture\n", encoding="utf-8")
        report["tests"]["recovery"] = verify_replay(recovery_source, run_root / "staging", args.batch_size)
        report["status"] = "PASS"
    except Exception as exc:
        report["status"] = "FAIL"
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["traceback"] = traceback.format_exc()
        print(report["traceback"], file=sys.stderr, flush=True)
    finally:
        report["elapsed_seconds"] = round(time.perf_counter() - started, 3)
        report["rss_after_bytes"] = rss_bytes()
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"RUN DIRECTORY: {run_root}", flush=True)
        print(f"REPORT: {report_path}", flush=True)
        print(f"FINAL STATUS: {report['status']}", flush=True)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
