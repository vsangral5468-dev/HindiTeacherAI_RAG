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
$Placeholder = "GENERATED_BY_APPLY_SCRIPT"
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
    $psqlArgs = @("-A", "-t")
    foreach ($key in $Variables.Keys) { $psqlArgs += @("-v", "$key=$($Variables[$key])") }
    $psqlArgs += @("-c", $Sql)
    return ((Invoke-Psql -Db $Db -Arguments $psqlArgs) -join "").Trim()
}
function Set-AndVerifyChecksum {
    param([string]$ExpectedHash)
    $tables = Get-Scalar -Db $Database -Sql "SELECT count(*) FROM pg_tables WHERE schemaname IN ('htdoc','htrag');"
    $indexes = Get-Scalar -Db $Database -Sql "SELECT count(*) FROM pg_indexes WHERE schemaname IN ('htdoc','htrag');"
    $trigger = Get-Scalar -Db $Database -Sql "SELECT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='trg_documents_search_vector' AND NOT tgisinternal);"
    $sequence = Get-Scalar -Db $Database -Sql "SELECT to_regclass('htrag.indexing_outbox_outbox_id_seq') IS NOT NULL;"
    if ($tables -ne "13" -or $indexes -ne "31" -or $trigger -ne "t" -or $sequence -ne "t") {
        throw "Schema inventory is incomplete (tables=$tables, indexes=$indexes, trigger=$trigger, sequence=$sequence). Checksum will not be recorded."
    }
    $sql = "UPDATE htdoc.schema_migrations SET checksum_sha256='$ExpectedHash' WHERE migration_id='$MigrationId' AND checksum_sha256='$Placeholder';"
    Invoke-Psql -Db $Database -Arguments @("-c",$sql) | Out-Host
    $stored = Get-Scalar -Db $Database -Sql "SELECT checksum_sha256 FROM htdoc.schema_migrations WHERE migration_id='$MigrationId';"
    if ($stored -ne $ExpectedHash) { throw "Checksum verification failed. Expected '$ExpectedHash', found '$stored'." }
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
$serverVersion = Get-Scalar -Db "postgres" -Sql "SHOW server_version_num;"
if ([int]$serverVersion -lt 160000) { throw "PostgreSQL 16 or later is required. Server reports version_num=$serverVersion." }
$dbExists = Get-Scalar -Db "postgres" -Sql "SELECT 1 FROM pg_database WHERE datname = :'target_db';" -Variables @{target_db=$Database}
if ($dbExists -eq "1") {
    Write-Host "Target database exists." -ForegroundColor Yellow
    $hasLedger = Get-Scalar -Db $Database -Sql "SELECT to_regclass('htdoc.schema_migrations') IS NOT NULL;"
    if ($hasLedger -eq "t") {
        $ledger = Get-Scalar -Db $Database -Sql "SELECT checksum_sha256 FROM htdoc.schema_migrations WHERE migration_id = '$MigrationId';"
        if ($ledger -eq $migrationHash) {
            Write-Host "Migration 001 is already applied with the exact file checksum. No changes required." -ForegroundColor Green
            exit 0
        }
        if ($ledger -eq $Placeholder) {
            Write-Warning "Found the legacy post-commit checksum placeholder. Verifying the complete schema inventory before repairing the ledger."
            if (-not $Apply) {
                Write-Host "PREFLIGHT ONLY: schema appears eligible for checksum-ledger repair; no changes made."
                exit 0
            }
            Set-AndVerifyChecksum -ExpectedHash $migrationHash
            Write-Host "Legacy checksum ledger repaired; migration SQL was not rerun." -ForegroundColor Green
            exit 0
        }
        if ($ledger) {
            throw "Migration checksum mismatch. Database has '$ledger'; supplied file is '$migrationHash'. Refusing to modify the database."
        }
        throw "Migration ledger exists but migration 001 is not recorded. Refusing to guess whether this is a partial or incompatible installation."
    }
    $existingObjects = Get-Scalar -Db $Database -Sql @"
SELECT
    (SELECT count(*) FROM pg_class c
     JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname NOT IN ('pg_catalog','information_schema','public')
       AND c.relkind IN ('r','p','v','m','S'))
  + (SELECT count(*) FROM pg_namespace
     WHERE nspname NOT IN ('pg_catalog','information_schema','public'));
"@
    if ($existingObjects -ne "0") { throw "Existing database contains application objects but has no HindiTeacherAI migration ledger. Refusing to modify it." }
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
$createdHere = $false
if ($dbExists -ne "1") {
    Write-Host "Creating dedicated database '$Database' ..."
    & $Createdb -h $HostName -p $Port -U $User -E UTF8 -T template0 $Database
    if ($LASTEXITCODE -ne 0) { throw "Database creation failed. No migration was attempted." }
    $createdHere = $true
}
try {
    Write-Host "Applying migration 001 in a transaction ..."
    Invoke-Psql -Db $Database -Arguments @("-f",$SqlFile) | Out-Host
    Set-AndVerifyChecksum -ExpectedHash $migrationHash
    Write-Host "PHASE 2 DATABASE FOUNDATION APPLIED." -ForegroundColor Green
}
catch {
    if ($createdHere) { Write-Warning "New database '$Database' was created but migration failed. It was not dropped; inspect it before retrying." }
    throw
}
