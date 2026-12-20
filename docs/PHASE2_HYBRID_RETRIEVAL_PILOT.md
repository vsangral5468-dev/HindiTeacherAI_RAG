# Phase 2 — Hybrid Retrieval Pilot

This branch adds PostgreSQL lexical retrieval and combines it with the existing local Qdrant dense retriever.

## Pipeline

1. Ingestion produces page/evidence records in PostgreSQL. Evidence types remain distinct: native text, OCR text, visual OCR text, visual descriptions, manual annotations, and external references.
2. Migration 002 adds a generated chunk-level `tsvector` using PostgreSQL's `simple` configuration and a GIN index. It is additive; migration 001 is unchanged.
3. Step 23 chunks all evidence records (or one selected document) into deterministic PostgreSQL `htrag.rag_chunks` rows. Default is dry-run; `--apply` persists.
4. Step 24 embeds persisted chunks with the configured BGE-M3 Ollama endpoint and upserts into the dedicated RAG V2 Qdrant collection. Default is dry-run; `--apply` writes. The indexer never creates or recreates a collection.
5. Hybrid retrieval combines lexical and dense rankings using RRF (k=60), keyed only by `stable_chunk_key`.

## Qdrant store identity and preparation

The PostgreSQL-backed hybrid pilot uses the dedicated store configured by `RAG_QDRANT_DIR` and `RAG_QDRANT_COLLECTION`. Defaults are:

- Directory: `data/database/qdrant_rag_v2`
- Collection: `hindi_teacher_multimodal_v1`
- Vector size: `RAG_VECTOR_SIZE` (default 1024)
- Distance: cosine

The older `data/database/qdrant_pg_pilot/hindi_teacher_pg_pilot_v1` belongs to the isolated Step 22F pilot for the older three-page `show order.pdf`. It is not the destination for this seven-page PostgreSQL hybrid pilot. Do not point the current pipeline at that older store.

The dedicated collection must be prepared explicitly before indexing. The preparation command defaults to read-only and refuses to create a collection if the directory contains any other collection:

```powershell
python -m scripts.phase2e_step24_prepare_qdrant_collection
python -m scripts.phase2e_step24_prepare_qdrant_collection --apply
```

Only run the second command after reviewing the first output and confirming that the directory is the intended dedicated RAG V2 store. It creates only the configured collection when the directory exists and contains no collections. It never creates the directory, deletes data, or modifies PostgreSQL.

Qdrant path and collection overrides are shared by the indexer, dense retriever and hybrid retriever:

```powershell
$env:RAG_QDRANT_DIR = "F:\\AI_Workspace\\Projects\\HindiTeacherAI_RAG\\data\\database\\qdrant_rag_v2"
$env:RAG_QDRANT_COLLECTION = "hindi_teacher_multimodal_v1"
```

Do not set these to the isolated Step 22F pilot store for this workflow.

## Apply sequence

