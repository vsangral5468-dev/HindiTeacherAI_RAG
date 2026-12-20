param(
    [Parameter(Mandatory=$true)][string]$Question,
    [string]$Model="gemma3:4b",
    [int]$TopK=8,
    [string]$DocumentId,
    [ValidateSet("native_text","ocr_text","visual_ocr_text","visual_description","manual_annotation","external_reference")]
    [string]$EvidenceType
)
$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "Resolve-HindiTeacherPython.ps1")
$Python = Resolve-HindiTeacherPython -ProjectRoot $ProjectRoot
Push-Location $ProjectRoot
try {
    $RagArgs = @($Question,"--model",$Model,"--top-k",$TopK)
    if ($DocumentId) { $RagArgs += @("--document-id",$DocumentId) }
    if ($EvidenceType) { $RagArgs += @("--evidence-type",$EvidenceType) }
    & $Python -m src.rag_v2.ask_gemma @RagArgs
    if ($LASTEXITCODE -ne 0) { throw "Hybrid Gemma answer failed." }
} finally { Pop-Location }
