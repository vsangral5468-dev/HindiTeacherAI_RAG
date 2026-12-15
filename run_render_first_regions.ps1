[CmdletBinding()]
param(
    [ValidateSet('all', 'chemistry', 'english')]
    [string]$Document = 'all',
    [int]$Dpi = 300,
    [switch]$Pilot,
    [switch]$PlanOnly,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = 'E:\AI_Workspace\Projects\HindiTeacherAI_RAG'
$Python = 'E:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe'
$Runner = Join-Path $ProjectRoot 'src\render_first_v2\extract_visual_regions.py'
$Verifier = Join-Path $ProjectRoot 'src\render_first_v2\verify_visual_regions.py'

if (-not (Test-Path $ProjectRoot)) { throw "Project root not found: $ProjectRoot" }
if (-not (Test-Path $Python)) { throw "Python environment not found: $Python" }
if (-not (Test-Path $Runner)) { throw "Visual-region runner not found: $Runner" }
if (-not (Test-Path $Verifier)) { throw "Visual-region verifier not found: $Verifier" }

Set-Location $ProjectRoot
$PythonArgs = @($Runner, '--document', $Document, '--dpi', "$Dpi")
if ($Pilot) { $PythonArgs += '--pilot' }
if ($PlanOnly) { $PythonArgs += '--plan-only' }
if ($Force) { $PythonArgs += '--force' }

Write-Host "Using Python: $Python" -ForegroundColor Cyan
Write-Host "Document:    $Document" -ForegroundColor Cyan
Write-Host "DPI:         $Dpi" -ForegroundColor Cyan
Write-Host "Mode:        $(if ($PlanOnly) {'PLAN ONLY'} elseif ($Force) {'FORCE'} else {'RESUME'})" -ForegroundColor Cyan
Write-Host "Pilot pages: $Pilot" -ForegroundColor Cyan

& $Python @PythonArgs
if ($LASTEXITCODE -ne 0) {
    throw "Visual-region extraction exited with code $LASTEXITCODE. Preserve outputs and share the full log."
}

if (-not $PlanOnly) {
    & $Python $Verifier '--document' $Document
    if ($LASTEXITCODE -ne 0) {
        throw "Visual-region verification failed with code $LASTEXITCODE. Preserve outputs and share the reports."
    }
}
