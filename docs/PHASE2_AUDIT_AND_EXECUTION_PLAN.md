# HindiTeacherAI_RAG — Repository Audit and Phase 2 Entry Plan

Audit date: 2026-12-15  
Audited base: `main` commit `838fbc12c447523b9ab4267ccda2ccfe47405cc1`  
Working ref: `phase2/architecture-audit`

## 1. Executive status

The audit branch contains the source snapshot plus project vision, architecture, document-processing, 32 GB runtime, roadmap, and this execution plan. The code audit remains **static**: this environment can inspect and commit GitHub files but cannot execute the user's Windows PC, access its F: drive, run the local test suite, or connect to the user's PostgreSQL/Qdrant/model servers.

The original `main` snapshot had 53 blobs. The audit branch now adds documentation. This does not resolve the separate blocker that the owner's local untracked source, test, migration, requirements, lock, and Phase 2A/2E files have not yet been reconciled into GitHub.

## 2. Requirements to preserve

- Local/offline, CPU-first execution on Intel Core i9-14900K, 32 GB RAM, no NVIDIA GPU; no Docker.
- Indian Government document knowledge scope, Hindi and English, with room for additional Indian languages.
- Inputs: PDF, DOCX, XLSX, CSV, JPG and PNG.
- Bodhan IndicOCR remains the OCR engine.
- Qwen3.5-9B Q4_K_M is the selective visual-intelligence model.
- Gemma 3:4B remains the RAG answer-generation model unless a separately approved decision changes that role.
- BGE-M3 remains the embedding model; local Qdrant remains the vector store; PostgreSQL remains the metadata, registry and transactional persistence store.
- Preserve page numbers, source hashes, evidence IDs, coordinates/bounding boxes, extraction method, language, model provenance and citations.
- Load heavyweight models sequentially where possible; do not assume concurrent model residency fits the target machine.
- No mathematics scope in this integration phase.
- Do not delete the older vision model weights, historical results, source documents or derived OCR/visual data until the replacement is integrated, tested, switched into production and explicitly verified. The agreed later clean-slate step removes old source documents and their derived OCR/visual data, then ingests a fresh Hindi/English corpus. Preserve code, schemas, reusable scripts and comparison/audit reports.

## 3. Findings and implementation status

| ID | Finding | Current state |
|---|---|---|
| F-01 | Remote source baseline incomplete; local untracked files are not reconciled | BLOCKER |
| F-02 | OCR profiler used stale absolute paths and private cleanup fields | PATCHED ON AUDIT BRANCH; runtime test pending |
| F-03 | OCR bridge closed private Bodhan internals | PATCHED ON AUDIT BRANCH; runtime test pending |
| F-04 | Main adapter dispatcher supports PDF/DOCX/XLSX/CSV only; JPG/PNG path missing | OPEN |
| F-05 | PDF native extraction and OCR bridge need one page-level orchestration workflow | OPEN |
| F-06 | Gemma answer output is marked NOT_VALIDATED; no mandatory claim gate | OPEN |
| F-07 | Inspected retrieval path is dense-only; PostgreSQL lexical retrieval/RRF missing | OPEN |
| F-08 | PostgreSQL/Qdrant publication recovery not proven end-to-end | OPEN |
| F-09 | Qwen 9B endpoint/model/runtime/memory lifecycle unverified on target PC | OPEN |
| F-10 | Reproducible setup, complete test entry points, migrations and dependency locks absent from remote snapshot | BLOCKER |

### F-02 — OCR profiler

The profiler now accepts an image path and model directory through command-line arguments or environment variables (`BODHAN_PROFILE_IMAGE`, `BODHAN_MODEL_DIR`). It derives the project root from the script location for its default report directory, validates the image before loading the model, and calls the public `IndicOCR.close()` API. The former E: drive paths and hardcoded test image have been removed.

### F-03 — OCR bridge cleanup

The bridge now calls the public `IndicOCR.close()` method rather than reaching into private `_ocr` and `_layout` internals. It raises an explicit compatibility error if the installed engine does not expose the public method. Exception-path and real-engine validation are still required on the target machine.

## 4. Remaining confirmed architecture gaps

### F-04 — Image ingestion

