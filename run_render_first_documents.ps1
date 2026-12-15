[CmdletBinding()]
param(
    [ValidateSet('all', 'chemistry', 'english')]
    [string]$Document = 'all',
    [int]$Dpi = 300,
    [int]$StartPage = 1,
    [int]$EndPage = 0,
    [switch]$PlanOnly,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = 'E:\AI_Workspace\Projects\HindiTeacherAI_RAG'
$Python = 'E:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe'
$Runner = Join-Path $ProjectRoot 'src\render_first_v2\render_documents_batch.py'
$Verifier = Join-Path $ProjectRoot 'src\render_first_v2\verify_pilot.py'

if (-not (Test-Path $ProjectRoot)) { throw "Project root not found: $ProjectRoot" }
if (-not (Test-Path $Python)) { throw "Python environment not found: $Python" }
if (-not (Test-Path $Runner)) { throw "Batch runner not found: $Runner. Extract the V2 batch bundle first." }

Set-Location $ProjectRoot
$PythonArgs = @($Runner, '--document', $Document, '--dpi', "$Dpi", '--start-page', "$StartPage")
if ($EndPage -gt 0) { $PythonArgs += @('--end-page', "$EndPage") }
if ($PlanOnly) { $PythonArgs += '--plan-only' }
if ($Force) { $PythonArgs += '--force' }

Write-Host "Using Python: $Python" -ForegroundColor Cyan
Write-Host "Document:    $Document" -ForegroundColor Cyan
Write-Host "DPI:         $Dpi" -ForegroundColor Cyan
Write-Host "Mode:        $(if ($PlanOnly) {'PLAN ONLY'} elseif ($Force) {'FORCE'} else {'RESUME'})" -ForegroundColor Cyan

& $Python @PythonArgs
if ($LASTEXITCODE -ne 0) {
    throw "Full-document render batch exited with code $LASTEXITCODE. Preserve output and review the batch report."
}

if (-not $PlanOnly) {
    & $Python $Verifier
    if ($LASTEXITCODE -ne 0) {
        throw "V2 integrity verification failed with code $LASTEXITCODE. Preserve output and share both reports."
    }
}