From the repository root in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\\migrations\\phase2\\APPLY_PHASE2_MIGRATION_002.ps1
powershell -ExecutionPolicy Bypass -File .\\migrations\\phase2\\APPLY_PHASE2_MIGRATION_002.ps1 -Apply
python -m scripts.phase2e_step23_build_pg_chunks --document-id YOUR_DOCUMENT_UUID
python -m scripts.phase2e_step23_build_pg_chunks --document-id YOUR_DOCUMENT_UUID --apply
python -m scripts.phase2e_step24_prepare_qdrant_collection
# Review the output, then explicitly initialize the dedicated empty store:
python -m scripts.phase2e_step24_prepare_qdrant_collection --apply
python -m scripts.phase2e_step24_index_pg_chunks --document-id YOUR_DOCUMENT_UUID
python -m scripts.phase2e_step24_index_pg_chunks --document-id YOUR_DOCUMENT_UUID --apply
python -m src.rag_v2.hybrid_retrieve "अपना हिन्दी प्रश्न यहाँ लिखें" --document-id YOUR_DOCUMENT_UUID
```

Use dry-run outputs as review gates before each write step. The migration is a separate explicit database change. Back up the dedicated database before applying it.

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
- The RRF implementation intentionally ignores legacy Qdrant points without `stable_chunk_key`; this prevents unsafe merging by unrelated IDs. Step 24 creates canonical points for persisted PostgreSQL chunks in the dedicated collection.
- Qdrant upsert and PostgreSQL status update cannot be one distributed transaction. If a process stops after Qdrant upsert, rerunning Step 24 is safe because point IDs are deterministic.
- This pilot indexes evidence already present in PostgreSQL. It does not add CSV/XLSX/DOCX ingestion adapters. Those are the next format tests after the PDF pilot.

## Canonical chunk identity and safe indexing

The PostgreSQL-backed path is the authoritative path for the shared hybrid collection:

- Step 23 creates one deterministic `stable_chunk_key` per evidence chunk.
- `chunk_index` is a document-wide sequence within the corpus version. It must not restart for each evidence record because the database also enforces `UNIQUE(document_id, chunk_index, corpus_version)`.
- Step 24 copies `stable_chunk_key`, document/page/evidence identifiers, `chunk_index`, page number, evidence type, language, corpus version and display metadata into each Qdrant payload.
- The Qdrant point UUID is deterministic from the same stable key.
- Hybrid RRF joins results only by the exact canonical `stable_chunk_key`. It does not merge by matching text, page or a guessed fallback identity.

The file-based `build_index_corpus` output is useful as an intermediate corpus/report, but it does not create PostgreSQL chunk identities. The legacy `index_qdrant` command rejects rows without canonical identities and provenance rather than inserting unjoinable points into the hybrid collection. Do not use the old file-based index launcher as a substitute for Steps 23 and 24.

Visual search remains semantic retrieval over Qwen-generated visual descriptions and targeted visual-region OCR text. Both must first be persisted as distinct PostgreSQL evidence types, then chunked by Step 23 and embedded by Step 24. This is not image-to-image pixel similarity search.

## Incremental rebuild and stale-vector lifecycle

- Step 23 retains the existing `chunk_index` for every unchanged `stable_chunk_key`. New chunks receive new per-document indexes; existing chunks are not renumbered when evidence is added or changed. This preserves the database uniqueness constraint during incremental rebuilds.
- Re-upserting an unchanged, already-indexed chunk preserves its Qdrant point ID and indexed state, avoiding unnecessary re-embedding.
- Step 23 marks chunks absent from the current evidence set (and chunks from older corpus versions) as `stale`.
- Step 24 deletes stale deterministic Qdrant point IDs before marking those PostgreSQL rows `deleted`. If deletion succeeds but the database update fails, rerunning Step 24 safely retries the idempotent deletion.
- Review Step 23 and Step 24 dry-run reports before using `--apply`. Run both apply steps in order so stale vectors are retired and current pending chunks are indexed.

## Gemma answer integration and citation gate

The RAG V2 answer entry point is `python -m src.rag_v2.ask_gemma`. It calls the hybrid PostgreSQL lexical + Qdrant dense + RRF retriever. Hybrid chunks are normalised into run-local source IDs (S1, S2, ...) carrying the canonical stable chunk key, document, filename, PDF page, evidence type, language, region and retrieval channels.

Gemma 3:4B must cite each factual sentence with the supplied source IDs. The mandatory deterministic citation validator checks source-ID existence, exact quoted-text provenance and topic-overlap warnings. FAIL is a hard provenance failure. REVIEW_REQUIRED is a draft-only result, not an approved answer. PROVENANCE_CHECKS_PASSED means only that deterministic provenance checks passed; it does not establish semantic entailment. The local NLI validator remains a separate CPU screening step and must be run against the matching answer/evidence report before any high-stakes use.

The command writes a timestamped report under `data/processed/rag_v2/reports` unless `--report` is supplied. A separate citation-validation JSON file is written alongside it. Use `--document-id` and `--evidence-type` to constrain retrieval where needed.

## Language preservation in PostgreSQL chunks

Step 23 derives each chunk language from page language first, then document language metadata and evidence provenance. It normalises common language names (for example Hindi -> hi, English -> en) and preserves valid ISO-style language tags. Legacy unit fixtures without language metadata remain und; the live PostgreSQL query supplies available metadata.

## Workspace-portable launchers

The Phase 2 launchers resolve the project root from their own script location. Python is resolved in this order: HINDI_TEACHER_PYTHON, the workspace-level Environments/HindiTeacherAI_RAG virtual environment, then a project .venv. The query launcher uses hybrid retrieval, and the Gemma launcher defaults to gemma3:4b. The old file-corpus index launcher delegates to the canonical PostgreSQL stable-chunk pipeline instead of creating a parallel index.

After an explicit apply run, the PowerShell index launcher reads the generated verification report and stops unless PostgreSQL and Qdrant report a clean hybrid-ready state. A dry-run remains non-writing and does not require the hybrid-ready flag to be true.

## Phase 2 Python runtime dependencies

The PostgreSQL/Qdrant hybrid runtime requires the Python packages listed in `requirements-phase2.txt`. From the project root, run `scripts/PHASE2_INSTALL_REQUIREMENTS.ps1` once if the project environment does not already contain them. This installs psycopg 3 with its binary wheel and the repository-tested qdrant-client 1.20.0. Bodhan IndicOCR remains in its separate environment; this does not install or merge OCR dependencies.

## Read-only PostgreSQL/Qdrant consistency verification

The verification command checks canonical stable chunk keys and recorded Qdrant point IDs for indexed rows, then retrieves those exact points from the existing Qdrant collection in bounded batches. Hybrid readiness requires indexed PostgreSQL chunks for the pilot corpus version, no pending/failed/stale chunks, a compatible Qdrant collection, and exact point-ID/payload matches. It does not create, delete, or upsert database or Qdrant data.

## Retrieval publication and corpus-version isolation

PostgreSQL lexical retrieval returns only chunks whose indexing status is indexed and whose corpus_version equals the canonical config.CORPUS_VERSION. Qdrant dense retrieval applies the same corpus-version filter, preventing legacy, stale or unrelated points from entering hybrid results.

## Embedding response validation and indexing verification

Step 24 validates the full BGE-M3 response before Qdrant upsert: non-empty input, response count, vector dimensions, numeric values and finite values. Before changing PostgreSQL chunk status, it retrieves every upserted point and verifies the exact deterministic point ID and stable_chunk_key payload. It then verifies the committed PostgreSQL point ID and indexed status. A successful report is emitted only after both stores pass these checks. Qdrant and PostgreSQL still do not share a distributed transaction; deterministic IDs make retries idempotent.
