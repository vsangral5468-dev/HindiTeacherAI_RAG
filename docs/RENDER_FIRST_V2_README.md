# HindiTeacherAI_RAG — Render-first V2 pilot

## Purpose

This is an additive pilot. It does **not** replace or delete the current extraction pipeline.

The existing English/Chemistry native text outputs remain the text source. V2 adds full-page RGB renders as the visual source of truth. It deliberately does not rebuild diagrams from individual embedded PDF image objects and does not copy the full text into the new page metadata.

## Pilot pages

The pilot chooses three representative pages from the current document registry:

1. Chemistry PDF page 12 (fixed known visual test page).
2. English page ranked highest using non-trivial raster placements and vector drawing counts.
3. Text-heavy page ranked by native text character count, from English or Chemistry and distinct from the other chosen page for that document.

The selection scores and reasons are written to a pilot report.

## Output

Default output root:

`data/processed_documents/render_first_v2/`

For each rendered page:

- `DOC_ID/pages/page_NNNN.png` — complete page rendered at 300 DPI, RGB, opaque.
- `DOC_ID/pages/page_NNNN.json` — source hash, original PDF page number, dimensions, image hash, vector drawing inventory, image placement metadata, and references to existing canonical/native page JSON when present.
- `DOC_ID/manifest.json` — resumable page manifest.
- `pilot_runs/pilot_TIMESTAMP.json` — selected pages, selection audit and results.
- `verification/verification_TIMESTAMP.json` — integrity verification.

## Safety / non-destructive rules

- Opens the existing document registry in SQLite read-only mode.
- Checks source PDF SHA-256 against the registered SHA-256 before rendering.
- Does not update registry rows or page statuses.
- Does not modify original PDFs.
- Does not modify V1 OCR, native extraction, canonical pages, image assets or Qdrant.
- Does not run Bodhan OCR.
- Does not extract/reconstruct embedded image files. It records their placements for diagnostics only.
- Does not duplicate full text into the V2 page JSON. Existing text remains in canonical/native extraction outputs.
- Skips an existing page only when its PNG and metadata pass source hash, DPI and image hash checks. Use `-Force` only when intentionally re-rendering.

## Install into the project

Extract the ZIP directly into the existing project root, preserving the relative paths. The destination should become:

`E:\AI_Workspace\Projects\HindiTeacherAI_RAG\src\render_first_v2\`

The bundle adds a new folder and one root-level PowerShell launcher. It does not replace existing project files.

## Run

Open PowerShell and run:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
& 'E:\AI_Workspace\Projects\HindiTeacherAI_RAG\run_render_first_pilot.ps1'
```

Optional plan-only preview (profiles pages, creates no outputs):

```powershell
& 'E:\AI_Workspace\Projects\HindiTeacherAI_RAG\run_render_first_pilot.ps1' -PlanOnly
```

Optional forced rerender of the three selected pages:

```powershell
& 'E:\AI_Workspace\Projects\HindiTeacherAI_RAG\run_render_first_pilot.ps1' -Force
```

The script uses the existing environment:

`E:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe`

PyMuPDF must be installed in that environment. No additional Python packages are required by this pilot.

## Interpretation

A successful technical verification proves that rendered files have the expected page dimensions, PDF provenance, DPI, RGB format and hashes. It does **not** prove diagram readability or scientific correctness. Open the three PNG files and compare them visually with the corresponding pages in the original PDF viewer. Chemistry page 12 is the key test: we expect the complete diagram, transparency and original colours to appear as they do in the viewer.

If the PNG matches the PDF viewer, V2 has bypassed the broken image-object extraction path for that page. The next stage can add region crops and visual indexing while continuing to reuse the existing text extraction.

## Pilot-batch correction

The initial pilot bundle had a summary-report variable-scope defect: `main()`
referenced `text_document_id` and `text_page`, which were local to the page
selection function. The corrected bundle derives both values from the selected
text-heavy page record before creating the run summary. The PowerShell launcher
also uses `$PythonArgs` rather than PowerShell's automatic `$Args` variable.

