[CmdletBinding()]
param(
    [ValidateSet('all', 'chemistry', 'english')]
    [string]$Document = 'all',
    [switch]$Pilot,
    [switch]$PlanOnly,
    [switch]$AllRegions,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = 'F:\AI_Workspace\Projects\HindiTeacherAI_RAG'
$RagPython = 'F:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe'
$BodhanPython = 'F:\AI_Workspace\Environments\BodhanIndicOCR\Scripts\python.exe'
$ModelDir = 'F:\AI_Workspace\Models\BodhanIndicOCR'
$Runner = Join-Path $ProjectRoot 'src\render_first_v2\ocr_visual_regions.py'
$Verifier = Join-Path $ProjectRoot 'src\render_first_v2\verify_visual_region_ocr.py'

foreach ($Required in @($ProjectRoot, $RagPython, $ModelDir, (Join-Path $ModelDir 'indic_ocr.py'), $Runner, $Verifier)) {
    if (-not (Test-Path -LiteralPath $Required)) {
        throw "Required path not found: $Required"
    }
}

if (-not $PlanOnly -and -not (Test-Path -LiteralPath $BodhanPython)) {
    throw "Bodhan IndicOCR Python environment not found: $BodhanPython. No packages were installed and no OCR was started."
}

Set-Location $ProjectRoot
$PythonArgs = @($Runner, '--document', $Document, '--model-dir', $ModelDir)
if ($Pilot) { $PythonArgs += '--pilot' }
if ($PlanOnly) { $PythonArgs += '--plan-only' }
if ($AllRegions) { $PythonArgs += @('--selection', 'all') }
if ($Force) { $PythonArgs += '--force' }

Write-Host '==============================================================================' -ForegroundColor Cyan
Write-Host 'HINDITEACHERAI_RAG â€” VISUAL REGION OCR V1 (RUNTIME FIX)' -ForegroundColor Cyan
Write-Host "Project:       $ProjectRoot"
Write-Host "Model:         $ModelDir"
Write-Host "Document:      $Document"
Write-Host "Pilot:         $Pilot"
Write-Host "Plan only:     $PlanOnly"
Write-Host "All regions:   $AllRegions"
Write-Host "Force:         $Force"

if ($PlanOnly) {
    # Plan-only mode does not import the OCR model and stays in the RAG environment.
    $EnginePython = $RagPython
    Write-Host "Runtime:       $EnginePython (preflight only; model will not load)" -ForegroundColor Yellow
}
else {
    # IndicOCR and its PyTorch stack belong to the dedicated Bodhan environment.
    $EnginePython = $BodhanPython
    Write-Host "Runtime:       $EnginePython (Bodhan OCR environment)" -ForegroundColor Green

    $PreflightCode = @'
import importlib
import sys
from pathlib import Path
model_dir = Path(r'F:\AI_Workspace\Models\BodhanIndicOCR')
sys.path.insert(0, str(model_dir))
print('Python:', sys.executable)
import torch
import torchvision
import transformers
print('torch:', torch.__version__)
print('torchvision:', torchvision.__version__)
print('transformers:', transformers.__version__)
print('CUDA available:', torch.cuda.is_available())
from indic_ocr import IndicOCR
print('IndicOCR import: OK')
'@
    Write-Host 'Checking Bodhan runtime dependencies before any OCR output is written...' -ForegroundColor Cyan
    & $BodhanPython -c $PreflightCode
    if ($LASTEXITCODE -ne 0) {
        throw 'Bodhan runtime preflight failed. No OCR processing was started. Do not install packages yet; share this diagnostic output.'
    }
}

Write-Host '==============================================================================' -ForegroundColor Cyan
& $EnginePython @PythonArgs
if ($LASTEXITCODE -ne 0) {
    throw "Visual-region OCR exited with code $LASTEXITCODE. Preserve outputs and share the full log."
}

if (-not $PlanOnly) {
    # The verifier uses standard-library operations and is run in the established RAG environment.
    $VerifyArgs = @($Verifier, '--document', $Document)
    if ($Pilot) { $VerifyArgs += '--pilot' }
    & $RagPython @VerifyArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Visual-region OCR verification failed with code $LASTEXITCODE. Preserve reports and share the complete log."
    }
}


