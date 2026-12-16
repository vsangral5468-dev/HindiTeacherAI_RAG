# Project Vision

## What we are building

HindiTeacherAI_RAG is evolving into an **offline-first, multilingual, multimodal document intelligence platform**. Its first broad knowledge domain is Indian Government documentation. It is not intended to be merely a chat interface over PDFs.

The system should turn heterogeneous documents into a governed, searchable, version-aware body of evidence. A user should be able to ask a question and receive an answer that distinguishes:
- what the source explicitly says;
- what was extracted by OCR;
- what a model inferred from a visual;
- what is uncertain, conflicting, outdated, or unsupported.

## Primary mission

Create a local system that can ingest Indian Government material in English and Hindi, preserve its structure and history, retrieve relevant evidence, and generate traceable answers without depending on cloud AI services during normal operation.

The scope may include central and state government departments, ministries, statutory bodies, public authorities, and their published acts, rules, regulations, notifications, circulars, orders, policies, reports, manuals, forms, and datasets. Authenticity, jurisdiction, publication date, effective date, and version must be recorded rather than assumed.

## User workflow

1. Add a document or batch.
2. Identify format and validate the file.
3. Extract text, tables, and structure, using OCR for scanned content.
4. Analyse selected visual content when useful.
5. Record original file, hash, metadata, extraction history, and evidence locations.
6. Make content searchable through lexical and semantic retrieval.
7. Ask a question, optionally narrowing by department, jurisdiction, date, document type, or status.
8. Retrieve evidence and draft an answer.
9. Validate citations and claim support before presenting the answer.
10. Open the exact source document/page/region to inspect evidence.

## Product boundaries

### Government Document Intelligence
The first broad application: search and research across Indian Government documents, with version tracking, amendments, supersession, conflicting provisions, and traceable answers.

### Document Research Workbench
A focused interface for comparing files, extracting structured information, preparing source-backed summaries, and reviewing evidence.

### Knowledge Analytics
A later analytical layer connecting departments, organisations, programmes, topics, dates, documents, references, and geographic scope. Introduce a knowledge graph only after metadata quality and entity resolution are reliable.

### Hindi Education / CBSE application
The original CBSE Hindi teaching use case for Classes 6–10 can become a specialised application on the common engine. It needs its own approved educational corpus, curriculum mapping, marking rubrics, teacher workflows, and evaluation. Handwritten answer-sheet checking must not be treated as solved merely because general OCR works.

## Non-negotiable principles

- **Offline-first:** core ingestion, indexing, retrieval, and generation run locally.
- **Evidence before fluency:** a plausible answer without traceable support is not a successful answer.
- **Provenance:** preserve where every extracted or inferred item came from.
- **Language-aware:** retain original script and language; do not silently replace Hindi with translated text.
- **Version-aware:** distinguish current, superseded, draft, amended, and historical documents when source metadata supports it.
- **Human review:** low-confidence OCR, ambiguous visual interpretation, conflicting sources, and high-impact answers need review.
- **Reproducibility:** record software/model versions and processing configuration.
- **Safe operations:** backups and rollback precede schema migrations, model swaps, and data cleanup.

## What success looks like

A successful system answers a question about an applicable notification with a concise response, exact document identity, page/section evidence, relevant dates and jurisdiction, and a warning when sources conflict or applicability cannot be established.

It must also be able to say **“I cannot establish that from the available documents”** rather than inventing a confident answer.
