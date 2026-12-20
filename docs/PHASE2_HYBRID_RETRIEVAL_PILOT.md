# Phase 2 — Hybrid Retrieval Pilot

This branch adds PostgreSQL lexical retrieval and combines it with the existing local Qdrant dense retriever.

## Pipeline

1. Ingestion produces page/evidence records in PostgreSQL. Evidence types remain distinct: native text, OCR text, visual OCR text, visual descriptions, manual annotations, and external references.
2. Migration 002 adds a generated chunk-level `tsvector` using PostgreSQL's `simple` configuration and a GIN index. It is additive; migration 001 is unchanged.
3. Step 23 chunks all evidence records (or one selected document) into deterministic PostgreSQL `htrag.rag_chunks` rows. Default is dry-run; `--apply` persists.
4. Prepare the dedicated RAG V2 Qdrant collection explicitly (separate dry-run and `--apply` preparation command). Step 24 then embeds persisted chunks with the configured BGE-M3 Ollama endpoint and upserts into that existing collection. The indexer never creates or recreates a collection.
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


## Canonical chunk identity and safe indexing

The PostgreSQL-backed path is the authoritative path for the shared hybrid collection:

- Step 23 creates one deterministic `stable_chunk_key` per evidence chunk.
- `chunk_index` is a document-wide sequence within the corpus version. It must not restart for each evidence record because the database also enforces `UNIQUE(document_id, chunk_index, corpus_version)`.
- Step 24 copies `stable_chunk_key`, document/page/evidence identifiers, `chunk_index`, page number, evidence type, language, corpus version and display metadata into each Qdrant payload.
- The Qdrant point UUID is deterministic from the same stable key.
- Hybrid RRF joins results only by the exact canonical `stable_chunk_key`. It does not merge by matching text, page or a guessed fallback identity.

The file-based `build_index_corpus` output is useful as an intermediate corpus/report, but it does not create PostgreSQL chunk identities. The legacy `index_qdrant` command now rejects rows without canonical identities and provenance rather than inserting unjoinable points into the hybrid collection. Do not use the old file-based index launcher as a substitute for Steps 23 and 24.

Visual search remains semantic retrieval over Qwen-generated visual descriptions and targeted visual-region OCR text. Both must first be persisted as distinct PostgreSQL evidence types, then chunked by Step 23 and embedded by Step 24. This is not image-to-image pixel similarity search.


## Incremental rebuild and stale-vector lifecycle

- Step 23 retains the existing `chunk_index` for every unchanged `stable_chunk_key`. New chunks receive new per-document indexes; existing chunks are not renumbered when evidence is added or changed. This preserves the database uniqueness constraint during incremental rebuilds.
- Re-upserting an unchanged, already-indexed chunk preserves its Qdrant point ID and indexed state, avoiding unnecessary re-embedding.
- Step 23 marks chunks absent from the current evidence set (and chunks from older corpus versions) as `stale`.
- Step 24 deletes stale deterministic Qdrant point IDs before marking those PostgreSQL rows `deleted`. If deletion succeeds but the database update fails, rerunning Step 24 safely retries the idempotent deletion.
- Review Step 23 and Step 24 dry-run reports before using `--apply`. Run both apply steps in order so stale vectors are retired and current pending chunks are indexed.


## Gemma answer integration and citation gate

The RAG V2 answer entry point is python -m src.rag_v2.ask_gemma. It now calls
the hybrid PostgreSQL lexical + Qdrant dense + RRF retriever, not the legacy
dense-only retriever. Hybrid chunks are normalised into run-local source IDs
(S1, S2, ...) carrying the canonical stable chunk key, document, filename,
PDF page, evidence type, language, region and retrieval channels.

Gemma 3:4B must cite each factual sentence with the supplied source IDs. The
mandatory deterministic citation validator checks source-ID existence, exact
quoted-text provenance and topic-overlap warnings. FAIL is a hard provenance
failure. REVIEW_REQUIRED is a draft-only result, not an approved answer.
PROVENANCE_CHECKS_PASSED means only that deterministic provenance checks
passed; it does not establish semantic entailment. The local NLI validator
remains a separate CPU screening step and must be run against the matching
answer/evidence report before any high-stakes use.

