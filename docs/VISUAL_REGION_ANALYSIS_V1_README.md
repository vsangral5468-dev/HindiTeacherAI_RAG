# HindiTeacherAI_RAG — Visual Region Analysis V1

## Purpose

This is an additive analysis stage for the 152 geometric candidate crops already produced by `visual_regions_v1` across the 76 English and Chemistry pages.

It does not re-render pages, re-detect regions, re-crop images, or change existing crop metadata. It writes a separate `visual_region_analysis_v1` output tree.

For each candidate region it:
- validates the source PDF, source region manifest, crop file and SHA-256 provenance;
- extracts selectable/native PDF text blocks from the original PDF and links blocks that overlap or are near the crop;
- records geometry and vector/raster primitive statistics;
- asks PyMuPDF's `page.find_tables()` for overlapping table candidates when that API is available;
- produces conservative candidate-role hints such as `table_candidate`, `chart_or_graph_candidate`, `raster_visual_candidate`, and `vector_diagram_or_illustration_candidate`;
- marks every role as a heuristic, not a confirmed semantic classification;
- flags image-containing regions without selectable text as possible OCR candidates;
- writes analysis JSON, page manifests, run reports and an HTML review page.

**This stage does not run OCR or a vision-language model.** Native PDF text extraction cannot read labels that exist only as pixels. That will be a separate, explicitly tested OCR stage.

## Installation

Extract the ZIP directly into:

`E:\AI_Workspace\Projects\HindiTeacherAI_RAG`

It adds:
- `src\render_first_v2\analyze_visual_regions.py`
- `src\render_first_v2\verify_visual_region_analysis.py`
- `run_analyze_visual_regions.ps1`
- `docs\VISUAL_REGION_ANALYSIS_V1_README.md`

It does not replace existing V2 or visual-region scripts.

## Pilot

First analyze the three established pages only:

```powershell
$Root = 'E:\AI_Workspace\Projects\HindiTeacherAI_RAG'
& "$Root\run_analyze_visual_regions.ps1" -Pilot
```

Plan-only preflight:

```powershell
& "$Root\run_analyze_visual_regions.ps1" -Pilot -PlanOnly
```

After reviewing the pilot, analyze all existing regions:

```powershell
& "$Root\run_analyze_visual_regions.ps1"
```

The script resumes an existing analysis only when algorithm version, source PDF SHA-256 and crop SHA-256 match. `-Force` rebuilds analysis JSON only; it does not change the input region crops.

## Output

```text
data\processed_documents\render_first_v2\
  DOC_CHEMISTRY_001\visual_region_analysis_v1\
    analysis_manifest.json
    pages\page_0012\
      region_001_<id>.analysis.json
      page_analysis.json
  DOC_ENGLISH_001\visual_region_analysis_v1\...
  region_analysis_runs\region_analysis_<timestamp>.json
  region_analysis_review\index_<timestamp>.html
  region_analysis_verification\...
```

## Important interpretation

- `table_candidate` is based on the installed PyMuPDF table detector, when available. It still needs review.
- `chart_or_graph_candidate` is a low-confidence geometry/text heuristic, not AI recognition.
- `diagram_or_illustration_candidate` and `raster_visual_candidate` are also hints only.
- `ocr_may_be_needed` means the region has image content but little/no selectable PDF text overlapping it. It does not mean OCR was attempted.
- The review HTML links each crop and its analysis JSON.

No Qdrant index, embedding, OCR, model call, database write, or V1 mutation occurs in this batch.
