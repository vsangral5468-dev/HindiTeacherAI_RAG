# 32 GB RAM Runtime and Model Lifecycle

## Purpose and target

- Intel Core i9-14900K.
- 32 GB system RAM.
- CPU-first local inference; no NVIDIA GPU assumed.
- Windows is the current target.
- No Docker requirement.
- PostgreSQL and Qdrant are local services.

The purpose is to run OCR, visual understanding, embeddings, and answer generation without exhausting physical memory or allowing several large model runtimes to compete unpredictably.

**Important:** the figures below are planning envelopes, not measured benchmarks for this exact machine. Actual usage depends on model build, quantization, context length, batch size, backend, memory mapping, and Windows commit/page-file behaviour. Benchmark exact binaries and models before release.

## Model responsibilities

| Component | Role | Runtime policy |
|---|---|---|
| Bodhan IndicOCR | OCR for scans and Indic text | Load for OCR batches; release after batch if supported |
| Qwen3.5-9B Q4_K_M | Selective visual interpretation | Dedicated visual server; start for visual jobs; stop before another heavy generation runtime |
| Gemma 3:4B | Answer generation | Load for answer stage; do not assume it can coexist safely with Qwen 9B |
| BGE-M3 | Embeddings | Bounded batches; avoid overlap with largest model where practical |

The OCR engine may have its own internal model/runtime. Measure it rather than assuming it is negligible. Qwen visual server and Gemma/Ollama runtime are separate services and need explicit ownership and health checks.

## Conservative memory budget

A 32 GB machine does not provide 32 GB to models. Windows, drivers, file cache, PostgreSQL, Qdrant, Python workers, and desktop applications also consume memory.

Initial planning envelope:

| Consumer | Initial allowance |
|---|---:|
| Windows, drivers, desktop, security tools | 6–8 GB |
| PostgreSQL, Qdrant, API, ingestion workers | 2–4 GB |
| Active model runtime | Prefer one heavy model; initially reserve about 10–14 GB |
| Safety/headroom and filesystem cache | Keep remaining capacity available |

These ranges are not additive guarantees. Adjust from measured peak working set and committed memory. Avoid sustained memory pressure. Keep roughly 4–6 GB practical headroom where possible; reduce batch size, context, concurrency, or stop optional services if headroom disappears.

## Scheduling policy: one heavy model at a time

Use staged processing rather than running every model concurrently:

1. **OCR stage:** run Bodhan IndicOCR on a bounded page/image batch. Persist OCR output and provenance. Close/release the OCR runtime if supported and verify memory returns to an acceptable level.
2. **Visual stage:** start Qwen3.5-9B Q4_K_M only when a page/region needs visual analysis. Process a bounded queue. Persist results. Stop the Qwen server and verify its process exits.
3. **Embedding stage:** run BGE-M3 in bounded batches. Avoid overlapping Qwen 9B unless measured memory proves safe.
4. **Answer stage:** use Gemma 3:4B after the visual stage has released memory. Limit context and concurrent requests.
5. **Idle state:** stop model servers when not needed. Keep lightweight API/database services running only if their memory cost is acceptable.

Do not start Qwen 9B and Gemma 3:4B together by default. Co-residency is an optimisation only after repeatable peak-memory tests demonstrate sufficient headroom.

## Startup order

1. Check available physical memory and committed memory.
2. Start PostgreSQL; wait for a successful database health query.
3. Start Qdrant; wait for its health endpoint and collection availability.
4. Start API and ingestion worker in limited-concurrency mode.
5. Start only the model required for the current stage.
6. Verify readiness with a small deterministic test request before accepting jobs.
7. Record PID, model name, quantization, endpoint, start time, and runtime configuration.

The visual server endpoint currently referenced in repository configuration is http://127.0.0.1:8089/v1/chat/completions. Confirm the selected Qwen server actually exposes the expected OpenAI-compatible API before relying on this endpoint. The endpoint alone does not prove model readiness or compatibility.

Gemma is intended to run through local Ollama. Confirm the exact installed model tag and API response before processing production requests.

## Shutdown order

1. Stop accepting new jobs for the active model.
2. Wait for in-flight requests to finish or reach a controlled timeout.
3. Persist completed outputs and mark unfinished jobs retryable.
4. Request graceful shutdown of the model server/runtime.
5. Wait for the process to exit; verify by PID/process name and confirm the endpoint no longer responds.
6. Confirm memory has fallen before starting the next heavy model.
7. Keep PostgreSQL/Qdrant running until persistence and queue state are confirmed safe.
8. Stop application workers/API, then database/vector services only for full shutdown or maintenance.

Do not kill arbitrary Python processes by broad process-name match. Track the PID started by the script and stop only that owned process.

## Required runtime controls

- Maximum one heavy model runtime by default.
- Bounded OCR, embedding, and visual job batches.
- Bounded model context length and image resolution.
- Bounded API concurrency and queue depth.
- Startup health checks and readiness timeout.
- Graceful shutdown and process ownership/PID tracking.
- Per-stage timeout, retry count, and failure state.
- Memory sampling before load, at peak, and after unload.
- Logs with model ID, quantization, context, batch size, elapsed time, peak memory, and result status.
- No silent fallback to a different model or remote API.
- No automatic model download during offline production operation.

## Recovery behaviour

If a model fails to load or memory pressure becomes high:

1. Stop scheduling new jobs.
2. Preserve completed outputs and mark in-flight jobs retryable.
3. Gracefully stop the owned model process.
4. Wait and re-check memory.
5. Reduce context, image size, batch size, or concurrency.
6. Retry one small test item.
7. If still unstable, mark the stage failed and require operator review.

Never delete source files or previously validated evidence in response to a model failure.

## Benchmark before production

Use a repeatable benchmark set with OCR-only Hindi/English pages, visual pages, embedding batches of increasing size, short/long answer evidence packs, and a mixed workload with PostgreSQL and Qdrant active.

Record Windows available/committed memory, process working set/private bytes, model load time, first-token and total latency, peak inference memory, memory after unload, and output correctness.

Test one model at a time first. Test co-residency only as a separate experiment. Set acceptance thresholds from measured headroom, not model parameter count.

## Release gate

Do not call the 32 GB runtime stable until all required models load from local files, endpoints pass readiness tests, each stage completes its workload, shutdown releases owned processes, repeated stage switching leaves no orphan processes or memory leaks, interrupted jobs recover consistently, and the pipeline runs without sustained memory pressure or uncontrolled paging.
