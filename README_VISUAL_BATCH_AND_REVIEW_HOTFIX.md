# Visual Batch & Review Hotfix

## What this patch addresses

1. **Pending-aware batches:** `--limit 3` now means up to three jobs that are still pending. Previously completed jobs are detected before applying the limit, so repeated runs advance through the queue instead of repeatedly selecting the first rows.
2. **Dry-run preview:** `--dry-run` shows queue size, already completed jobs, pending jobs, and selected jobs without calling Qwen.
3. **Semantic review registry:** a separate JSON registry excludes the Chemistry page 12 header/banner crop (`50af01d10e06`) from the semantic visual index. Its evidence JSON and crop are retained. The substantive Chemistry crop (`1a171e62f98f`) is explicitly marked for inclusion.
4. **Index audit:** the index-corpus report records how many visual records were excluded by review and why.

## Apply

Stop the Qwen server only if you are replacing the server launcher. This patch does not require a server restart for the runner/index-corpus updates.

Extract the ZIP into:

`E:\AI_Workspace\Projects\HindiTeacherAI_RAG`

Merge/overwrite the included `src` files and add the included `scripts` files.

Then run these two commands from PowerShell:

```powershell
& "E:\AI_Workspace\Projects\HindiTeacherAI_RAG\scripts\03D_INSTALL_VISUAL_REVIEW.ps1"
& "E:\AI_Workspace\Projects\HindiTeacherAI_RAG\scripts\03B_RUN_QWEN_NEXT_BATCH.ps1" -DryRun -BatchSize 3
```

The review JSON is copied to:

`data\processed\rag_v2\visual_evidence_review.json`

## Process next batch

Keep Qwen running in its own terminal, then run:

```powershell
& "E:\AI_Workspace\Projects\HindiTeacherAI_RAG\scripts\03B_RUN_QWEN_NEXT_BATCH.ps1" -BatchSize 3
```

Repeat the same command to process the next pending batch. Each run skips successful outputs with matching crop hashes and does not repeat them. Failed/partial records are retried.

To process all remaining jobs in one run (not recommended before runtime is known):

```powershell
& "E:\AI_Workspace\Projects\HindiTeacherAI_RAG\scripts\03B_RUN_QWEN_NEXT_BATCH.ps1" -All
```

## Build index corpus after visual work

The existing corpus builder now respects the review registry. It still includes complete visual records by default unless an explicit decision says `exclude_from_semantic_index`.

```powershell
& "E:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe" -m src.rag_v2.build_index_corpus
```

Do not run Qdrant indexing until the visual/OCR evidence coverage is reviewed and the index-corpus report is inspected.

## Safety

- Does not modify canonical pages, original PDFs, Qdrant prototype collections, or prior visual evidence.
- The review file excludes only semantic indexing; it never deletes the source evidence.
- Batch runner applies limits to pending jobs and retains crop-hash verification.
