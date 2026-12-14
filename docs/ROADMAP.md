# Project Roadmap

## Status definitions

- **Implemented:** code exists and relevant tests have passed.
- **In progress:** code or integration exists but end-to-end validation remains.
- **Planned:** target capability; implementation is not yet established.

Do not infer status from this roadmap alone. Update each item only when supported by code review, test output, and target-machine verification.

## Phase 0 — Repository and baseline integrity

- Reconcile tracked and untracked local files with the remote repository.
- Confirm authoritative branch and record baseline commit.
- Review dependency manifests, lockfiles, migrations, configuration, scripts, and tests.
- Remove secrets and machine-specific absolute paths from tracked files.
- Establish repeatable test and backup procedures.

**Exit gate:** repository inventory is complete; clean baseline and reproducible environment are documented.

## Phase 1 — Canonical ingestion and evidence contracts

- Stabilise document, processing-run, and evidence contracts.
- Ensure SHA-256 and stable IDs.
- Preserve page/sheet/row/cell/region locations.
- Separate native text, OCR text, structured tables, and visual descriptions.
- Ensure deterministic staging and idempotent replay.

**Exit gate:** representative PDF, DOCX, XLSX, CSV, JPG, and PNG samples produce traceable evidence records.

## Phase 2 — Persistence and integration hardening

- Review PostgreSQL schema and migrations.
- Verify PostgreSQL as authoritative metadata/evidence store.
- Verify Qdrant point identity and payload mapping.
- Implement/review outbox or equivalent recoverable publication.
- Test idempotent retries, partial failures, reconciliation, and tombstones.
- Make citation/evidence validation a mandatory answer gate.

**Exit gate:** failure-injection tests prove PostgreSQL and Qdrant can be reconciled after interruption.

## Phase 3 — Qwen3.5-9B visual model integration

- Verify exact Qwen3.5-9B Q4_K_M model file and server backend.
- Verify local API contract and endpoint.
- Implement process ownership, health/readiness checks, graceful stop, and memory monitoring.
- Route only visual-analysis jobs to Qwen.
- Keep OCR and answer generation as separate responsibilities.
- Benchmark on the 32 GB CPU-first machine.

**Exit gate:** repeatable visual tests pass; server starts/stops cleanly; visual interpretations are not stored as source text.

## Phase 4 — Safe data reset and fresh-corpus validation

Only after the replacement pipeline passes acceptance gates:

- Back up original documents, database, Qdrant collections, and derived OCR/visual artifacts.
- Produce inventory and hash manifest.
- Test restore before cleanup.
- Identify exactly which old document/evidence/vector records are safe to retire.
- Prefer reversible archive/tombstone first; permanently delete only after explicit verification.
- Add a fresh representative Hindi and English corpus.
- Re-run ingestion from original files and compare counts, hashes, evidence locations, and retrieval.

**Exit gate:** restore is proven; fresh corpus ingests correctly; old data is not deleted prematurely.

## Phase 5 — Hybrid retrieval

- Add PostgreSQL lexical/full-text retrieval.
- Combine with BGE-M3/Qdrant dense retrieval.
- Apply metadata filters.
- Add rank fusion and evaluate recall/precision.
- Preserve source version and effective-date context.

**Exit gate:** retrieval evaluation set passes for Hindi and English, including exact identifiers and table queries.

## Phase 6 — Grounded generation and answer validation

- Use Gemma 3:4B with bounded evidence packs.
- Require citations for source-specific claims.
- Validate evidence IDs and quotation matches.
- Add claim-support review and contradiction detection.
- Return insufficient-evidence responses when appropriate.
- Measure answer quality and unsupported-claim rates.

**Exit gate:** answer evaluation set passes; invalid citations and unsupported claims are blocked or clearly flagged.

## Phase 7 — Government document intelligence

- Metadata for ministry/department, issuer, jurisdiction, document type, publication date, effective date, subject, language, and status.
- Amendment and supersession relationships.
- Old/new document comparison.
- Conflicting or overlapping provisions review.
- Source authority and applicability filters.

**Exit gate:** tested lifecycle queries distinguish current, amended, superseded, and historical records.

## Phase 8 — Knowledge analytics and graph

- Entity extraction and resolution for departments, schemes, organisations, locations, topics, and references.
- Relationship graph with source evidence for every edge.
- Timeline and cross-document analytics.
- Human review for ambiguous entity matches.

**Exit gate:** graph relationships are traceable and measured for precision; unsupported edges are not treated as facts.

## Phase 9 — Specialised applications

- Government Document Intelligence interface.
- Document Research Workbench.
- Knowledge Analytics interface.
- Separate CBSE Hindi education application with curriculum-specific content and marking rubrics.
- Handwritten answer-sheet checking with OCR confidence, teacher review, and fairness evaluation.

**Exit gate:** each application has its own corpus boundary, access rules, evaluation suite, and release criteria.

## Immediate priority

Do not jump to advanced analytics or education workflows before core ingestion, persistence, model lifecycle, retrieval, and citation validation are dependable. Next practical work is repository reconciliation and Phase 2 verification, followed by the Qwen 9B runtime integration gate.
