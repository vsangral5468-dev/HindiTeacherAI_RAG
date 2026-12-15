param(
    [Parameter(Mandatory=$true)][string]$Question,
    [Parameter(Mandatory=$true)][string]$Model,
    [int]$TopK = 8
)
$ErrorActionPreference = "Stop"
$ProjectRoot = "E:\AI_Workspace\Projects\HindiTeacherAI_RAG"
$Python = "E:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe"
Push-Location $ProjectRoot
try {
    & $Python -m src.rag_v2.ask_gemma $Question --model $Model --top-k $TopK
    if ($LASTEXITCODE -ne 0) { throw "Grounded answer generation failed." }
} finally { Pop-Location }
