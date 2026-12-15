# HindiTeacherAI_RAG

> An offline-first, multilingual, multimodal document intelligence platform for Indian Government knowledge, with a future specialised Hindi education application.

The project is being developed as a local, evidence-centred AI system. It is intended to ingest government documents, preserve their structure and provenance, retrieve relevant evidence, and produce answers whose claims can be traced back to source material.

**Status warning:** this repository is under active development. The architecture and roadmap describe the intended system. A capability is not production-ready merely because it appears here.

## Project vision

Build a dependable local knowledge engine that can understand Indian Government documents in English and Hindi, including born-digital files, scans, tables, and visual material. The same core engine may later support separate applications such as Government Document Intelligence, document research, knowledge analytics, and a specialised CBSE Hindi teaching/assessment application.

See docs/PROJECT_VISION.md.

## Intended capabilities

- Ingest PDF, DOCX, XLSX, CSV, JPG, and PNG.
- Extract native text and document structure where available.
- OCR scanned pages and images, including Hindi text.
- Use visual intelligence selectively for diagrams, charts, maps, and complex layouts.
- Preserve page, sheet, row, cell, paragraph, and image-region provenance where applicable.
- Store authoritative document metadata and evidence records in PostgreSQL.
- Store semantic vectors in local Qdrant.
- Combine lexical and semantic retrieval, with metadata filters and rank fusion.
- Generate evidence-grounded responses and validate citations before presenting them.
- Track document versions, effective dates, amendments, supersession, and source lineage.

## AI model responsibilities

| Component | Intended responsibility | Not to be confused with |
|---|---|---|
| Bodhan IndicOCR | OCR for scanned pages/images, including Indic scripts | General answer generation |
| Qwen3.5-9B Q4_K_M | Selective visual understanding of charts, diagrams, maps, and layout | Primary OCR or answer generator |
| Gemma 3:4B | Grounded answer generation from retrieved evidence | Visual extraction |
| BGE-M3 | Multilingual text embeddings | Chat generation |

Model versions, server compatibility, quantization, and memory usage must be verified on the target machine before release. See docs/MODEL_RUNTIME_32GB.md.

## Intended architecture

1. Ingestion: identify file type, validate input, calculate SHA-256, and create a stable document identity.
2. Extraction: use format-specific adapters; prefer native text and structure; OCR only where needed.
3. Visual analysis: send selected pages/regions to Qwen, not every page by default.
4. Canonical evidence: normalize text, tables, and visual descriptions into traceable evidence records.
5. Persistence: PostgreSQL is authoritative for metadata and provenance; Qdrant stores searchable vectors.
6. Retrieval: combine lexical and dense search, apply document/date/jurisdiction filters, and assemble evidence.
7. Answering: Gemma generates a response using supplied evidence only.
8. Validation: validate citation IDs and evidence support; mark uncertain or unsupported claims rather than presenting them as established facts.

See docs/ARCHITECTURE.md and docs/DOCUMENT_PROCESSING.md.

## Target deployment constraints

- Target machine: Intel Core i9-14900K, 32 GB system RAM.
- CPU-first local inference; no NVIDIA GPU is assumed.
- Windows is the current operational target.
- No Docker is required by the intended setup.
- PostgreSQL and Qdrant are local services.
- Heavy models must be scheduled with a controlled lifecycle; do not assume all model servers can safely remain resident together.

The 32 GB plan is a conservative operating policy, not a claim that every model configuration has already been benchmarked. Measure actual peak memory, context length, and latency.

## Supported input formats

| Format | Intended processing |
|---|---|
| PDF | Native text/layout extraction; page-wise OCR fallback for scanned or text-poor pages |
| DOCX | Paragraphs, headings, tables, headers/footers, and supported embedded content |
| XLSX | Workbook/sheet structure, headers, rows, cells, and tabular relationships |
| CSV | Streaming row/column extraction with encoding and delimiter detection |
| JPG / PNG | Image validation, orientation/preprocessing, OCR, and selective visual analysis |

See docs/DOCUMENT_PROCESSING.md.

## Documentation

- docs/PROJECT_VISION.md
- docs/ARCHITECTURE.md
- docs/DOCUMENT_PROCESSING.md
- docs/MODEL_RUNTIME_32GB.md
- docs/ROADMAP.md
- docs/PHASE2_AUDIT_AND_EXECUTION_PLAN.md
- docs/PHASE2_VISUAL_OCR_INTEGRATION.md

## Development status

- **Implemented:** code exists and the relevant tests have passed.
- **In progress / requires verification:** code exists but integration or end-to-end testing remains.
- **Planned:** part of the future vision; not yet implemented and validated.

The previous remote repository review was a static source audit. It did not execute the application, run the full local test suite, benchmark model memory, or verify live PostgreSQL/Qdrant/model-server behaviour. Local-only and untracked files must be reconciled before declaring the audit complete.

## Reliability principles

- Never destroy source documents or derived OCR/visual data during a model migration until the replacement pipeline passes acceptance tests and backups are verified.
- Keep original source files immutable.
- Preserve hashes, extraction method, language, model provenance, confidence, and source location.
- Do not mix OCR text, native text, and AI-generated visual interpretation without labelling provenance.
- Never invent citations. Unsupported claims must be withheld, qualified, or marked for review.
- Keep Government Intelligence and education use cases logically separated by corpus, permissions, metadata, and evaluation rules.

## Immediate next step

Run the documented Bodhan OCR queue preflight and Qwen visual-queue preflight on the 32 GB target, then complete real-model validation, PostgreSQL/Qdrant publication, hybrid retrieval, and grounded-answer acceptance. Do not perform destructive corpus cleanup until the full Phase 2 acceptance suite passes and backups are verified.
