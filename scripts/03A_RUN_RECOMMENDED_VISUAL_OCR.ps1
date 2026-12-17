param(
    [string[]]$DocumentId = @()
)

$ErrorActionPreference = "Stop"

# Resolve paths from this script so the launcher works regardless of drive letter.
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$WorkspaceRoot = Split-Path -Parent (Split-Path -Parent $ProjectRoot)

$BodhanPython = Join-Path $WorkspaceRoot "Environments\BodhanIndicOCR\Scripts\python.exe"
$BodhanModel = Join-Path $WorkspaceRoot "Models\BodhanIndicOCR"
$OcrScript = Join-Path $ProjectRoot "src\render_first_v2\ocr_visual_regions.py"

if (!(Test-Path $BodhanPython)) { throw "Bodhan OCR Python not found: $BodhanPython" }
if (!(Test-Path $BodhanModel)) { throw "Bodhan OCR model directory not found: $BodhanModel" }
if (!(Test-Path $OcrScript)) { throw "Existing visual-region OCR script not found: $OcrScript" }

Push-Location $ProjectRoot
try {
    Write-Host "Project: $ProjectRoot" -ForegroundColor Cyan
    Write-Host "Bodhan Python: $BodhanPython" -ForegroundColor Cyan
    Write-Host "Bodhan model: $BodhanModel" -ForegroundColor Cyan

    $OcrArgs = @($OcrScript, "--selection", "recommended", "--model-dir", $BodhanModel)
    if ($DocumentId.Count -gt 0) {
        foreach ($Id in $DocumentId) {
            if ([string]::IsNullOrWhiteSpace($Id)) { throw "DocumentId cannot be empty." }
            $OcrArgs += @("--document-id", $Id)
        }
        Write-Host "Registered document IDs: $($DocumentId -join ', ')" -ForegroundColor Cyan
    }
    else {
        # Backward-compatible legacy selection; use -DocumentId for arbitrary registered IDs.
        $OcrArgs += @("--document", "all")
        Write-Host "Legacy Chemistry/English document selection." -ForegroundColor Yellow
    }

    Write-Host "Running Bodhan OCR only for regions marked ocr_may_be_needed=true." -ForegroundColor Cyan
    & $BodhanPython @OcrArgs
    if ($LASTEXITCODE -ne 0) { throw "Recommended visual-region OCR failed (exit code $LASTEXITCODE)." }
} finally {
    Pop-Location
}
