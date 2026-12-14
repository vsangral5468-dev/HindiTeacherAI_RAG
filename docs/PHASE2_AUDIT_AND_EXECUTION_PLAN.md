# HindiTeacherAI_RAG — Repository Audit and Phase 2 Entry Plan

Audit date: 2026-12-14  
Audited ref: `main`  
Audited commit: `838fbc12c447523b9ab4267ccda2ccfe47405cc1`  
Working branch: `phase2/architecture-audit`

## 1. Executive status

The GitHub `main` branch is a partial source checkpoint, not a complete project backup. Its recursive tree contains 53 blobs:

| Area | Tracked files |
|---|---:|
| `src/ingestion_v3` | 20 |
| `src/ocr` | 8 |
| `src/rag_v2` | 12 |
| `src/render_first_v2` | 11 |
| Root Git configuration | 2 |
| **Total** | **53** |

The remote tree has no root README, dependency/lock files, tracked test suites, migration directory, deployment scripts, or legacy source directories. The local `git status` supplied by the owner showed many of these as untracked. They were not part of the 53-file commit and must be reconciled from the local working copy before the repository can be treated as complete.

This audit is static and based on the GitHub snapshot plus terminal output supplied by the owner. Tests, PostgreSQL operations, Qdrant operations, model loading, and local filesystem state have not been executed by this audit.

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

## 3. Confirmed findings from the remote snapshot

### F-01 — Incomplete GitHub baseline (BLOCKER)
Only the 53 files listed above are tracked remotely. The owner-provided local status lists untracked legacy source trees, tests, migrations, scripts, manifests, requirements/lock files, documentation and Phase 2A/Phase 2E artifacts. These are not present in the remote tree. Do not infer that ignored data/model folders are missing accidentally: the current .gitignore intentionally excludes local data, databases, model weights, backups, reports and wheelhouse content.

### F-02 — OCR profiler has stale machine-specific paths (CONFIRMED)
`src/ocr/profile_bodhan_stages.py` in the remote commit still points to `E:\\AI_Workspace` and `data/ocr_test/page_020_150dpi.png`. The owner confirmed the project is on F: and found `data/processed/phase2e_step8_page1.png`. The profiler also accesses private `_ocr` and `_layout` fields for cleanup. Correct it to use project-relative/configurable paths, validate the image before model loading, and use Bodhan's public `IndicOCR.close()` after verifying the installed API. This local correction has not yet been pushed.

### F-03 — OCR bridge cleanup uses private internals (CONFIRMED)
`src/ingestion_v3/government_bridge/ocr_bridge.py` implements cleanup by closing private `_ocr` and `_layout` objects. The installed Bodhan package was inspected by the owner and exposes a public `IndicOCR.close()`. Replace the private-field cleanup with the public method and test exception paths.

### F-04 — Format coverage gap (CONFIRMED)
`src/ingestion_v3/adapters/dispatch.py` dispatches PDF, DOCX, XLSX and CSV. JPG/PNG are not supported by this dispatcher. Image inputs therefore need an explicit image ingestion path with dimensions, hash, OCR text, coordinates and provenance.

### F-05 — PDF adapter and OCR are separate paths (CONFIRMED)
`src/ingestion_v3/adapters/pdf.py` is native-text-only and explicitly does not invoke OCR/rendering. The government OCR bridge separately handles pages without native text. Phase 2 must orchestrate these paths per page without duplicate evidence and without losing page-level provenance.

### F-06 — RAG generation is not claim-validated (CONFIRMED)
`src/rag_v2/ask_gemma.py` defaults to `gemma3:4b`, retrieves evidence and prompts for source/page citations, but explicitly writes `validation_status: NOT_VALIDATED`. Retrieval and prompt instructions do not prove that each generated claim is supported. The citation/evidence validator must be integrated as a required post-generation gate.

### F-07 — Retrieval is dense-only in the inspected path (CONFIRMED)
`src/rag_v2/retrieve.py` embeds with BGE-M3 and queries the local Qdrant collection. The inspected path does not implement PostgreSQL lexical retrieval or reciprocal-rank fusion. Phase 2 must add and test hybrid lexical + dense retrieval and deterministic fusion while preserving source/evidence IDs.

### F-08 — PostgreSQL/Qdrant publication is not proven end-to-end (OPEN)
The repository contains a PostgreSQL store, manifest mapping, persistence coordinator, and Qdrant indexer. Static presence is not proof of atomic publication, idempotent retry, outbox/reconciliation, rollback or consistency across PostgreSQL and Qdrant. Existing local Phase 2A/2E artifacts and tests must be brought into the audit before altering schemas or persistence behavior.

