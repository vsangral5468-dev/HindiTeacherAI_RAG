# Qwen Visual Runner Hotfix

## Symptoms fixed
The Qwen visual pilot failed both jobs with a Python `KeyError` whose text began with `\n  "visual_summary"`.

## Root cause
`USER_TEMPLATE` contains a literal JSON example. Python `str.format()` interpreted the example's `{ ... }` braces as replacement fields. The braces are now escaped in the prompt template, while actual job fields continue to be formatted normally.

## Apply
From the extracted patch folder, copy these files into the project, preserving relative paths and overwriting the existing versions:

- `src/rag_v2/run_visual_captioning.py`
- `scripts/02_START_QWEN_VISION_SERVER.ps1`

Optional regression test:
- `tests/test_visual_prompt_formatting.py`

## Server launcher adjustment
The startup script adds `--image-min-tokens 1024`, responding to the Qwen-VL warning emitted by this user's llama.cpp build. This may improve image token allocation for grounding. It increases visual-token/context demand; keep the existing 4096 context for this pilot and observe memory use.

## Restart and rerun
1. In the running Qwen server window, press Ctrl+C.
2. Start it again with `scripts/02_START_QWEN_VISION_SERVER.ps1`.
3. In another PowerShell window, run `scripts/03_RUN_QWEN_VISUAL_PILOT.ps1`.

Failed output JSON files are not considered complete and will be retried. Successful complete evidence files with matching crop hashes are skipped on subsequent runs.

## Validation
The hotfix was checked with 7 local tests, including the prompt-formatting regression test and existing V2 contract tests. This does not claim that actual Qwen visual inference has passed; that is what the next two-region pilot will verify.
