$ErrorActionPreference = "Stop"
$Root = "F:\AI_Workspace\Projects\HindiTeacherAI_RAG"
$Python = "F:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe"
$InputReport = Join-Path $Root "data\processed\step21c_ocr_dry_run_report.json"
$OutputReport = Join-Path $Root "data\processed\step21c2_quality_report.json"

if (!(Test-Path $Python)) { throw "RAG Python not found: $Python" }
if (!(Test-Path $InputReport)) { throw "Step21C report not found: $InputReport" }

Push-Location $Root
try {
    & $Python -m pytest tests_step21c2 -q
    if ($LASTEXITCODE -ne 0) { throw "Step21C.2 tests failed" }
    & $Python -m src.step21c2_quality --input $InputReport --output $OutputReport
    if ($LASTEXITCODE -ne 0) { throw "Step21C.2 QA run failed" }
}
finally { Pop-Location }
