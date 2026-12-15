[CmdletBinding()]
param(
    [string]$PgBin = "C:\Program Files\PostgreSQL\16\bin",
    [string]$HostName = "127.0.0.1",
    [ValidateRange(1, 65535)][int]$Port = 5432,
    [ValidatePattern('^[A-Za-z_][A-Za-z0-9_]{0,62}$')][string]$Database = "hindi_teacher_ai",
    [string]$User = "postgres",
    [switch]$Apply,
    [switch]$AllowExistingEmptyDatabase
)
$ErrorActionPreference = "Stop"
$Psql = Join-Path $PgBin "psql.exe"
$Createdb = Join-Path $PgBin "createdb.exe"
$SqlFile = Join-Path $PSScriptRoot "001_initial_national_document_schema.sql"
$MigrationId = "001_initial_national_document_schema"
foreach ($path in @($Psql, $Createdb, $SqlFile)) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Required file not found: $path" }
}
function Invoke-Psql {
    param([string]$Db, [string[]]$Arguments)
    $output = & $Psql -h $HostName -p $Port -U $User -d $Db -X -v ON_ERROR_STOP=1 @Arguments
    if ($LASTEXITCODE -ne 0) { throw "psql failed against database '$Db' (exit code $LASTEXITCODE)." }
    return $output
}
function Get-Scalar {
    param([string]$Db, [string]$Sql, [hashtable]$Variables = @{})
    $args = @("-A", "-t")
    foreach ($key in $Variables.Keys) { $args += @("-v", "$key=$($Variables[$key])") }
    $args += @("-c", $Sql)
    return ((Invoke-Psql -Db $Db -Arguments $args) -join "").Trim()
}
$migrationHash = (Get-FileHash -LiteralPath $SqlFile -Algorithm SHA256).Hash.ToLowerInvariant()
Write-Host "HindiTeacherAI PostgreSQL migration preflight" -ForegroundColor Cyan
Write-Host "Target: $($HostName):$Port / $Database"
Write-Host "Migration: $MigrationId"
Write-Host "SHA-256: $migrationHash"
$role = Invoke-Psql -Db "postgres" -Arguments @("-A","-t","-F","|","-c","SELECT current_user, rolsuper, rolcreatedb FROM pg_roles WHERE rolname = current_user;")
if (-not $role) { throw "Could not read PostgreSQL role privileges." }
$roleParts = (($role -join "").Trim() -split "\|")
if ($roleParts.Count -lt 3) { throw "Unexpected PostgreSQL role preflight response: $role" }
$canCreateDb = ($roleParts[2].Trim() -eq "t")
$dbExists = Get-Scalar -Db "postgres" -Sql "SELECT 1 FROM pg_database WHERE datname = :'target_db';" -Variables @{target_db=$Database}
$databaseCreatedByThisRun = $false
if ($dbExists -eq "1") {
    Write-Host "Target database exists." -ForegroundColor Yellow
    $hasLedger = Get-Scalar -Db $Database -Sql "SELECT to_regclass('htdoc.schema_migrations') IS NOT NULL;"
    if ($hasLedger -eq "t") {
        $ledger = Get-Scalar -Db $Database -Sql "SELECT checksum_sha256 FROM htdoc.schema_migrations WHERE migration_id = '$MigrationId';"
        if ($ledger) {
            if ($ledger.Trim().ToLowerInvariant() -ne $migrationHash) {
                throw "Migration checksum mismatch. Database has '$ledger'; supplied file is '$migrationHash'. Refusing to modify the database."
            }
            Write-Host "Migration 001 is already applied with the exact file checksum. No changes required." -ForegroundColor Green
            exit 0
        }
        throw "Migration ledger exists but migration 001 is not recorded. Refusing to guess whether this is a partial or incompatible installation."
    }
    $existingObjects = Get-Scalar -Db $Database -Sql @"
SELECT count(*)
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname NOT IN ('pg_catalog','information_schema')
  AND c.relkind IN ('r','p','v','m','S');
"@
    if ($existingObjects -ne "0") {
        throw "Existing database contains application objects but has no HindiTeacherAI migration ledger. Refusing to modify it."
    }
    if (-not $AllowExistingEmptyDatabase) {
        throw "Existing database is empty but was not created by this installer. Re-run with -AllowExistingEmptyDatabase only after confirming it is the dedicated target."
    }
    Write-Host "Explicit approval supplied for an existing empty database." -ForegroundColor Yellow
}
else {
    if (-not $canCreateDb) { throw "PostgreSQL role '$User' lacks CREATEDB. Cannot create the dedicated target database." }
    Write-Host "Target database does not exist; it will be created only when -Apply is supplied."
}
if (-not $Apply) {
    Write-Host "PREFLIGHT ONLY: no database or schema changes made." -ForegroundColor Green
    Write-Host "To create a new dedicated database and apply migration 001, rerun with -Apply."
    exit 0
}
if ($dbExists -ne "1") {
    Write-Host "Creating dedicated database '$Database' ..."
    & $Createdb -h $HostName -p $Port -U $User -E UTF8 -T template0 $Database
    if ($LASTEXITCODE -ne 0) { throw "Database creation failed. No migration was attempted." }
    $databaseCreatedByThisRun = $true
}
try {
    Write-Host "Applying migration 001 in a single PostgreSQL transaction ..."
    Invoke-Psql -Db $Database -Arguments @("-v","migration_checksum=$migrationHash","-f",$SqlFile) | Out-Host
    $storedHash = Get-Scalar -Db $Database -Sql "SELECT checksum_sha256 FROM htdoc.schema_migrations WHERE migration_id = '$MigrationId';"
    if ($storedHash -ne $migrationHash) { throw "Post-apply checksum verification failed. Expected '$migrationHash', found '$storedHash'." }
    $tableCount = Get-Scalar -Db $Database -Sql "SELECT count(*) FROM pg_tables WHERE schemaname IN ('htdoc','htrag');"
    if ($tableCount -ne "13") { throw "Schema verification failed: expected 13 tables, found '$tableCount'." }
    Write-Host "Migration verified. Tables in htdoc/htrag: $tableCount" -ForegroundColor Green
    Write-Host "PHASE 2 DATABASE FOUNDATION APPLIED." -ForegroundColor Green
}
catch {
    if ($databaseCreatedByThisRun) { Write-Warning "New dedicated database '$Database' may remain empty after failed transactional migration. It was not dropped." }
    throw
}
