$ErrorActionPreference = "Stop"

$ProjectRoot = "F:\AI_Workspace\Projects\HindiTeacherAI_RAG"
$Python = "F:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe"

if (!(Test-Path $Python)) {
    throw "Project Python not found: $Python"
}

Push-Location $ProjectRoot

try {
    Write-Host "========== MERGE TEXT + COMPLETED VISUAL EVIDENCE ==========" -ForegroundColor Cyan

    & $Python -m src.rag_v2.build_index_corpus
    if ($LASTEXITCODE -ne 0) {
        throw "Index corpus build failed."
    }

    Write-Host "========== EMBED WITH BGE-M3 AND INDEX IN QDRANT ==========" -ForegroundColor Cyan

    & $Python -m src.rag_v2.index_qdrant --batch-size 8
    if ($LASTEXITCODE -ne 0) {
        throw "Qdrant indexing failed."
    }

    Write-Host "========== VERIFY RAG V2 INDEX ==========" -ForegroundColor Cyan

    & $Python -m src.rag_v2.verify
    if ($LASTEXITCODE -ne 0) {
        throw "RAG V2 verification failed."
    }

    Write-Host "RAG V2 INDEX BUILD AND VERIFICATION COMPLETED." -ForegroundColor Green
}
finally {
    Pop-Location
}
