# System Architecture

## Architecture overview

Source files → validation and identity → format adapters → native extraction/OCR → selective visual analysis → canonical evidence → PostgreSQL + Qdrant → hybrid retrieval → grounded generation → citation/evidence validation → response.

This is the target architecture. Individual stages must be tested together before the complete pipeline is called production-ready.

## Ingestion and identity

- Accept configured file types and enforce size/page/row limits.
- Calculate SHA-256 from original bytes.
- Preserve the original file as immutable source material.
- Create stable document and processing-run identifiers.
- Detect duplicate content by hash without losing separate source/receipt metadata.
- Record ingestion time, source/issuer, publication details when known, and processing software versions.

## Format adapters

Use separate adapters for PDF, DOCX, XLSX, CSV, and image files. Each adapter should emit a common extraction contract while retaining format-specific location metadata.

## OCR

Use Bodhan IndicOCR for scanned pages and images, especially Hindi/Indic text. OCR output must retain page/image identity, language, confidence if available, and region coordinates if available. OCR must not overwrite native text.

For mixed PDFs, process page by page: retain native text on pages where it is sufficiently complete; OCR pages that are scanned or text-poor. Avoid indexing identical native/OCR text twice.

## Visual intelligence

Qwen3.5-9B Q4_K_M is intended for selective visual interpretation: diagrams, maps, charts, flowcharts, seals, page layout, and relationships not represented by OCR text alone.

Send a bounded image and constrained task. Store output as **model-generated interpretation**, separate from source text. Record model identifier, quantization, prompt/template version, timestamp, image/page reference, and confidence or review status where available. Visual descriptions are not authoritative source wording.

## Canonical evidence

Recommended evidence fields:
- evidence_id and document_id;
- source_sha256 and document_version_id;
- evidence_type: native_text, ocr_text, table_row/cell, or visual_description;
- original_text and normalized_text as separate fields;
- language and script;
- page number, section/heading, paragraph/table/sheet/row/column identifiers;
- bounding box or region coordinates where available;
- extraction method and tool/model version;
- confidence, validation state, and review notes;
- created_at and processing_run_id.

Do not flatten tables into prose without preserving row/column relationships. Do not merge visual inference into original text.

## PostgreSQL

PostgreSQL is the authoritative store for document metadata, versions, evidence, processing runs, mappings, validation records, and lifecycle state. It should also support lexical search using PostgreSQL full-text search where appropriate.

A document should not be marked fully indexed until required evidence and vector publication states are reconciled.

## Qdrant

Qdrant stores vectors and payload references for semantic retrieval. PostgreSQL remains authoritative. Qdrant payloads should include stable IDs and filterable metadata, but should not become the only copy of source truth.

## Index publication and consistency

PostgreSQL and Qdrant do not share one transaction. Use an explicit recoverable publication workflow:

1. Persist document/evidence records and an indexing job/outbox event in PostgreSQL.
2. Build embeddings in bounded batches.
3. Upsert vectors to Qdrant using deterministic point IDs.
4. Verify expected vector IDs and payload references.
5. Mark publication complete in PostgreSQL.
6. Reconcile interrupted jobs on restart; retry idempotently.
7. For deletion/replacement, use a tombstone/state transition and recoverable cleanup job.

Acceptance tests must simulate failure between each step.

## Hybrid retrieval

Combine:
- PostgreSQL lexical/full-text retrieval;
- BGE-M3 multilingual embeddings and Qdrant dense search;
- metadata filters such as jurisdiction, department, document type, dates, language, and lifecycle status;
- rank fusion, for example reciprocal rank fusion;
- optional reranking only after a suitable local model and latency budget are measured.

Prioritise applicable/current material when metadata supports that decision, while allowing historical search when requested.

## Answer generation and validation

Gemma 3:4B is the intended answer-generation model. It receives a bounded evidence pack and explicit instructions not to use unsupported knowledge for source-specific claims.

After generation:
- parse cited evidence IDs;
- reject unknown IDs;
- verify quoted text against stored evidence;
- assess claim-to-evidence support;
- flag weak, missing, contradictory, or unverified support;
- return source locations and validation status.

A syntactically valid citation is not proof that the claim is supported. The validator must test provenance and support.

## Separation of concerns

Keep original file bytes, native extracted text, OCR-recognised text, structured table/cell data, model-generated visual interpretation, and generated answer text distinct. The UI/API should show the origin and validation status of each evidence item.
