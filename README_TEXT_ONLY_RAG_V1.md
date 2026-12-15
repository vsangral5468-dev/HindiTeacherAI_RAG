# HindiTeacherAI_RAG — Text-only RAG V1

This patch builds the first text-only Hindi/English RAG from the **existing** `data/processed/rag_v2/text_chunks.jsonl` file. It does not run OCR, process the remaining Hindi pages, run Qwen, read visual job queues, or modify prior Qdrant prototype stores.

## Scope
- Uses the already prepared 163 text chunks (the actual count is read from the local file at runtime).
- Permits only `native_text` and `ocr_text` evidence.
- Embeddings: local Ollama `bge-m3:latest`, expected vector size 1024.
- Vector database: separate local Qdrant store at `data/database/qdrant_text_v1`, collection `hindi_teacher_text_v1`.
- Lexical index: separate SQLite FTS5 database at `data/database/text_rag_fts_v1.sqlite3`.
- Answer model: local Ollama `gemma3:4b`.
- No new OCR, no visual descriptions, no changes to `qdrant_prototype` or prior RAG V2 paths.

## Install
Extract the ZIP into the project root, merging `src` and `scripts`. It adds `src/text_rag_v1` and three scripts.

## Run
In PowerShell:

```powershell
Set-ExecutionPolicy -Scope Process Bypass -Force
& .\scripts\01_VALIDATE_EXISTING_TEXT.ps1
```

Review report `data/processed/text_rag_v1/reports/text_corpus_validation.json`.

Then, with Ollama running and `bge-m3:latest` and `gemma3:4b` installed:

```powershell
& .\scripts\02_BUILD_TEXT_INDEX.ps1
```

Then test:

```powershell
& .\scripts\03_ASK_TEXT_RAG.ps1 -Question "Explain the cell and how its parts work together."
& .\scripts\03_ASK_TEXT_RAG.ps1 -Question "परमाणु क्या है और उसके मुख्य कण क्या काम करते हैं?"
```

To inspect retrieval without generating an answer:

```powershell
& .\scripts\03_ASK_TEXT_RAG.ps1 -Question "your question" -NoGenerate
```

## Retrieval design
Each question is first sent to Gemma for 2–4 distinct retrieval subqueries (falling back to the original question if planning fails). Every query searches the full text collection using both BGE-M3 dense retrieval and SQLite FTS5 lexical retrieval. Results are fused with Reciprocal Rank Fusion, deduplicated by record ID, and diversified across source documents before answer generation. No document or language filter is applied unless a future caller explicitly adds one.

This is the initial global multi-evidence retrieval implementation. It is not a mathematical guarantee that every relevant passage will be found. We must evaluate it with multi-page, multi-chapter, cross-document and cross-language test questions and tune retrieval depth, ranking and context assembly from observed failures.

## Notes
- The local text collection is not created until the indexing script is run.
- Indexing uses deterministic point IDs and idempotent upserts. Rerunning after an interruption does not duplicate points.
- If the local collection exists, the script checks its vector dimension before upserting.
- Do not use `--recreate` or delete the Qdrant directory manually; this patch has no destructive reset command.
