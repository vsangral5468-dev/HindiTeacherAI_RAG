# HindiTeacherAI_RAG — Integration V1

This patch adds a new, additive text + visual retrieval path. It does **not** replace the existing OCR, canonical pages, document registry, prototype Qdrant collections, or original PDFs.

## What this version connects

1. Canonical pages → ordered text chunks (`native_text` or `ocr_text`).
2. Existing render-first visual-region analysis → two queues: Qwen for diagrams/illustrations and targeted OCR for regions explicitly flagged `ocr_may_be_needed=true`.
3. Qwen visual interpretation → structured visual evidence. Only complete, parseable, non-truncated final responses are eligible for indexing.
4. Completed targeted OCR is imported only when the region analysis explicitly recommended OCR. It remains a separate OCR evidence type.
5. Text + completed OCR + completed visual evidence → BGE-M3 vectors → a new local Qdrant store and collection.
6. Question → BGE-M3 query embedding → combined retrieval from text and visual evidence.
7. Optional Gemma generation → uses retrieved evidence and its source locations. The exact installed Gemma tag must be supplied; this patch does not guess it.

## Important finding from the supplied Qwen test

The supplied Qwen page-12 test JSON has `finish_reason: "length"`, an empty `message.content`, and non-empty `message.reasoning_content`. That is an incomplete model response, not a finished visual description. Integration V1 deliberately refuses to index it.

The included server launcher uses `--reasoning off` and the VLM client requests `reasoning_effort: "none"`. Current llama.cpp server documentation describes the reasoning controls and multimodal chat-completion image input. See the official server README: https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md

## Install into the existing project

Extract this ZIP into:

`E:\AI_Workspace\Projects\HindiTeacherAI_RAG`

Allow it to merge the `src` and `scripts` folders. It adds `src\rag_v2\` and new launcher scripts; it does not overwrite old `src\rag\` scripts.

Use the existing project Python:

`E:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe`

Dependencies already seen in the supplied project environment include `qdrant-client 1.20.0`; the scripts otherwise use the Python standard library.

## Run order

Optional code-contract tests (run from the project root):

```powershell
& "E:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe" -m unittest tests.test_rag_v2_contracts -v
```

### 1. Build the text corpus and inspect the visual queue

Run from PowerShell:

```powershell
& "E:\AI_Workspace\Projects\HindiTeacherAI_RAG\scripts\01_PREPARE_RAG_V2.ps1"
```

Expected outputs:

- `data\processed\rag_v2\text_chunks.jsonl`
- `data\processed\rag_v2\visual_jobs.jsonl`
- `data\processed\rag_v2\ocr_jobs.jsonl` (only regions flagged for targeted OCR)
- reports under `data\processed\rag_v2\reports\`

The text corpus reads every JSON page currently present under `data\processed_documents\canonical_pages\DOC_*`. It does not claim to include unprocessed Hindi pages. The Hindi OCR backlog remains a separate ingestion task.

### 2. Run a visual pilot (only if the Qwen server is to be tested/restarted)

If a Qwen server is already running in a terminal, stop it with `Ctrl+C` first. Then start the updated server:

```powershell
& "E:\AI_Workspace\Projects\HindiTeacherAI_RAG\scripts\02_START_QWEN_VISION_SERVER.ps1"
```

Keep that terminal open. In a second PowerShell window run:

```powershell
& "E:\AI_Workspace\Projects\HindiTeacherAI_RAG\scripts\03_RUN_QWEN_VISUAL_PILOT.ps1"
```

Defaults: Chemistry document `DOC_CHEMISTRY_001`, PDF page 12, up to 2 detected regions. Completed outputs are saved under:

`data\processed\rag_v2\visual_evidence\<document_id>\page_<number>\`

A result is indexable only if `status` is `complete`. Partial, truncated, invalid JSON, and failed outputs are excluded. Re-running skips matching complete outputs and retries partial/failed records.

If `visual_job_report.json` shows `targeted_ocr_jobs` greater than zero, run the existing recommended-region Bodhan OCR path with its dedicated Python environment:

```powershell
& "E:\AI_Workspace\Projects\HindiTeacherAI_RAG\scripts\03A_RUN_RECOMMENDED_VISUAL_OCR.ps1"
```

Only completed OCR outputs whose analysis says `ocr_may_be_needed=true` are imported into the new corpus. The earlier pilot OCR outputs with `ocr_may_be_needed=false` are intentionally excluded because they duplicated selectable PDF text and some had recognition errors.

### 3. Stop Qwen before embedding/indexing

On this PC (15.5 GB RAM), stop the Qwen server with `Ctrl+C` before running the BGE embedding batch. This prevents both large models from unnecessarily competing for system memory.

Make sure Ollama is running and the exact embedding model exists:

```powershell
ollama list
```

The configured embedding tag is `bge-m3`; the expected dimension is 1024.

Then run:

```powershell
& "E:\AI_Workspace\Projects\HindiTeacherAI_RAG\scripts\04_BUILD_RAG_V2_INDEX.ps1"
```

This creates a separate Qdrant local database at:

`data\database\qdrant_rag_v2\`

Collection:

`hindi_teacher_multimodal_v1`

It does not open or modify `data\database\qdrant_prototype\` or the old `database\qdrant\` folder.

### 4. Test retrieval

```powershell
& "E:\AI_Workspace\Projects\HindiTeacherAI_RAG\scripts\05_QUERY_RAG_V2.ps1" -Question "किसकी मिट्टी में हम उगे और किसमें हमें दाना-पानी मिला?"
```

Or pass an English question:

```powershell
& "E:\AI_Workspace\Projects\HindiTeacherAI_RAG\scripts\05_QUERY_RAG_V2.ps1" -Question "How does chlorine become a chloride ion?"
```

Results show evidence type, document filename, PDF page, and (for visual records) region ID.

### 5. Optional grounded answer generation

First inspect your installed model names:

```powershell
ollama list
```

Then supply the exact Gemma model tag shown by Ollama:

```powershell
& "E:\AI_Workspace\Projects\HindiTeacherAI_RAG\scripts\06_ASK_GEMMA.ps1" -Question "How does chlorine become a chloride ion?" -Model "EXACT_GEMMA_TAG"
```

Do not type the placeholder as an actual model tag.

## Safety and provenance rules

- Native selectable PDF text remains text evidence.
- Bodhan OCR remains OCR evidence and retains confidence where available.
- Qwen descriptions remain `visual_description` / `qwen_model_interpretation` evidence; they are never silently merged into native text.
- Heuristic region roles are retained as heuristic metadata, not ground truth.
- Every indexed record carries document ID, filename, source PDF hash, PDF page, and source-specific references.
- The old prototype Qdrant stores remain untouched.
- `--recreate` on `src.rag_v2.index_qdrant` is intentionally destructive only to the new V1 collection. Do not use it unless you explicitly want to rebuild that new collection.

## Current scope limitation

The text builder indexes the canonical page files that exist at runtime. The project snapshot had 101 canonical pages at the prior project audit (96 native-extracted pages and 5 Hindi OCR pages); the rest of the 180-page Hindi source was not yet fully OCR-processed. A successful V1 index therefore means all currently available canonical text has been embedded, not that the entire Hindi textbook corpus is complete. The full local visual manifests described 152 analyzed regions; this patch creates separate VLM and targeted-OCR queues from the complete local manifests. The shared integration bundle intentionally contained a bounded subset of visual JSONs, so its sample counts are not the expected full local counts.
