param([string]$Question = "किसकी मिट्टी में हम उगे और किसमें हमें दाना-पानी मिला?", [int]$Limit = 8)
$ErrorActionPreference = "Stop"
$ProjectRoot = "E:\AI_Workspace\Projects\HindiTeacherAI_RAG"
$Python = "E:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe"
Push-Location $ProjectRoot
try {
    & $Python -m src.rag_v2.retrieve $Question --limit $Limit
    if ($LASTEXITCODE -ne 0) { throw "RAG V2 retrieval failed." }
} finally { Pop-Location }
