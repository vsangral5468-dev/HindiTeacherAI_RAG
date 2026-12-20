$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot "Resolve-HindiTeacherPython.ps1")
$Python = Resolve-HindiTeacherPython -ProjectRoot $ProjectRoot
$Requirements = Join-Path $ProjectRoot "requirements-phase2.txt"
if (!(Test-Path $Requirements)) { throw "Phase 2 dependency manifest missing: $Requirements" }
Push-Location $ProjectRoot
try {
    & $Python -m pip install -r $Requirements
    if ($LASTEXITCODE -ne 0) { throw "Phase 2 Python dependency installation failed." }
    & $Python -c "import psycopg; from importlib.metadata import version; print('psycopg:', psycopg.__version__); print('qdrant-client:', version('qdrant-client'))"
    if ($LASTEXITCODE -ne 0) { throw "Phase 2 dependency verification failed." }
} finally { Pop-Location }
