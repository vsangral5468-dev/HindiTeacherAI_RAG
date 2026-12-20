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

## 10. PostgreSQL migration, schema snapshot and persistence audit — 2026-12-15

The owner supplied the Phase 2 migration SQL, a PostgreSQL schema dump, and the PowerShell apply script. The SQL snapshot identifies PostgreSQL 16.15. This is a static source/schema review; no database connection, migration execution, write, or local test was performed during this audit.

### Schema-to-snapshot inventory

A direct object-name comparison found all **13/13 expected tables** and **31/31 expected indexes** from migration `001_initial_national_document_schema.sql` in `actual_schema_snapshot.sql`; no missing or extra table/index names were found.

The schema covers:
- `htdoc`: migration ledger, jurisdictions, organizations, documents, pages, evidence, identifiers, dates, parties, contacts and document relationships.
- `htrag`: RAG chunks and indexing outbox.
- Foreign keys connect document/page/evidence/chunk records and organization/jurisdiction references. The snapshot includes the expected search-vector trigger and outbox sequence.

The supplied snapshot is a schema dump. It proves that these schema objects appear in the dump, but it does **not** prove that the migration ledger contains the expected row/checksum, that application credentials can use the schema, or that live data writes and rollback behavior work.

### Installer safety finding — ACTION REQUIRED

`APPLY_HINDITEACHERAI_POSTGRES.ps1` defaults to PostgreSQL 16 binaries, host `127.0.0.1`, port `5432`, database `hindi_teacher_ai`, and user `postgres`. Without `-Apply`, it performs a preflight and exits without applying the migration.

**Safety defect:** when `-Apply` is supplied and the target database already exists, the script prints that the database exists and then continues to execute the migration against it. This contradicts its message that no existing database will be modified. The migration creates schemas/tables/indexes and drops/recreates the named search trigger; it is therefore a database modification. `CREATE TABLE IF NOT EXISTS` is not a sufficient compatibility guard for an existing database containing same-named but incompatible objects.

Required correction before operational use:
1. Make the default apply path refuse an already-existing target database.
2. If applying to an existing dedicated database is required, require a separate explicit opt-in switch and run preflight checks for database identity, expected schemas, migration ledger, and object compatibility before any DDL.
3. Make the output accurately state which existing objects may be created/replaced.
4. Check whether migration 001 is already recorded and compare its stored checksum with the exact migration file; stop on mismatch rather than silently treating it as a clean repeat.
5. Avoid interpolating an arbitrary database parameter into SQL. Use a safely quoted/literal-safe parameter approach for the database existence query.
6. Test the installer against a disposable empty database, an existing unrelated database, an already-initialized target, and a deliberately partial/incompatible schema. Do not test against the user's live database first.

The current script's checksum update occurs after the migration transaction commits. If that second command fails, the schema can be committed while the ledger retains the placeholder `GENERATED_BY_APPLY_SCRIPT`. A rerun can update the checksum, but the migration should be improved so the authoritative checksum is inserted/verified in a controlled way and a partial operational state is clearly reported.

### Schema design findings to resolve or explicitly accept

- The document/page/evidence model retains source hash, page number, bounding-box JSON, extraction method, model, confidence, verification status and provenance. This is a sound foundation for evidence traceability.
- The database does not enforce that `evidence_records.page_id` belongs to the same `document_id`, or that `page_number` matches the referenced page. The current persistence coordinator resolves page IDs from the same manifest, but a composite integrity constraint or equivalent database-side validation would protect other writers too.
- `page_sha256` has no 64-hex validation constraint, unlike `documents.source_sha256` and the application-generated chunk digest. Add validation if the field is intended to be a guaranteed SHA-256 value.
- `evidence_records.bbox` is unrestricted JSONB at the database layer. The mapper accepts an object/list but does not validate coordinate shape, bounds, coordinate system, or image dimensions. Keep the complete locator in provenance and add a dedicated bbox contract/validator before accepting spatial evidence as trusted.
- `htrag.rag_chunks.evidence_type` is free text, whereas `htdoc.evidence_records.evidence_type` is constrained. Align the allowed values or document why chunk-level categories intentionally differ.
- `indexing_outbox` has a pending/failed partial index and status/attempt fields, but no database-enforced idempotency key, lease/claim timestamp, or nonnegative-attempt constraint. The current persistence code uses a transaction-scoped advisory lock and a JSONB payload lookup to deduplicate document-content events; the future worker still needs atomic claim/lease, retry, poison-event and reconciliation tests.
- The document search vector uses the PostgreSQL `simple` configuration. This avoids English stemming assumptions and supports tokenized lexical matching, but it is not a Hindi morphological analyzer. Treat it as one lexical retrieval signal, not a complete Hindi search solution; evaluate real Hindi/English query recall before tuning hybrid retrieval.
- The migration's optional `pg_trgm` block is safe when the extension is unavailable, but fuzzy matching must not be considered active merely because the migration succeeded.

