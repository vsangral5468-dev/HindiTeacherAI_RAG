[CmdletBinding()]
param(
    [string]$PgBin = "C:\Program Files\PostgreSQL\16\bin",
    [string]$HostName = "127.0.0.1",
    [ValidateRange(1,65535)][int]$Port = 5432,
    [ValidatePattern('^[A-Za-z_][A-Za-z0-9_]{0,62}$')][string]$Database = "hindi_teacher_ai",
    [string]$User = "postgres",
    [switch]$Apply
)
$ErrorActionPreference = "Stop"
$psql = Join-Path $PgBin "psql.exe"
$sqlFile = Join-Path $PSScriptRoot "002_chunk_lexical_search.sql"
foreach ($p in @($psql,$sqlFile)) {
    if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { throw "Required file not found: $p" }
}
function Scalar([string]$db,[string]$sql) {
    $out = & $psql -h $HostName -p $Port -U $User -d $db -X -A -t -v ON_ERROR_STOP=1 -c $sql
    if ($LASTEXITCODE -ne 0) { throw "psql failed for database '$db'." }
    return (($out -join "").Trim())
}
$hash = (Get-FileHash -LiteralPath $sqlFile -Algorithm SHA256).Hash.ToLowerInvariant()
$exists = Scalar "postgres" "SELECT 1 FROM pg_database WHERE datname = '$Database';"
if ($exists -ne "1") { throw "Dedicated database '$Database' does not exist. Refusing to create it." }
$ledger = Scalar $Database "SELECT COALESCE((SELECT checksum_sha256 FROM htdoc.schema_migrations WHERE migration_id='002_chunk_lexical_search'),'');"
if ($ledger -eq $hash) {
    Write-Host "Migration 002 already applied with matching checksum. No changes." -ForegroundColor Green
    exit 0
}
if ($ledger -and $ledger -ne "GENERATED_BY_APPLY_SCRIPT") {
    throw "Migration 002 checksum mismatch ('$ledger' vs '$hash'). Refusing to modify database."
}
$base = Scalar $Database "SELECT to_regclass('htrag.rag_chunks') IS NOT NULL AND to_regclass('htdoc.schema_migrations') IS NOT NULL;"
if ($base -ne "t") { throw "Migration 001 foundation is missing. Apply/verify it first." }
if (-not $Apply) {
    Write-Host "PREFLIGHT ONLY: target=$Database migration=002 sha256=$hash. No database changes." -ForegroundColor Yellow
    Write-Host "Apply only after reviewing the target database: rerun with -Apply."
    exit 0
}
& $psql -h $HostName -p $Port -U $User -d $Database -X -v ON_ERROR_STOP=1 -f $sqlFile
if ($LASTEXITCODE -ne 0) { throw "Migration 002 failed; inspect PostgreSQL transaction state." }
$stored = Scalar $Database "SELECT checksum_sha256 FROM htdoc.schema_migrations WHERE migration_id='002_chunk_lexical_search';"
if ($stored -ne "GENERATED_BY_APPLY_SCRIPT") { throw "Unexpected migration ledger state: $stored" }
Scalar $Database "UPDATE htdoc.schema_migrations SET checksum_sha256='$hash' WHERE migration_id='002_chunk_lexical_search' AND checksum_sha256='GENERATED_BY_APPLY_SCRIPT';" | Out-Null
$verified = Scalar $Database "SELECT checksum_sha256 FROM htdoc.schema_migrations WHERE migration_id='002_chunk_lexical_search';"
if ($verified -ne $hash) { throw "Checksum verification failed." }
Write-Host "MIGRATION 002 APPLIED AND CHECKSUM VERIFIED." -ForegroundColor Green
