$ErrorActionPreference = "Stop"
$ProjectRoot = "E:\AI_Workspace\Projects\HindiTeacherAI_RAG"
$Source = Join-Path $PSScriptRoot "data_visual_evidence_review.json"
$TargetDir = Join-Path $ProjectRoot "data\processed\rag_v2"
$Target = Join-Path $TargetDir "visual_evidence_review.json"

if (!(Test-Path $Source)) { throw "Review registry template not found beside this script: $Source" }
New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null
if (Test-Path $Target) {
    $backup = "$Target.bak_$(Get-Date -Format 'yyyyMMdd_HHmmss')"
    Copy-Item $Target $backup
    Write-Host "Existing review registry backed up to: $backup" -ForegroundColor Yellow
}
Copy-Item $Source $Target -Force
Write-Host "Visual review registry installed: $Target" -ForegroundColor Green
Write-Host "No evidence JSON, crop, canonical page, or Qdrant data was changed."
