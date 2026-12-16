param(
    [int]$BatchSize = 3,
    [switch]$All,
    [switch]$DryRun,
    [string]$DocumentId = "",
    [int]$Page = 0,
    [int]$TimeoutSeconds = 900
)
$ErrorActionPreference = "Stop"
$ProjectRoot = "E:\AI_Workspace\Projects\HindiTeacherAI_RAG"
$Python = "E:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe"

if (!(Test-Path $Python)) { throw "Project Python not found: $Python" }
if ($BatchSize -lt 1) { throw "BatchSize must be at least 1." }

Push-Location $ProjectRoot
try {
    if (!$DryRun) {
        try {
            $health = Invoke-RestMethod "http://127.0.0.1:8089/health" -TimeoutSec 10
            Write-Host "Qwen server health: $($health.status)" -ForegroundColor Green
        }
        catch {
            throw "Qwen server is not available at 127.0.0.1:8089. Start scripts\02_START_QWEN_VISION_SERVER.ps1 in another PowerShell window first."
        }
    }

    $argsList = @("-m", "src.rag_v2.run_visual_captioning")
    if ($All) { $argsList += "--all" }
    else { $argsList += @("--limit", "$BatchSize") }
    if ($DocumentId.Trim()) { $argsList += @("--document-id", $DocumentId.Trim()) }
    if ($Page -gt 0) { $argsList += @("--page", "$Page") }
    $argsList += @("--timeout", "$TimeoutSeconds")
    if ($DryRun) { $argsList += "--dry-run" }

    & $Python @argsList
    if ($LASTEXITCODE -ne 0) { throw "Qwen visual batch failed with exit code $LASTEXITCODE." }
}
finally { Pop-Location }
