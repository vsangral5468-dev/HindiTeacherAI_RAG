# HindiTeacherAI_RAG — Visual Region OCR V1

This is an additive OCR stage for the existing V2 visual-region crops. It uses the already selected Bodhan IndicOCR engine on CPU. It does not re-render PDF pages, re-detect or re-crop regions, run a vision-language model, write to the document registry, change canonical pages, change V1 extraction outputs, or index anything into Qdrant.

## What it does

- Reads the existing `visual_region_analysis_v1` page and region manifests.
- Validates registered source-PDF hashes, analysis-manifest hashes, region-analysis hashes and crop hashes before any OCR work.
- Pilot mode processes all five candidate crops on Chemistry PDF pages 12 and 4, plus English PDF page 21.
- Full mode defaults to regions marked `ocr_may_be_needed` by the previous analysis stage. Use `-AllRegions` only when deliberately testing OCR on every crop.
- Loads Bodhan IndicOCR once per run with `device="cpu"` and applies it to each selected crop.
- Writes Markdown and complete JSON results into a separate `visual_region_ocr_v1` output tree, with source/page/region provenance and hashes.
- Resumes only when source PDF, crop, region-analysis hash, engine version and model directory match.
- Runs a separate integrity verifier automatically after processing.

OCR being run does not prove recognition accuracy. Empty OCR text is recorded as an empty result, not silently treated as success in terms of content quality. Scientific notation, chemical symbols, subscripts, superscripts and small labels still require visual review.

## Install

Extract the ZIP into:

`E:\AI_Workspace\Projects\HindiTeacherAI_RAG`

New files:

- `src\render_first_v2\ocr_visual_regions.py`
- `src\render_first_v2\verify_visual_region_ocr.py`
- `run_ocr_visual_regions.ps1`
- `docs\VISUAL_REGION_OCR_V1_README.md`

No existing files are replaced.

## Pilot

Plan-only check:

```powershell
$Root = 'E:\AI_Workspace\Projects\HindiTeacherAI_RAG'
& "$Root\run_ocr_visual_regions.ps1" -Pilot -PlanOnly
```

Run the five-crop pilot:

```powershell
& "$Root\run_ocr_visual_regions.ps1" -Pilot
```

## Full batch

After the pilot outputs are reviewed, process only analysis-flagged OCR candidates across all 76 pages:

```powershell
& "$Root\run_ocr_visual_regions.ps1"
```

The default full selection is `ocr_may_be_needed=true`, not all 152 candidates. To deliberately OCR every crop, use `-AllRegions`; this is not the default because many raster visuals are photographs or images without useful text.

## Output

```text
data\processed_documents\render_first_v2\
  DOC_CHEMISTRY_001\visual_region_ocr_v1\
    ocr_manifest.json
    pages\page_0012\region_001_<region-id>.ocr.json
    pages\page_0012\region_001_<region-id>.md
  DOC_ENGLISH_001\visual_region_ocr_v1\...
  visual_region_ocr_runs\
  visual_region_ocr_verification\
```

The OCR verifier checks output hashes, input crop/analysis hashes, source PDF identity, page and region identity, and Markdown character counts.
