$ErrorActionPreference = "Stop"
$ProjectRoot = "E:\AI_Workspace\Projects\HindiTeacherAI_RAG"
$BodhanPython = "E:\AI_Workspace\Environments\BodhanIndicOCR\Scripts\python.exe"
$OcrScript = Join-Path $ProjectRoot "src\render_first_v2\ocr_visual_regions.py"
if (!(Test-Path $BodhanPython)) { throw "Bodhan OCR Python not found: $BodhanPython" }
if (!(Test-Path $OcrScript)) { throw "Existing visual-region OCR script not found: $OcrScript" }
Push-Location $ProjectRoot
try {
    Write-Host "Running existing Bodhan OCR only for regions marked ocr_may_be_needed=true." -ForegroundColor Cyan
    & $BodhanPython $OcrScript --document all --selection recommended
    if ($LASTEXITCODE -ne 0) { throw "Recommended visual-region OCR failed." }
} finally { Pop-Location }
