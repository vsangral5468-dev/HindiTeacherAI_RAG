$ErrorActionPreference = "Stop"

$EngineRoot = "F:\AI_Workspace\Tools\llama.cpp-b12728"
$ModelDir = "F:\AI_Workspace\Models\Vision\Qwen3.5-9B"
$Model = Join-Path $ModelDir "Qwen3.5-9B-Q4_K_M.gguf"
$MMProj = Join-Path $ModelDir "mmproj-Qwen3.5-9B-f16.gguf"
$Server = Get-ChildItem $EngineRoot -Filter "llama-server.exe" -File -Recurse | Select-Object -First 1
if (!$Server) { throw "llama-server.exe not found under $EngineRoot" }
if (!(Test-Path $Model)) { throw "Qwen model missing: $Model" }
if (!(Test-Path $MMProj)) { throw "Vision projector missing: $MMProj" }

Write-Host "Starting Qwen3.5-9B with 8192 context, reasoning disabled." -ForegroundColor Cyan
Write-Host "Endpoint: http://127.0.0.1:8089"
Write-Host "Model: $Model"
Write-Host "Projector: $MMProj"
Write-Host "CPU inference; projector remains on CPU."

& $Server.FullName `
    --model $Model `
    --alias qwen3.5-9b `
    --mmproj $MMProj `
    --host 127.0.0.1 `
    --port 8089 `
    --ctx-size 8192 `
    --image-min-tokens 1024 `
    --threads 8 `
    --threads-batch 8 `
    --parallel 1 `
    --n-gpu-layers 0 `
    --no-mmproj-offload `
    --reasoning off
