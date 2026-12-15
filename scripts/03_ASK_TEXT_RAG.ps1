param(
  [Parameter(Mandatory=$true, Position=0)][string]$Question,
  [int]$TopK = 12,
  [switch]$NoGenerate,
  [string]$Document,
  [ValidateSet("hi","en")][string]$Language,
  [int]$Page
)
$ErrorActionPreference = "Stop"
$Root = "F:\AI_Workspace\Projects\HindiTeacherAI_RAG"
$Python = "F:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe"
Push-Location $Root
try {
  $argsList = @("-m", "src.text_rag_v1.retrieve", $Question, "--top-k", "$TopK")
  if ($NoGenerate) { $argsList += "--no-generate" }
  if ($Document) { $argsList += @("--document", $Document) }
  if ($Language) { $argsList += @("--language", $Language) }
  if ($PSBoundParameters.ContainsKey("Page")) {
    if ($Page -lt 1) { throw "-Page must be a positive physical PDF page number." }
    $argsList += @("--page", "$Page")
  }
  & $Python @argsList
  if ($LASTEXITCODE -ne 0) { throw "Text RAG query failed." }
} finally { Pop-Location }
