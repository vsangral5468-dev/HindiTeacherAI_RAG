[CmdletBinding()]
param(
    [string]$DocumentId,
    [switch]$Apply
)

$ErrorActionPreference = "Stop"
$ProjectRoot = "F:\AI_Workspace\Projects\HindiTeacherAI_RAG"
$Python = "F:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe"

if (!(Test-Path $Python)) {
    throw "Project Python not found: $Python"
}

Push-Location $ProjectRoot
try {
    $ScopeArgs = @()
    if ($DocumentId) {
        $ScopeArgs += @("--document-id", $DocumentId)
    }
    $WriteArgs = @()
    if ($Apply) {
        $WriteArgs += "--apply"
        Write-Host "APPLY MODE: PostgreSQL evidence/chunks and Qdrant vectors will be written." -ForegroundColor Yellow
    }
    else {
        Write-Host "DRY-RUN MODE: no PostgreSQL or Qdrant writes will be performed." -ForegroundColor Cyan
    }

    Write-Host "========== IMPORT COMPLETE VISUAL EVIDENCE INTO POSTGRESQL ==========" -ForegroundColor Cyan
    & $Python -m scripts.phase2e_step22b_import_visual_evidence @ScopeArgs @WriteArgs
    if ($LASTEXITCODE -ne 0) { throw "Visual evidence import failed." }

    Write-Host "========== BUILD CANONICAL POSTGRESQL CHUNKS ==========" -ForegroundColor Cyan
    & $Python -m scripts.phase2e_step23_build_pg_chunks @ScopeArgs @WriteArgs
    if ($LASTEXITCODE -ne 0) { throw "PostgreSQL chunk build failed." }

    Write-Host "========== INDEX PERSISTED CHUNKS INTO QDRANT ==========" -ForegroundColor Cyan
    & $Python -m scripts.phase2e_step24_index_pg_chunks @ScopeArgs @WriteArgs
    if ($LASTEXITCODE -ne 0) { throw "Qdrant indexing failed." }

    Write-Host "========== VERIFY RAG V2 INDEX ==========" -ForegroundColor Cyan
    & $Python -m src.rag_v2.verify
    if ($LASTEXITCODE -ne 0) { throw "RAG V2 verification failed." }

    if ($Apply) {
        Write-Host "POSTGRESQL + QDRANT HYBRID INDEX UPDATE COMPLETED." -ForegroundColor Green
    }
    else {
        Write-Host "Dry-run complete. Review all three reports before rerunning with -Apply." -ForegroundColor Green
    }
}
finally {
    Pop-Location
}
