# Phase 2 — Hybrid Retrieval Pilot

This branch adds PostgreSQL lexical retrieval and combines it with the existing local Qdrant dense retriever.

## Pipeline

1. Ingestion produces page/evidence records in PostgreSQL. Evidence types remain distinct: native text, OCR text, visual OCR text, visual descriptions, manual annotations, and external references.
2. Migration 002 adds a generated chunk-level `tsvector` using PostgreSQL's `simple` configuration and a GIN index. It is additive; migration 001 is unchanged.
3. Step 23 chunks all evidence records (or one selected document) into deterministic PostgreSQL `htrag.rag_chunks` rows. Default is dry-run; `--apply` persists.
4. Step 24 embeds persisted chunks with the configured BGE-M3 Ollama endpoint and upserts into the existing Qdrant collection. Default is dry-run; `--apply` writes. It never recreates the collection.
5. Hybrid retrieval combines lexical and dense rankings using RRF (k=60), keyed only by `stable_chunk_key`.

## Apply sequence

From the repository root in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\migrations\phase2\APPLY_PHASE2_MIGRATION_002.ps1
powershell -ExecutionPolicy Bypass -File .\migrations\phase2\APPLY_PHASE2_MIGRATION_002.ps1 -Apply
python -m scripts.phase2e_step23_build_pg_chunks --document-id YOUR_DOCUMENT_UUID
python -m scripts.phase2e_step23_build_pg_chunks --document-id YOUR_DOCUMENT_UUID --apply
python -m scripts.phase2e_step24_index_pg_chunks
python -m scripts.phase2e_step24_index_pg_chunks --document-id YOUR_DOCUMENT_UUID --apply
python -m src.rag_v2.hybrid_retrieve "अपना हिन्दी प्रश्न यहाँ लिखें" --document-id YOUR_DOCUMENT_UUID
```

Use the dry-run outputs as review gates before either write step. The migration is a separate explicit database change. Back up the dedicated database before applying it.

## Pilot test document

Use one PDF containing:
- selectable/native text and a scanned page;
- a Hindi paragraph;
- a chart with labels and values;
- a figure/diagram with relationships or arrows;
- a standalone image with meaningful content.

Run the existing native-text, full-page OCR, targeted visual-region OCR, and Qwen visual-description workflow. Confirm each result is represented as the appropriate evidence type with page and region provenance before Step 23. The chunk builder does not itself run OCR or vision.

Test questions should include exact Hindi terms, paraphrases, chart-value questions, figure relationship questions, and questions whose answer is only visible in the image. Inspect whether lexical, dense, and fused retrieval return the right evidence and retain page/evidence provenance.

## Important limitations

- PostgreSQL `simple` text search is token-based and is not Hindi stemming. Dense BGE-M3 retrieval is expected to help with Hindi paraphrases and semantic matching.
- The RRF implementation intentionally ignores legacy Qdrant points without `stable_chunk_key`; this prevents unsafe merging by unrelated IDs. Step 24 creates canonical points for persisted PostgreSQL chunks in the existing collection.
- Qdrant upsert and PostgreSQL status update cannot be one distributed transaction. If a process stops after Qdrant upsert, rerunning Step 24 is safe because point IDs are deterministic.
- This pilot indexes evidence already present in PostgreSQL. It does not add CSV/XLSX/DOCX ingestion adapters. Those are the next format tests after the PDF pilot.
