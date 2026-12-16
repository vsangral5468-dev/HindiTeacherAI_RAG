[CmdletBinding()]
param(
    [ValidateSet('all', 'chemistry', 'english')]
    [string]$Document = 'all',
    [switch]$Pilot,
    [switch]$PlanOnly,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
F:\AI_Workspace\Projects\HindiTeacherAI_RAG = 'F:\AI_Workspace\Projects\HindiTeacherAI_RAG'
$Python = 'E:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe'
$Runner = Join-Path $ProjectRoot 'src\render_first_v2\analyze_visual_regions.py'
$Verifier = Join-Path $ProjectRoot 'src\render_first_v2\verify_visual_region_analysis.py'

foreach ($Required in @($ProjectRoot, $Python, $Runner, $Verifier)) {
    if (-not (Test-Path -LiteralPath $Required)) { throw "Required path not found: $Required" }
}

Set-Location $ProjectRoot
$PythonArgs = @($Runner, '--document', $Document)
if ($Pilot) { $PythonArgs += '--pilot' }
if ($PlanOnly) { $PythonArgs += '--plan-only' }
if ($Force) { $PythonArgs += '--force' }

Write-Host "Using Python: $Python" -ForegroundColor Cyan
Write-Host "Document:     $Document" -ForegroundColor Cyan
Write-Host "Pilot:        $Pilot" -ForegroundColor Cyan
Write-Host "Plan only:    $PlanOnly" -ForegroundColor Cyan
Write-Host "Force:        $Force" -ForegroundColor Cyan

& $Python @PythonArgs
if ($LASTEXITCODE -ne 0) {
    throw "Visual-region analysis exited with code $LASTEXITCODE. Preserve outputs and share the full log."
}

if (-not $PlanOnly) {
    $VerifyArgs = @($Verifier, '--document', $Document)
    & $Python @VerifyArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Visual-region analysis verification failed with code $LASTEXITCODE. Preserve outputs and reports."
    }
}
