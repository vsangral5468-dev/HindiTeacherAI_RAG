# Phase 2 — Visual and OCR Queue Integration

## Status

This document describes the implementation on the draft branch `phase2/visual-routing-fix` and draft PR #1. It is not a production-readiness claim. The 12 standard-library regression tests pass in GitHub Actions on Python 3.12, but the local Bodhan and Qwen model runtimes have not been exercised by this patch.

No source PDF, existing OCR/visual artifact, PostgreSQL row, or Qdrant point is changed by queue construction or the OCR-bridge dry run.

## Pipeline responsibilities

- `build_visual_jobs.py` builds two independent queues from the verified visual-region analysis:
  - `visual_jobs.jsonl` for Qwen-eligible regions.
  - `ocr_jobs.jsonl` for regions whose analysis recommends OCR.
- An OCR-needed region that is also Qwen-eligible is included in both queues.
- `ocr_visual_regions.py --jobs-file` consumes the RAG V2 OCR queue. It validates the registered PDF hash, analysis file hash, crop hash, document/page/region identity, and that the paths remain inside the project root before loading Bodhan.
- `run_visual_captioning.py` consumes the Qwen queue. If no detected region on a page is eligible, it can receive a full-page fallback job only when a completed render and all associated hashes/identities validate.
- Native PDF text, Bodhan OCR text, and Qwen visual interpretation remain separate evidence types with separate provenance.

## Build and inspect queues

Run from the repository root with the project Python environment active:

```powershell
python -m src.rag_v2.build_visual_jobs
```

Review:

- `data/processed/rag_v2/reports/visual_job_report.json`
- `data/processed/rag_v2/visual_jobs.jsonl`
- `data/processed/rag_v2/ocr_jobs.jsonl`

The queue builder performs no OCR, no Qwen inference, no PostgreSQL write, and no Qdrant write.

## Bodhan OCR — preflight first

Set the actual Bodhan IndicOCR model directory for this machine:

```powershell
$BodhanModel = "F:\AI_Workspace\Models\BodhanIndicOCR"
```

Run the queue consumer in plan-only mode:

```powershell
python src/render_first_v2/ocr_visual_regions.py `
  --jobs-file data/processed/rag_v2/ocr_jobs.jsonl `
  --model-dir $BodhanModel `
  --plan-only
```

The script derives document IDs from the queue, reads their registered PostgreSQL document metadata, verifies the original PDFs and all queued artifacts, and reports the pending OCR targets. It does not load Bodhan or write OCR outputs in plan-only mode.

Only after reviewing the plan, run the same command without `--plan-only` to execute Bodhan on CPU. It writes new resumable files under each document's `visual_region_ocr_v1` output directory. It does not alter source PDFs, render crops, region analysis, canonical pages, PostgreSQL, or Qdrant.

Use `--document-id DOC_ID` to restrict queue processing; repeat the option for multiple IDs. The legacy `--pilot` page selection is only for the original Chemistry/English pilot documents and must not be used for arbitrary government-document IDs.

## Qwen visual analysis

Preview pending jobs without calling the model:

```powershell
python -m src.rag_v2.run_visual_captioning --dry-run --all
```

After the Qwen 3.5-9B vision server is available at the configured local endpoint, process the queue:

```powershell
python -m src.rag_v2.run_visual_captioning --all
```

Qwen output is written as separate visual-evidence JSON. It is not merged into native text or OCR text.

## Native text and OCR bridge

`build_ocr_dry_run` now emits native text evidence for every text-bearing PDF page and runs Bodhan only on pages without native text. A mixed PDF therefore produces native and OCR evidence in one validated in-memory manifest.

The manifest and PostgreSQL mapping are dry-run outputs only. They do not persist to PostgreSQL or Qdrant. Pages with no evidence remain absent from the manifest's page rows; the physical page count is retained in document metadata.

## Not yet accepted

The following remain outside this patch's acceptance boundary:

- Actual local Bodhan inference against representative Hindi and scanned government PDFs.
- Actual Qwen inference against the retained visual-region crops and full-page fallback.
- End-to-end evidence publication to PostgreSQL and Qdrant.
- Hybrid lexical+dense retrieval and grounded Gemma answer acceptance.
- Any destructive corpus reset or deletion of existing OCR/visual outputs.

Do not delete or replace existing source documents, OCR/visual outputs, model files, or databases until the complete Phase 2 acceptance suite passes and the user explicitly approves the cleanup.
