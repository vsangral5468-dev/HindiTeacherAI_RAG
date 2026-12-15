# Qwen context-size hotfix

## Why this patch is needed
The llama.cpp server is healthy and loaded Qwen3.5 plus its vision projector. One pilot crop completed successfully (75.2 seconds). The other request was rejected because its prompt plus image representation required 4,842 tokens while the server slot supported only 4,096.

## Change
Replace only:
`scripts/02_START_QWEN_VISION_SERVER.ps1`

The launcher now uses an 8,192-token context. It retains CPU inference, one parallel slot, the 1,024 minimum image-token warning mitigation, and reasoning disabled. No model files, queues, evidence, canonical pages, databases, or Qdrant collections are changed.

## Apply
1. Stop the currently running Qwen server with Ctrl+C in its server PowerShell window.
2. Extract this ZIP into `E:\AI_Workspace\Projects\HindiTeacherAI_RAG`, allowing the one script to be overwritten.
3. Start the server again:

```powershell
Set-ExecutionPolicy -Scope Process Bypass -Force
& "E:\AI_Workspace\Projects\HindiTeacherAI_RAG\scripts\02_START_QWEN_VISION_SERVER.ps1"
```

4. In the other PowerShell window verify:

```powershell
Invoke-RestMethod "http://127.0.0.1:8089/health" | ConvertTo-Json -Depth 5
```

5. Rerun the existing pilot:

```powershell
& "E:\AI_Workspace\Projects\HindiTeacherAI_RAG\scripts\03_RUN_QWEN_VISUAL_PILOT.ps1"
```

The runner skips an existing complete result with a matching crop hash, so the successful second region should not be processed again. It should retry the failed first region.

## Resource note
An 8K context can use more RAM than 4K. If Windows starts paging heavily or the server fails to allocate memory, stop it and report the startup output. Do not run Gemma at the same time. The 8K context is chosen because the observed 4,842-token request cannot fit into 4K; it is not a claim that 8K performance has been benchmarked on this PC.
