param(
    [string]$Question = "Explain the Law of Conservation of Mass and the formation of sodium chloride through electron transfer and ionic bonding. Explain both separately using evidence from the textbook.",
    [int]$TopK = 12
)
$ErrorActionPreference = "Stop"
$Root = "E:\AI_Workspace\Projects\HindiTeacherAI_RAG"
$Python = "E:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe"
if (!(Test-Path $Python)) { throw "Project Python not found: $Python" }
Set-Location $Root
& $Python -m src.text_rag_v1.retrieve $Question --top-k $TopK --no-generate
if ($LASTEXITCODE -ne 0) { throw "Retrieval diagnostic failed." }
