param([int]$MaxChunkChars = 1400)
$ErrorActionPreference = "Stop"
$ProjectRoot = "E:\AI_Workspace\Projects\HindiTeacherAI_RAG"
$Python = "E:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe"
if (!(Test-Path $ProjectRoot)) { throw "Project not found: $ProjectRoot" }
if (!(Test-Path $Python)) { throw "Project Python not found: $Python" }
Push-Location $ProjectRoot
try {
    Write-Host "========== BUILD TEXT CORPUS ==========" -ForegroundColor Cyan
    & $Python -m src.rag_v2.build_text_corpus --max-chars $MaxChunkChars
    if ($LASTEXITCODE -ne 0) { throw "Text corpus build failed." }
    Write-Host "========== BUILD VISUAL JOB QUEUE ==========" -ForegroundColor Cyan
    & $Python -m src.rag_v2.build_visual_jobs
    if ($LASTEXITCODE -ne 0) { throw "Visual job queue build failed." }
    Write-Host "========== PREPARATION COMPLETE ==========" -ForegroundColor Green
    Write-Host "Artifacts: $ProjectRoot\data\processed\rag_v2"
} finally { Pop-Location }
