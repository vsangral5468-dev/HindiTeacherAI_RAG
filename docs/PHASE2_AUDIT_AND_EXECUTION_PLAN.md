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


## 8. Local inventory received on 2026-12-15

The owner supplied a Git Bash inventory from `F:\\AI_Workspace\\Projects\\HindiTeacherAI_RAG`. This is evidence of local file presence only; it is not evidence that these files have passed tests or are safe to publish.

### Confirmed local additions not yet tracked

- Phase 2A: `PHASE2A_POSTGRES_ADAPTER/` contains a README, PostgreSQL requirement, verification script, a PostgreSQL store implementation and a unit test.
- Phase 2E Step 3: `Phase2E_Step3_PostgreSQL_Mapping/` contains an installer, README, mapping implementation and mapping test.
- PostgreSQL: `migrations/phase2/001_initial_national_document_schema.sql`, `actual_schema_snapshot.sql`, and `APPLY_HINDITEACHERAI_POSTGRES.ps1`.
- Validation: `citation_validator.py`, `citation_quality_validator_v2.py`, `semantic_nli_validator.py`, `semantic_nli_validator_v2.py`, plus validator tests and NLI setup/verification scripts.
- Tests: `tests/`, `tests_ingestion_v3/`, `tests_phase2e/`, `tests_step21c2/`, and `tests_step21c3/`.
- Dependencies: `requirements-ocr-download.txt`, `requirements-ocr-lock.txt`, `requirements-rag-lock.txt`, and the Phase 2A PostgreSQL requirement.
- Startup and operational scripts: root BAT/PS1 files and numerous scripts under `scripts/`.

### Local Git state and immediate cautions

- The inventory reports the local checkout on `main` at `838fbc1`, tracking `origin/main`. The remote `phase2/architecture-audit` branch exists at `1652fb0f7c7a07ce67af581eb02470e29b7f9c8c`, but was not present in the local checkout's displayed remote-tracking refs at inventory time.
- The tracked local change to `src/ocr/profile_bodhan_stages.py` is **not** the audited portability patch. It restores hardcoded E: drive model paths and accesses private parser internals. Do not stage this version. Restore the audited version from the audit branch after fetching it, or manually reapply the reviewed patch; retain a backup of the local file first.
- The two local SQLite files found under `data/database/` and `database/metadata/` are runtime databases and must remain untracked.
- The lockfile display contains suspicious leading replacement/BOM characters on the first package line. Validate encoding and parseability before committing either lockfile.
- The OCR lock and RAG lock are pinned package inventories, not proof of a reproducible clean install. Verify Python version, platform markers, wheel availability and dependency consistency before treating them as authoritative.
- The Phase 2A and Phase 2E mapping folders contain copies of files also present under the main `src/` and `tests_phase2e/` trees. Compare hashes/diffs and select one canonical implementation; do not commit duplicate parallel source trees without documenting why.
- The local inventory also lists temporary/ambiguous artifacts such as `tatus --short`, `new architecutre.txt`, `strutured ocr.txt`, `*.before_9b_testfix`, and generated audit JSON. Exclude these from staging unless a deliberate review establishes their value and safe content.
- The local `.gitignore` excludes private data, model weights, databases, logs, backups, and generated outputs. Keep those protections. Do not force-add ignored data.

### Revised P2-0 reconciliation plan

1. Fetch origin and verify the remote audit branch locally. Create a separate local integration branch from `phase2/architecture-audit`; do not commit these additions to `main`.
2. Preserve the modified profiler file outside the worktree, then restore/reapply the audited portable implementation.
3. Compare the Phase 2A and Phase 2E duplicate source/test files against canonical `src/` and `tests_*` paths. Keep one canonical copy.
4. Inspect SQL migration order, idempotency, destructive statements, schema snapshot provenance, and rollback behavior before staging.
5. Inspect all validator implementations and tests; choose the authoritative validator based on behavior and test coverage, not filename or version number alone.
6. Validate dependency lock encodings and installability in clean, isolated environments. Do not combine OCR and RAG environments without a compatibility review.
7. Review startup scripts for absolute drive paths, embedded credentials, unsafe cleanup commands, model/database deletion, and assumptions about services.
8. Stage only reviewed source, migrations, tests, dependency manifests, documentation, and safe scripts. Run the complete applicable local test suite before commit and record exact commands/results.
9. Keep runtime databases, private corpus files, OCR/visual outputs, model weights, logs, backups, and generated per-document reports out of Git.

