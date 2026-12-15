$ErrorActionPreference = "Stop"
$Root = "F:\AI_Workspace\Projects\HindiTeacherAI_RAG"
$Python = "F:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe"
Push-Location $Root
try {
  Write-Host "========== CHECK LOCAL SERVICES ==========" -ForegroundColor Cyan
  Invoke-RestMethod "http://127.0.0.1:11434/api/tags" -TimeoutSec 10 | Out-Null
  & $Python -c "import qdrant_client; print('qdrant-client:', qdrant_client.__version__ if hasattr(qdrant_client,'__version__') else 'available')"
  if ($LASTEXITCODE -ne 0) { throw "qdrant-client is not available in project Python." }
  Write-Host "========== BUILD TEXT-ONLY INDEX ==========" -ForegroundColor Cyan
  & $Python -m src.text_rag_v1.index
  if ($LASTEXITCODE -ne 0) { throw "Text indexing failed." }
} finally { Pop-Location }


