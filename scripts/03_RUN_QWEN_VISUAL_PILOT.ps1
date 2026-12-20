param([string]$DocumentId="DOC_CHEMISTRY_001",[int]$Page=12,[int]$Limit=2)
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "Resolve-HindiTeacherPython.ps1")
$Python = Resolve-HindiTeacherPython -ProjectRoot $ProjectRoot
Push-Location $ProjectRoot
try {
    Invoke-RestMethod "http://127.0.0.1:8089/health" -TimeoutSec 10 | ConvertTo-Json -Depth 5
    & $Python -m src.rag_v2.run_visual_captioning --document-id $DocumentId --page $Page --limit $Limit
    if ($LASTEXITCODE -ne 0) { throw "Qwen visual pilot failed." }
} finally { Pop-Location }