### Canonical application-code compatibility review

The canonical `src/rag_v2/postgres_store.py` SQL targets columns present in the supplied migration. It includes deterministic child-row IDs for selected entity types, required-text and JSONB type validation, and upserts for the document's related entity tables and indexing outbox.

The canonical `src/ingestion_v3/government_bridge/postgres_mapping.py` maps the Phase 2E manifest into document/page/evidence records, preserves the locator and extraction provenance, promotes bbox from either the direct locator or `locator.extra`, and constructs deterministic search text from metadata and evidence/page text. It maps OCR evidence to `ocr_text`, visual/vision/Qwen evidence to `visual_description`, and other supported extracted text to `native_text`, matching the migration's evidence-type check.

The canonical `persistence.py` defaults to dry-run, writes document/pages/evidence and an indexing outbox event within one PostgreSQL transaction, requires a source SHA-256 for real persistence, and performs no Qdrant writes. This is a useful transactional boundary, but it is not yet proof of PostgreSQL-to-Qdrant publication or recovery. The outbox consumer and end-to-end failure recovery remain open.

### Gate status after this review

| Item | Status |
|---|---|
| Migration/snapshot table and index inventory | REVIEWED: 13/13 tables and 31/31 indexes present |
| Snapshot proves migration ledger row/checksum | NOT PROVEN: supplied dump is schema-only |
| Installer safety | CHANGE REQUIRED before `-Apply` |
| Canonical store/mapping/persistence SQL-column compatibility | STATIC REVIEW COMPLETE |
| Evidence cross-page integrity and bbox validation | HARDENING REQUIRED |
| Outbox worker, Qdrant publication and recovery | NOT IMPLEMENTED/NOT ACCEPTANCE-TESTED |
| Migration execution, rollback and local tests | NOT RUN |
| P2-1 schema and migration audit | IN PROGRESS; not accepted until installer fix and disposable-DB validation |

No migration was executed and no existing database, Qdrant collection, corpus, OCR output or model file was changed by this review.

## 11. PostgreSQL installer correction — 2026-12-15

The uploaded migration and installer were added to the audit branch. Migration 001's SQL statements and schema definition were preserved from the supplied SQL; line endings were normalized to UTF-8 LF; the checksum is recorded by the installer after successful transactional DDL rather than changing the migration SQL text.

### Installer changes committed

- `migrations/phase2/APPLY_HINDITEACHERAI_POSTGRES.ps1` validates the database name against a conservative identifier pattern and uses psql variable quoting for the database-existence lookup.
- The script checks PostgreSQL 16+, required executable/SQL files, and the current role's CREATEDB capability before creating a database.
- A missing target database is created only when `-Apply` is supplied.
- An existing database is never automatically migrated. A matching migration ID and exact SHA-256 produce a no-op. A checksum mismatch, missing migration row, or existing application objects without a migration ledger causes a hard stop.
- An existing empty database requires the separate `-AllowExistingEmptyDatabase` opt-in.
- The migration checksum is written only after the migration SQL succeeds. A legacy placeholder can be repaired only after the expected 13-table/31-index inventory, search trigger, and outbox sequence are verified.
- The installer does not drop databases or delete data. If a newly created database's migration fails, the database is left in place for inspection rather than automatically dropped.

### Commits

- Migration 001 added: `e71b1e55748cb1afe8fc4c2426ba3c4d6b4c6022`
- Migration 001 restored unchanged: `ddc17d22ae8ddf61667e2276f8d6ca85f76a960a`
- Initial installer hardening: `8d75e8ed6d78c40bde89d652f3d35989a4d185f8`
- Additional PostgreSQL version and empty-database checks: `10b011e4ce1453be3bd827fa4849f56f37c029b1`

