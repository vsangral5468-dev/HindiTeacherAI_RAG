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
} finally { Pop-Location }
