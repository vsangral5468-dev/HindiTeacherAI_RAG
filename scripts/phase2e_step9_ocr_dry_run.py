import sys
from pathlib import Path

# Resolve project root before importing the src package.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import argparse
import json

from src.ingestion_v3.government_bridge.ocr_bridge import (
    build_ocr_dry_run,
    write_json_report,
)

def main():
    parser = argparse.ArgumentParser(
        description="Phase 2E Step 9 Bodhan OCR dry run"
    )
    parser.add_argument(
        "--source",
        default=str(ROOT / "data" / "input_documents" / "show order.pdf")
    )
    parser.add_argument(
        "--model",
        default=r"F:\AI_Workspace\Models\BodhanIndicOCR"
    )
    parser.add_argument(
        "--output",
        default=str(ROOT / "data" / "processed" / "phase2e_step9_ocr_report.json")
    )
    parser.add_argument("--dpi", type=int, default=150)

    args = parser.parse_args()

    result = build_ocr_dry_run(
        args.source,
        args.model,
        dpi=args.dpi
    )

    output = write_json_report(result, args.output)

    summary = {
        key: value
        for key, value in result.items()
        if key not in ("manifest", "postgres_records")
    }
    summary["report_path"] = str(output)

    print(json.dumps(summary, ensure_ascii=False, indent=2))

    return 0 if result["status"] == "PASS" else 2

if __name__ == "__main__":
    raise SystemExit(main())
