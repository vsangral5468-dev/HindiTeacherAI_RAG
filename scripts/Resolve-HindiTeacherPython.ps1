function Resolve-HindiTeacherPython {
    [CmdletBinding()]
    param([Parameter(Mandatory = $true)][string]$ProjectRoot)
    $Root = (Resolve-Path -LiteralPath $ProjectRoot).Path
    $Workspace = Split-Path -Parent (Split-Path -Parent $Root)
    $Candidates = @()
    if ($env:HINDI_TEACHER_PYTHON) { $Candidates += $env:HINDI_TEACHER_PYTHON }
    $Candidates += Join-Path $Workspace "Environments\HindiTeacherAI_RAG\Scripts\python.exe"
    $Candidates += Join-Path $Root ".venv\Scripts\python.exe"
    foreach ($Path in $Candidates) {
        if (Test-Path -LiteralPath $Path -PathType Leaf) {
            return (Resolve-Path -LiteralPath $Path).Path
        }
    }
    throw "Python 3.12 environment not found. Set HINDI_TEACHER_PYTHON. Checked: $($Candidates -join '; ')"
}