P2-0 remains **BLOCKED** until the above review, local test execution, and commit verification are complete. No local tests or database operations were performed by this remote audit.


## 9. Phase 2 source reconciliation — comparison results received 2026-12-15

The owner supplied a SHA-256 and unified-diff report comparing the duplicate local Phase 2A/2E files with the canonical files already under `src/`.

### Phase 2A PostgreSQL store

| File | SHA-256 |
|---|---|
| `PHASE2A_POSTGRES_ADAPTER/src/rag_v2/postgres_store.py` | `3460af8a6ea11ff73693a84916abc4eda1e95a76b3643e1f788121d5865ae35d` |
| `src/rag_v2/postgres_store.py` | `a2e54d673a0f1e809e32e5fcaca616e48eecd79c230524d9df06414f3cbd58bf` |

The files are materially different. The canonical `src/rag_v2/postgres_store.py` is the more complete implementation in the supplied diff: it includes required-text validation, deterministic UUID generation for child records, and additional upsert operations for contacts, dates, identifiers, parties, relationships, organizations, jurisdictions, and indexing-outbox events. The Phase 2A copy omits those helpers and operations and has weaker validation in several paths.

**Decision:** Do not overwrite the canonical source with the Phase 2A copy. Retain the canonical `src/rag_v2/postgres_store.py` as the implementation under review. The Phase 2A README, dependency declaration, verification script, and tests may still contain useful installation/verification material, but must be checked against the canonical API before selectively integrating them.

### Phase 2E PostgreSQL mapping

| File | SHA-256 |
|---|---|
| `Phase2E_Step3_PostgreSQL_Mapping/src/ingestion_v3/government_bridge/postgres_mapping.py` | `b14c8317ac5dec4e3431c7d51142cf67e06c3d23bdc669bedf6746c761c75597` |
| `src/ingestion_v3/government_bridge/postgres_mapping.py` | `51b9fb68a8fbfa5b31c21cfec3ae1eb35d7cd1b737c2a88652f722dad67894c1` |

The canonical `src/` mapping includes `_bbox_from_locator()`, which supports a bbox supplied either directly or under `locator.extra`, and `_search_text()`, which deterministically builds searchable text from document metadata and evidence/page text. The duplicate Phase 2E copy removes both helpers, uses only the direct bbox field, and uses only explicit metadata.search_text. This can lose bounding-box and searchable evidence content.

The mapping test in the duplicate Phase 2E folder and `tests_phase2e/test_postgres_mapping.py` has identical SHA-256:
`57ee45a22b71178567802dece4e4315cd185c6e264ed1ee660b82cf339acbf57`.

**Decision:** Keep the canonical `src/ingestion_v3/government_bridge/postgres_mapping.py`. Do not replace it with the reduced duplicate. Keep one canonical mapping test under `tests_phase2e/`; do not add a second copy.

### Updated reconciliation status

- Duplicate-source comparison: **COMPLETE** for the two reported pairs.
- Canonical source selection: **DECIDED** — retain both existing `src/` implementations.
- Phase 2A supporting README/requirements/verification/test integration: **PENDING API and test review**.
- Phase 2E installer/README integration: **PENDING script safety and schema review**.
- PostgreSQL migration/schema audit: **PENDING**.
- Validator selection and integration: **PENDING**.
- Full local test execution: **PENDING; no tests are represented as passed by this report**.
- P2-0 repository baseline: **IN PROGRESS / NOT COMPLETE** until reviewed files are safely staged, committed and verified on this branch.

This comparison is based on the owner's supplied diff report; the local source files themselves have not been executed in this environment.
