param([int]$MaxChunkChars = 1400)
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "Resolve-HindiTeacherPython.ps1")
$Python = Resolve-HindiTeacherPython -ProjectRoot $ProjectRoot
Push-Location $ProjectRoot
try {
    & $Python -m src.rag_v2.build_text_corpus --max-chars $MaxChunkChars
    if ($LASTEXITCODE -ne 0) { throw "Text corpus build failed." }
    & $Python -m src.rag_v2.build_visual_jobs
    if ($LASTEXITCODE -ne 0) { throw "Visual job queue build failed." }
    Write-Host "Preparation complete. This step performs no OCR, Qwen, PostgreSQL or Qdrant writes." -ForegroundColor Green
} finally { Pop-Location }
