$ErrorActionPreference = "Stop"

# Resolve paths from this script so the launcher works from the cloned project
# regardless of the drive letter used for the AI_Workspace folder.
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$WorkspaceRoot = Split-Path -Parent (Split-Path -Parent $ProjectRoot)

$BodhanPython = Join-Path $WorkspaceRoot "Environments\BodhanIndicOCR\Scripts\python.exe"
$OcrScript = Join-Path $ProjectRoot "src\render_first_v2\ocr_visual_regions.py"

if (!(Test-Path $BodhanPython)) { throw "Bodhan OCR Python not found: $BodhanPython" }
if (!(Test-Path $OcrScript)) { throw "Existing visual-region OCR script not found: $OcrScript" }

Push-Location $ProjectRoot
try {
    Write-Host "Project: $ProjectRoot" -ForegroundColor Cyan
    Write-Host "Bodhan Python: $BodhanPython" -ForegroundColor Cyan
    Write-Host "Running existing Bodhan OCR only for regions marked ocr_may_be_needed=true." -ForegroundColor Cyan

    & $BodhanPython $OcrScript --document all --selection recommended
    if ($LASTEXITCODE -ne 0) { throw "Recommended visual-region OCR failed (exit code $LASTEXITCODE)." }
} finally {
    Pop-Location
}
