$ErrorActionPreference = "Stop"
$Root = "F:\AI_Workspace\Projects\HindiTeacherAI_RAG"
$Python = "F:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe"
$InputReport = Join-Path $Root "data\processed\step21c2_quality_report.json"
$OutputReport = Join-Path $Root "data\processed\step21c3_reconciliation_report.json"
if (!(Test-Path $InputReport)) { throw "Step21C.2 report missing: $InputReport" }
Push-Location $Root
try {
 & $Python -m pytest tests_step21c3 -q
 if ($LASTEXITCODE -ne 0) { throw "Step21C.3 tests failed" }
 & $Python -m src.step21c3_reconcile --input $InputReport --output $OutputReport
 if ($LASTEXITCODE -ne 0) { throw "Step21C.3 reconciliation failed" }
} finally { Pop-Location }