### Validation status

This is a source-level change only. PowerShell execution, psql preflight, fresh-database installation, existing-database refusal, legacy-checksum recovery, rerun behavior, and rollback tests have **not** been executed in the user's Windows/PostgreSQL environment. Do not run with `-Apply` until the local branch is synchronized and the preflight output has been reviewed. The existing database is not assumed empty or disposable.

P2-1 remains **IN PROGRESS** pending PowerShell syntax/runtime validation and disposable-database tests. No live database operation was performed by this change.

- Migration 001 LF normalization: `c1e43888dc33a101a57f02b355b035ac8ca022cc`
- Audit formatting correction: `55d471fd46e934f0d17fd69f92e4b70e1b5a65fa`

Static source checks after these commits confirmed 13 migration table declarations, 31 index declarations, an explicit existing-empty-database opt-in, PostgreSQL 16 guard, checksum mismatch refusal, and no database-drop/truncate/delete command in the installer. These checks are not a substitute for executing the PowerShell script or applying the migration.

## 12. Phase 2 hybrid integration update — 2026-12-19

The active integration branch is phase2/hybrid-retrieval-pilot. The following
repository changes are now present on that branch:

- Gemma 3:4B answer generation calls the PostgreSQL lexical + Qdrant dense
  retriever and uses canonical stable_chunk_key identity for fused evidence.
- Retrieved chunks are converted to run-local citation IDs with document,
  filename, PDF page, evidence type, language, region and provenance metadata.
- The deterministic citation validator is a mandatory provenance gate.
  Unknown source IDs and quote mismatches fail; uncited Hindi claims are
  detected; paraphrases remain REVIEW_REQUIRED. A provenance pass is never
  labelled semantic approval. Local NLI screening remains a separate step.
- Step 23 preserves page/document/evidence language metadata and fixes the
  stale-chunk SQL parameter order.
- The query and Gemma PowerShell launchers use hybrid retrieval. The previous
  file-corpus index launcher delegates to the canonical PostgreSQL stable-chunk
  indexer. Workspace paths and Python environment resolution are portable.
- The hybrid verification report now includes PostgreSQL chunk status, evidence
  type, language and Qdrant state. An explicit apply run stops if the hybrid
  index is not ready.
- requirements-phase2.txt declares psycopg 3 binary and qdrant-client 1.20.0.

### Repository CI evidence

The latest GitHub Actions run on this branch passed:
- 18 pytest collection checks for retrieval and manual diagnostic modules.
- 33 executed pytest tests covering retrieval quality, RRF, chunk planning,
  language preservation, stale-update parameter order, Gemma integration,
  and citation validation.
- 192 standard-library regression tests.

This is repository CI evidence only. It does not exercise the user's Windows
filesystem, live PostgreSQL database, existing Qdrant collection, Bodhan OCR
model, Qwen vision server, Gemma model, or NLI model.

### Revised gate status

| Gate | Current status |
|---|---|
| P2-0 remote hybrid source baseline | UPDATED; user's local untracked files still require preservation/reconciliation |
| P2-1 PostgreSQL schema/migration | STATIC SOURCE REVIEW ONLY; local DB ledger/checksum and runtime preflight pending |
| P2-2 PDF evidence publication | CODE PRESENT; local registry/evidence publication acceptance pending |
| P2-3 Bodhan/Qwen processing | ROUTING AND IMPORT CODE PRESENT; actual local model inference pending |
| P2-4 PostgreSQL/Qdrant recovery | Deterministic/idempotent chunk and point IDs present; failure-injection and live reconciliation tests pending |
| P2-5 Hybrid retrieval | IMPLEMENTED IN REPOSITORY; live DB/Qdrant ranking acceptance pending |
| P2-6 Gemma and citation gate | HYBRID GEMMA + DETERMINISTIC PROVENANCE GATE IMPLEMENTED; semantic NLI remains separate and no answer is automatically approved |
| P2-7 End-to-end acceptance | PENDING on target PC |
| P2-8 Clean-slate corpus reset | LOCKED until P2-7 passes and backups are verified |

