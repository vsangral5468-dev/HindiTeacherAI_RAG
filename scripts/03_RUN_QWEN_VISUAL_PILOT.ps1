
param(
    [string]$DocumentId = "DOC_CHEMISTRY_001",
    [int]$Page = 12,
    [int]$Limit = 2
)

$ErrorActionPreference = "Stop"

# Resolve project root from this script's actual location
$ProjectRoot = Split-Path -Parent $PSScriptRoot

# Use the project's configured Python environment
$Python = "F:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe"

# Verify Python exists before starting
if (-not (Test-Path $Python)) {
    throw "Python environment not found: $Python"
}

Push-Location $ProjectRoot

try {
    Write-Host "Project: $ProjectRoot" -ForegroundColor Cyan
    Write-Host "Python:  $Python" -ForegroundColor Cyan
    Write-Host "Document: $DocumentId | Page: $Page | Limit: $Limit"

    Invoke-RestMethod `
        "http://127.0.0.1:8089/health" `
        -TimeoutSec 10 |
        ConvertTo-Json -Depth 5

    & $Python -m src.rag_v2.run_visual_captioning `
        --document-id $DocumentId `
        --page $Page `
        --limit $Limit

    if ($LASTEXITCODE -ne 0) {
        throw "Qwen visual pilot failed."
    }
}
finally {
    Pop-Location
}