### F-09 — Qwen visual model configuration exists, runtime compatibility unverified (OPEN)
`src/rag_v2/config.py` defaults the visual model to `qwen3.5-9b` and a local OpenAI-compatible endpoint. `run_visual_captioning.py` sends image+text requests and records a prompt version. The exact server, quantized model path, request compatibility, memory footprint, restart behavior and sequential loading policy have not been verified on the target PC.

### F-10 — Reproducible setup and test entry points absent remotely (BLOCKER)
No dependency manifests/lock files, complete test directories, migration scripts or startup scripts are tracked in this remote snapshot. These exist in the owner's local untracked listing and must be reviewed and added deliberately. No broad test suite was run as part of this remote static audit.

## 4. Architecture decisions for Phase 2

Phase 2 is the production data foundation and integration phase. It is not permission to delete legacy code or user data.

1. Reconcile the complete local repository and legacy implementations into a reviewed source baseline.
2. Review the existing PostgreSQL schema, migrations, Phase 2A adapter and Phase 2E bridge before proposing schema changes. PostgreSQL is the authoritative document/evidence registry.
3. Define and validate the Indian Government document metadata model: document identity/hash, title and localized title, issuing organization/office, jurisdiction, document type, language(s), publication/effective status, dates, source URI, page count, provenance and lifecycle.
4. Make ingestion deterministic and idempotent: native PDF text first; Bodhan OCR for image-only/scanned pages; DOCX/XLSX/CSV structured extraction; JPG/PNG image ingestion; selective Qwen visual descriptions for eligible visual regions.
5. Preserve immutable source evidence and page/region coordinates. Keep AI-generated visual descriptions distinguishable from native/OCR text.
6. Publish PostgreSQL records transactionally with a recoverable outbox/reconciliation path; index eligible evidence into Qdrant only after durable PostgreSQL identity is established.
7. Implement hybrid retrieval: PostgreSQL lexical search + BGE-M3/Qdrant semantic search + reciprocal-rank fusion. Apply document/language/jurisdiction/status filters without dropping provenance.
8. Generate answers with Gemma 3:4B using retrieved evidence; validate every citation/claim with the existing evidence validator. Unverified or unsupported claims must be marked/rejected, not silently accepted.
9. Keep Qwen3.5-9B selective for visual interpretation. It does not replace Bodhan OCR, BGE-M3 or Gemma answer generation.
10. Validate Hindi, English and mixed-language documents, tables, diagrams, scanned pages, duplicate uploads, changed-source conflicts, retries, partial failures and restart recovery on the target CPU-only machine.

## 5. Phase 2 execution gates

| Gate | Required evidence | State |
|---|---|---|
| P2-0 Complete source baseline | All active, legacy, tests, migrations, manifests and lock files inventoried and committed | BLOCKED |
| P2-1 Schema and migration audit | Existing PostgreSQL schema + Phase 2A/2E reviewed; migration plan and rollback | NOT STARTED |
| P2-2 Ingestion integration | PDF/DOCX/XLSX/CSV/JPG/PNG with stable IDs and page/region provenance | NOT STARTED |
| P2-3 OCR/visual integration | Bodhan public cleanup; selective Qwen 9B; model lifecycle verified | NOT STARTED |
| P2-4 Durable publication | PostgreSQL transaction + outbox/reconciliation + Qdrant consistency tests | NOT STARTED |
| P2-5 Hybrid retrieval | PostgreSQL lexical + Qdrant dense + RRF tests | NOT STARTED |
| P2-6 Grounded generation | Gemma 3:4B + citation/evidence validation; unsupported claims rejected | NOT STARTED |
| P2-7 End-to-end acceptance | Hindi/English corpus, recovery, provenance and performance tests on target PC | NOT STARTED |
| P2-8 Clean-slate corpus reset | Only after P2-7 PASS; remove old source documents and derived OCR/visual data, then ingest fresh corpus | LOCKED |

## 6. Immediate next actions

1. Do not delete ignored folders or historical artifacts.
2. From the local F: working copy, reconcile the untracked source/test/migration/docs/requirements files; first check secrets and private datasets, then stage the intended source files.
3. Upload the complete source baseline to a review branch. Do not force-push or overwrite the existing main checkpoint.
4. Run the existing tests and capture machine-readable results before changing the database schema.
5. Correct the two confirmed Bodhan cleanup issues and stale profiler paths in a dedicated tested change.
6. Review Phase 2A and Phase 2E migrations/persistence code before implementing hybrid retrieval or making schema changes.

## 7. Explicit non-goals for this phase

- No mathematics features.
- No replacement of Bodhan IndicOCR.
- No replacement of Gemma 3:4B as answer generator by Qwen 9B.
- No deletion of legacy code before comparison and migration sign-off.
- No deletion of model weights or old document/OCR/visual data before the final acceptance gate.
- No Docker deployment.
