[CmdletBinding()]
param(
    [switch]$PlanOnly,
    [switch]$Force,
    [int]$Dpi = 300
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = 'E:\AI_Workspace\Projects\HindiTeacherAI_RAG'
$Python = 'E:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe'
$Runner = Join-Path $ProjectRoot 'src\render_first_v2\run_pilot.py'
$Verifier = Join-Path $ProjectRoot 'src\render_first_v2\verify_pilot.py'

if (-not (Test-Path $ProjectRoot)) {
    throw "Project root not found: $ProjectRoot"
}
if (-not (Test-Path $Python)) {
    throw "HindiTeacherAI_RAG Python environment not found: $Python"
}
if (-not (Test-Path $Runner)) {
    throw "Pilot script not found: $Runner. Copy the bundle files first."
}

Set-Location $ProjectRoot

$PythonArgs = @($Runner, '--dpi', "$Dpi")
if ($PlanOnly) { $PythonArgs += '--plan-only' }
if ($Force) { $PythonArgs += '--force' }

Write-Host "Using Python: $Python" -ForegroundColor Cyan
Write-Host "Project:      $ProjectRoot" -ForegroundColor Cyan
Write-Host "DPI:          $Dpi" -ForegroundColor Cyan

& $Python @PythonArgs
if ($LASTEXITCODE -ne 0) {
    throw "Render-first pilot exited with code $LASTEXITCODE. Do not run verification until the error is reviewed."
}

if (-not $PlanOnly) {
    & $Python $Verifier
    if ($LASTEXITCODE -ne 0) {
        throw "Pilot verification failed with code $LASTEXITCODE. Preserve outputs and share the report."
    }
}
