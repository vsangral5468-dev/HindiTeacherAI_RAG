$ErrorActionPreference = "Stop"
$Root = "E:\AI_Workspace\Projects\HindiTeacherAI_RAG"
$Target = Join-Path $Root "src\text_rag_v1\retrieve.py"
$BackupDir = Join-Path $Root "backups\retrieval_hotfix"

if (!(Test-Path $Root)) { throw "Project root not found: $Root" }
if (!(Test-Path $Target)) { throw "Existing retrieval module not found: $Target. Install Text RAG V1 first." }

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
Copy-Item -LiteralPath $Target -Destination (Join-Path $BackupDir "retrieve.py.$stamp.bak")

$Source = Join-Path $PSScriptRoot "..\src\text_rag_v1\retrieve.py"
Copy-Item -LiteralPath $Source -Destination $Target -Force

Write-Host "Retrieval hotfix installed." -ForegroundColor Green
Write-Host "Backup: $BackupDir\retrieve.py.$stamp.bak"
Write-Host "Qdrant data changed: NO"
Write-Host "Embeddings rebuilt: NO"
Write-Host "OCR executed: NO"