The command writes a timestamped report under
data/processed/rag_v2/reports unless --report is supplied. A separate
citation-validation JSON file is written alongside it. Use --document-id
and --evidence-type to constrain retrieval where needed.

## Language preservation in PostgreSQL chunks

Step 23 now derives each chunk language from page language first, then
document language metadata and evidence provenance. It normalises common
language names (for example Hindi -> hi, English -> en) and preserves valid
ISO-style language tags. Legacy unit fixtures without language metadata
remain und; the live PostgreSQL query supplies available metadata.


## Workspace-portable launchers

The Phase 2 launchers now resolve the project root from their own script location.
Python is resolved in this order: HINDI_TEACHER_PYTHON, the workspace-level
Environments/HindiTeacherAI_RAG virtual environment, then a project .venv.
The query launcher uses hybrid retrieval, and the Gemma launcher defaults to
gemma3:4b. The old file-corpus index launcher delegates to the canonical
PostgreSQL stable-chunk pipeline instead of creating a parallel index.

After an explicit -Apply run, the PowerShell index launcher reads the generated
verification report and stops unless PostgreSQL and Qdrant report a clean
hybrid-ready state. A dry-run remains non-writing and does not require the
hybrid-ready flag to be true.


## Phase 2 Python runtime dependencies

The PostgreSQL/Qdrant hybrid runtime requires the Python packages listed in
requirements-phase2.txt. From the project root, run
scripts/PHASE2_INSTALL_REQUIREMENTS.ps1 once if the project environment does
not already contain them. This installs psycopg 3 with its binary wheel and
the repository-tested qdrant-client 1.20.0. Bodhan IndicOCR remains in its
separate environment; this does not install or merge OCR dependencies.


## Read-only PostgreSQL/Qdrant consistency verification

The verification command now checks more than aggregate point counts. It opens
PostgreSQL in a read-only transaction, obtains the canonical stable chunk keys
and recorded Qdrant point IDs for indexed rows, then retrieves those exact
points from the existing Qdrant collection in bounded batches.

Hybrid readiness requires all of the following:

- PostgreSQL is reachable and has indexed chunks for the pilot corpus version.
- No pending, failed, or stale chunks remain for that corpus version.
- The existing Qdrant collection is present and its configured vector size
  matches RAG_VECTOR_SIZE.
- Every indexed PostgreSQL chunk has a recorded Qdrant point ID, that point
  exists, and its stable_chunk_key payload exactly matches PostgreSQL.

A large Qdrant points_count is not accepted as a substitute for matching
canonical points. Legacy or unrelated points may remain in the collection;
they cannot make a missing or mismatched canonical point pass. The verifier
does not create, delete, upsert, or otherwise modify PostgreSQL or Qdrant data.
Its only output write is the local verification_report.json file.

The new unit tests cover missing canonical points, vector dimension mismatch,
pending/failed/stale chunks, unavailable stores, and the zero-indexed-chunk
case. Live acceptance still requires running the verifier against the user's
actual PostgreSQL database and Qdrant collection.


## Retrieval publication and corpus-version isolation

PostgreSQL lexical retrieval now returns only chunks whose indexing status is
`indexed` and whose corpus_version equals the canonical
`config.CORPUS_VERSION`. Pending or failed chunks are not answer evidence,
even if their text is already present in PostgreSQL.

Qdrant dense retrieval applies the same corpus-version filter on every query,
in addition to any document and evidence-type filters. This prevents legacy,
stale, or unrelated points left in the shared collection from entering the
hybrid result set. The corpus version is defined once in RAG V2 configuration
and reused by chunk building, verification, and both retrieval channels.

Regression tests assert SQL parameter ordering, indexed-only PostgreSQL
selection, current-corpus filtering, and the combination of document and
evidence-type constraints.


## Embedding response validation before Qdrant writes

The Step 24 embedding client now validates the entire batch response before
constructing or upserting Qdrant points. It rejects empty input, response-count
mismatches, incorrect vector dimensions, booleans/non-numeric values, and
non-finite values (NaN or positive/negative infinity). Valid numeric values
are normalised to Python floats. Network, invalid UTF-8, and invalid JSON
failures are surfaced as explicit runtime errors.

