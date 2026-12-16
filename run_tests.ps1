$ErrorActionPreference = "Stop"
$python = "E:\AI_Workspace\Environments\HindiTeacherAI_RAG\Scripts\python.exe"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
& $python -m unittest discover -s (Join-Path $here "tests") -v
if ($LASTEXITCODE -ne 0) { throw "Citation validator tests failed." }
Write-Host "ALL CITATION VALIDATOR TESTS PASSED" -ForegroundColor Green
