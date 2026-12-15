param(
    [string]$Question = "Explain the Law of Conservation of Mass and the formation of sodium chloride through electron transfer and ionic bonding. Explain both separately using evidence from the textbook.",
    [int]$TopK = 12
)

$ErrorActionPreference = "Stop"

$Root = "F:\AI_Workspace\Projects\HindiTeacherAI_RAG"
$Python = "F:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe"

if (!(Test-Path $Root)) {
    throw "Project root not found: $Root"
}

if (!(Test-Path $Python)) {
    throw "Project Python not found: $Python"
}

Set-Location $Root

Write-Host "Project: $Root" -ForegroundColor Cyan
Write-Host "Python:  $Python" -ForegroundColor Cyan
Write-Host "Mode: text retrieval only (no generation)" -ForegroundColor Yellow
Write-Host "TopK:  $TopK" -ForegroundColor Cyan
Write-Host ""

& $Python -m src.text_rag_v1.retrieve $Question --top-k $TopK --no-generate

if ($LASTEXITCODE -ne 0) {
    throw "Retrieval diagnostic failed with exit code $LASTEXITCODE."
}