### Remaining scope that is deliberately not claimed complete

- JPG/PNG ingestion adapter and image OCR orchestration remain open.
- DOCX/XLSX/CSV have adapter-level extraction code but still need end-to-end
  publication and retrieval acceptance.
- The current PDF pilot must pass with a real registered document before
  broad-corpus indexing.
- Migration 001/002 must be reconciled with the live PostgreSQL migration
  ledger; no migration was applied by these repository changes.
- No Qdrant collection was recreated and no document, OCR, visual, model or
  database data was deleted.


## 12. Repository update — 2026-12-19

This section supersedes the earlier pre-hybrid implementation status where
those historical entries conflict with the current branch contents.

- P2-5 hybrid retrieval is implemented in the repository: PostgreSQL lexical
  retrieval, Qdrant dense retrieval, canonical stable-chunk identity, RRF,
  Gemma hybrid answer integration, and deterministic citation provenance
  validation are present. Live local ranking and generation acceptance remain
  pending.
- P2-4 has deterministic/idempotent indexing behavior and a stronger
  read-only consistency verifier. The verifier now compares every indexed
  PostgreSQL chunk's recorded Qdrant point ID and stable_chunk_key payload,
  checks vector dimension, and refuses readiness when canonical points are
  missing or mismatched. Live failure-injection and recovery acceptance remain
  pending.
- P2-6 deterministic citation/provenance checks are implemented. They do not
  establish semantic entailment; semantic NLI review remains separate and
  answer_approved remains false.
- P2-1 migration ledger/checksum reconciliation, P2-2/P2-3 live ingestion and
  model execution, and P2-7 target-PC end-to-end acceptance remain pending.
- No database migration, Qdrant mutation, source-document deletion, OCR/visual
  data deletion, or model deletion is performed by the verifier.

The GitHub Actions regression workflow is the repository-level test gate. It
does not replace the user's local Windows/PostgreSQL/Qdrant/model acceptance.


## 13. Retrieval publication-isolation hardening — 2026-12-19

A code review found that PostgreSQL lexical retrieval excluded stale/deleted
chunks but could still return pending or failed chunks. Dense retrieval also
did not explicitly filter the Qdrant payload by the active corpus version.
This could allow unpublished or legacy evidence into a generated answer.

The retrieval contract is now tightened:
- PostgreSQL lexical results require indexing_status = 'indexed'.
- PostgreSQL lexical results require the canonical current corpus_version.
- Qdrant dense queries always filter to the same corpus_version.
- Document and evidence-type filters are composed with the corpus filter.
- The active corpus version is declared once in src/rag_v2/config.py and reused
  by Step 23 and verification.
- New tests cover SQL parameter order, publication status, and Qdrant filter
  composition. CI runs these tests in the targeted Phase 2 suite.

This is source-level hardening; local database, Qdrant, and model acceptance
remains pending. No database or vector-store data was modified.


## 14. Retrieval publication and embedding validation — 2026-12-19

A subsequent source audit tightened the retrieval publication boundary and
embedding ingestion contract:

- PostgreSQL lexical search includes only chunks with indexing_status
  `indexed` and the canonical active corpus version.
- Qdrant dense search always filters to that same corpus version. Optional
  document and evidence-type filters are composed with it.
- The active corpus version is now a single configuration constant reused by
  Step 23, verification, and both retrieval channels.
- Step 24 validates the entire embedding response batch before Qdrant writes:
  count, dimensions, numeric scalar types, and finite values. Invalid JSON,
  UTF-8, network failures, empty inputs, NaN, and infinities fail closed.
- New targeted tests cover SQL parameter ordering, publication status,
  Qdrant filter composition, and malformed embedding responses.

GitHub Actions run #98 passed the retrieval publication-isolation changes.
Run #99 passed the embedding validation changes and the complete configured
Phase 2 CI workflow. These are repository CI results only; no live Windows,
PostgreSQL, Qdrant, Ollama, Bodhan, Qwen, or Gemma acceptance is implied.

No PostgreSQL migration was applied. No Qdrant collection was created,
recreated, or cleaned. No source, OCR, visual, database, or model data was
deleted or modified by these code-only repository updates.
