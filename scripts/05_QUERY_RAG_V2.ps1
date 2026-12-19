param(
    [string]$Question="किसकी मिट्टी में हम उगे और किसमें हमें दाना-पानी मिला?",
    [int]$Limit=8,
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
    $RagArgs = @($Question,"--limit",$Limit)
    if ($DocumentId) { $RagArgs += @("--document-id",$DocumentId) }
    if ($EvidenceType) { $RagArgs += @("--evidence-type",$EvidenceType) }
    & $Python -m src.rag_v2.hybrid_retrieve @RagArgs
    if ($LASTEXITCODE -ne 0) { throw "Hybrid retrieval failed." }
} finally { Pop-Location }
