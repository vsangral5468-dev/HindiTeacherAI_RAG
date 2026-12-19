[CmdletBinding()]
param([string]$DocumentId,[switch]$Apply)
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "Resolve-HindiTeacherPython.ps1")
$Python = Resolve-HindiTeacherPython -ProjectRoot $ProjectRoot
Push-Location $ProjectRoot
try {
    $Scope = @(); if ($DocumentId) { $Scope = @("--document-id",$DocumentId) }
    $Write = @(); if ($Apply) { $Write = @("--apply"); Write-Warning "APPLY MODE: PostgreSQL and Qdrant will be modified." }
    & $Python -m scripts.phase2e_step22b_import_visual_evidence @Scope @Write
    if ($LASTEXITCODE -ne 0) { throw "Visual evidence import failed." }
    & $Python -m scripts.phase2e_step23_build_pg_chunks @Scope @Write
    if ($LASTEXITCODE -ne 0) { throw "PostgreSQL chunk build failed." }
    & $Python -m scripts.phase2e_step24_index_pg_chunks @Scope @Write
    if ($LASTEXITCODE -ne 0) { throw "Qdrant indexing failed." }
    & $Python -m src.rag_v2.verify
    if ($LASTEXITCODE -ne 0) { throw "RAG V2 verification failed." }
    if ($Apply) {
        $VerifyPath = Join-Path $ProjectRoot "data\processed\rag_v2\reports\verification_report.json"
        if (!(Test-Path $VerifyPath)) { throw "Verification report was not created: $VerifyPath" }
        $Verify = Get-Content -LiteralPath $VerifyPath -Raw | ConvertFrom-Json
        if (-not $Verify.hybrid_ready) {
            throw "Hybrid index verification did not pass. Inspect $VerifyPath before continuing."
        }
        Write-Host "Hybrid PostgreSQL/Qdrant index verified." -ForegroundColor Green
    }
} finally { Pop-Location }
