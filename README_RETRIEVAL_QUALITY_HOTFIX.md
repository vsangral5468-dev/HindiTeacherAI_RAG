# HindiTeacherAI RAG — Retrieval Quality Hotfix

This patch replaces only `src/text_rag_v1/retrieve.py`.

## Why
The original retriever used broad FTS5 `OR` matching and a single global RRF list. On multi-part questions, generic terms could fill the final top-K while a useful chunk for a separate sub-question was omitted. Query planning also sometimes appended an arbitrary language hint (for example `Hindi`) to an English query.

## Changes
- Query planner explicitly decomposes questions into separate facts and must not append arbitrary language names.
- Keeps the original question as a lower-weight anchor while giving individual sub-queries their own retrieval slots.
- Searches each query with BGE-M3 dense retrieval and three lexical modes: strict `AND`, adjacent phrase pairs, and lower-weight `OR` fallback.
- Uses per-subquery evidence selection before filling remaining slots from the globally fused ranking.
- Deduplicates by record ID and exact normalized content.
- Reports sub-question coverage and selected evidence in console output.
- Writes an auditable report to `data/processed/text_rag_v1/reports/latest_retrieval_report.json`.
- Keeps global search across the entire current Qdrant text collection; no document or language filter is applied.
- Does not rebuild embeddings, modify Qdrant, alter corpus chunks, or run OCR.

## Install
Extract the ZIP into the project root, merging folders. It replaces:

`src/text_rag_v1/retrieve.py`

No database rebuild is required.

## Run the diagnostic question

```powershell
Set-Location "E:\AI_Workspace\Projects\HindiTeacherAI_RAG"
& ".\scripts\03_ASK_TEXT_RAG.ps1" -Question "Explain the Law of Conservation of Mass and the formation of sodium chloride through electron transfer and ionic bonding. Explain both separately using evidence from the textbook." -NoGenerate -TopK 12
```

Expected evidence coverage includes Chemistry PDF page 4 (or 5) for mass conservation and Chemistry PDF page 12 for chloride-ion/electron-transfer/NaCl formation. Page 19 may also contribute the ionic-bond summary. These are targets to verify from the live index, not guaranteed results.

Review:
`data/processed/text_rag_v1/reports/latest_retrieval_report.json`

Then run the same question without `-NoGenerate` to test Gemma grounding.

## Tests
The patch has isolated tests for strict and broad lexical query construction, Hindi token handling, JSON extraction, duplicate suppression and per-query coverage accounting. These do not simulate a real Qdrant/Ollama ranking outcome; that must be verified on the user's local index.