The dispatcher does not yet support JPG/PNG. This must not be solved by adding a dummy adapter that returns empty evidence. The image path must validate the image, preserve dimensions/orientation/hash, run Bodhan OCR with region provenance, optionally route visual-only tasks to Qwen, and emit the common evidence contract. The existing OCR bridge currently accepts PDF pages only, so the image adapter and OCR service boundary must be designed together.

### F-05 — Page-wise PDF orchestration

The native PDF adapter and OCR bridge are separate. A single orchestration layer must decide per page whether native text is usable, OCR is required, or visual analysis adds value. It must prevent duplicate evidence and retain page-level provenance. Existing Phase 2A/2E local work must be reviewed before replacing or duplicating this orchestration.

### F-06 — Citation and claim validation

`ask_gemma.py` currently writes `validation_status: NOT_VALIDATED`. The validator implementation and tests referenced in prior local work are not in the currently reviewed GitHub tree. Do not invent an import path or implement a weaker replacement. First reconcile the actual validator source and tests, then wire it as a mandatory gate.

### F-07 — Hybrid retrieval

The current `retrieve.py` path embeds the query with BGE-M3 and queries Qdrant. PostgreSQL lexical search and reciprocal-rank fusion are not implemented in this path. Before modifying retrieval, inspect the complete local schema/migrations and Phase 2A/2E files, then implement a single stable result contract and test filters, ranking, Hindi/English queries, exact identifiers, and duplicate evidence.

### F-08 — Durable publication

PostgreSQL and Qdrant are separate persistence systems. Their consistency requires idempotent writes, durable indexing jobs/outbox, retry and reconciliation, and failure-injection tests. The remote snapshot alone does not establish these guarantees.

### F-09 — Qwen runtime

The configured local endpoint is `http://127.0.0.1:8089/v1/chat/completions`. The actual server executable, model file, multimodal request compatibility, process ownership, startup/shutdown, memory peak, and sequential coexistence policy must be validated on the i9/32 GB Windows PC. Do not claim this gate passed based on configuration alone.

## 5. Phase 2 execution gates

| Gate | Required evidence | State |
|---|---|---|
| P2-0 Complete source baseline | All active/legacy code, tests, migrations, manifests, locks and Phase 2A/2E artifacts inventoried and committed | BLOCKED |
| P2-1 Schema and migration audit | PostgreSQL schema + migrations reviewed; rollback plan tested | BLOCKED on P2-0 |
| P2-2 Ingestion integration | PDF/DOCX/XLSX/CSV/JPG/PNG with stable IDs and source locations | NOT STARTED |
| P2-3 OCR/visual integration | Bodhan public cleanup, Qwen 9B selective processing and model lifecycle verified | PATCHED, NOT TESTED |
| P2-4 Durable publication | PostgreSQL transaction/outbox/reconciliation + Qdrant consistency tests | NOT STARTED |
| P2-5 Hybrid retrieval | PostgreSQL lexical + Qdrant dense + RRF tests | NOT STARTED |
| P2-6 Grounded generation | Gemma 3:4B + real citation/claim validator; unsupported claims rejected | BLOCKED on validator source reconciliation |
| P2-7 End-to-end acceptance | Hindi/English corpus, recovery, provenance and performance tests on target PC | NOT STARTED |
| P2-8 Clean-slate corpus reset | Only after P2-7 PASS; archive/backup and verified cleanup of old source and derived data | LOCKED |

## 6. Immediate actions

1. Reconcile the local untracked files from the user's F: working copy. Review secrets and private data before pushing.
2. Review the real Phase 2A/2E schema, migrations, persistence code, validator source, tests, dependency manifests and startup scripts.
3. Run tests locally and attach logs/results to the audit branch.
4. Validate the two Bodhan cleanup patches with the installed package, including normal and exception paths.
5. Only then implement page-wise PDF/image OCR orchestration, hybrid retrieval, and mandatory answer validation against the real schema and validator.
6. Keep all source documents, old OCR/visual outputs, model weights, and database state intact until the final acceptance gate and explicit clean-slate approval.

## 7. Explicit non-goals for this phase

- No mathematics features.
- No replacement of Bodhan IndicOCR.
- No replacement of Gemma 3:4B as answer generator by Qwen 9B.
- No deletion of legacy code before comparison and migration sign-off.
- No deletion of model weights or old document/OCR/visual data before the final acceptance gate.
- No Docker deployment.
