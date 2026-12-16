$ErrorActionPreference = "Stop"
$Root = "E:\AI_Workspace\Projects\HindiTeacherAI_RAG"
$Python = "E:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe"
Push-Location $Root
try {
  Write-Host "========== VALIDATE EXISTING HINDI + ENGLISH TEXT ONLY ==========" -ForegroundColor Cyan
  & $Python -m src.text_rag_v1.prepare
  if ($LASTEXITCODE -ne 0) { throw "Text corpus validation failed." }
} finally { Pop-Location }