This prevents malformed embedding output from reaching the vector store.
Regression tests cover all of these rejection paths. The tests do not replace
a live Ollama/BGE-M3 inference check on the target Windows machine.


## Dedicated Qdrant store identity and preparation

The PostgreSQL-backed hybrid pilot uses the dedicated store configured by
`RAG_QDRANT_DIR` and `RAG_QDRANT_COLLECTION`. Defaults are
`data/database/qdrant_rag_v2` and `hindi_teacher_multimodal_v1`.
The configured embedding dimension defaults to 1024 and the required distance
metric is cosine.

The older `data/database/qdrant_pg_pilot/hindi_teacher_pg_pilot_v1` belongs
to the isolated Step 22F pilot for the older three-page `show order.pdf`.
It is not the destination for the current seven-page PostgreSQL hybrid pilot.
Keep that older store separate and unchanged.

Run the preparation command first in read-only mode:

```powershell
python -m scripts.phase2e_step24_prepare_qdrant_collection
```

It reports whether the configured collection already exists and is compatible.
If the dedicated directory exists but has no collections, it reports
`DRY_RUN_READY`. Only after reviewing that output and confirming the path,
explicitly run:

```powershell
python -m scripts.phase2e_step24_prepare_qdrant_collection --apply
```

The preparation command creates only the configured collection when the
directory already exists and contains no collections. It refuses to create
the directory, refuses to add a collection alongside other collections, and
never deletes or recreates anything. It does not access PostgreSQL.

The Qdrant directory and collection can be overridden consistently for the
indexer and retrieval code with `RAG_QDRANT_DIR` and
`RAG_QDRANT_COLLECTION`. Do not set these to the isolated Step 22F pilot
store for the current workflow.

Step 24 now validates the existing collection's unnamed dense vector size
and cosine distance before any write. After each upsert it retrieves the exact
deterministic point IDs and checks their `stable_chunk_key` payloads before
updating PostgreSQL. It then verifies the committed PostgreSQL point IDs and
indexed statuses. A success report is emitted only after these checks pass.


## Dedicated Qdrant store identity and preparation

The PostgreSQL-backed hybrid pilot uses the dedicated store configured by
`RAG_QDRANT_DIR` and `RAG_QDRANT_COLLECTION`. Defaults are
`data/database/qdrant_rag_v2` and `hindi_teacher_multimodal_v1`.
The configured embedding dimension defaults to 1024 and the required distance
metric is cosine.

The older `data/database/qdrant_pg_pilot/hindi_teacher_pg_pilot_v1` belongs
to the isolated Step 22F pilot for the older three-page `show order.pdf`.
It is not the destination for the current seven-page PostgreSQL hybrid pilot.
Keep that older store separate and unchanged.

Run the preparation command first in read-only mode:

```powershell
python -m scripts.phase2e_step24_prepare_qdrant_collection
```

It reports whether the configured collection already exists and is compatible.
If the dedicated directory exists but has no initialized Qdrant metadata or
collections, it reports `DRY_RUN_READY` without opening or initializing the
local Qdrant store. Only after reviewing that output and confirming the path,
explicitly run:

```powershell
python -m scripts.phase2e_step24_prepare_qdrant_collection --apply
```

The preparation command creates only the configured collection when the
directory already exists and contains no collections. It refuses to create
the directory, refuses to add a collection alongside other collections, and
never deletes or recreates anything. It does not access PostgreSQL.

The Qdrant directory and collection can be overridden consistently for the
indexer, dense retriever and hybrid retriever with `RAG_QDRANT_DIR` and
`RAG_QDRANT_COLLECTION`. Do not set these to the isolated Step 22F pilot
store for the current workflow.

Step 24 validates the existing collection's unnamed dense vector size and
cosine distance before any write. After each upsert it retrieves the exact
deterministic point IDs and checks their `stable_chunk_key` payloads before
updating PostgreSQL. It then verifies the committed PostgreSQL point IDs and
indexed statuses. A success report is emitted only after these checks pass.
