[CmdletBinding()]
param([string]$DocumentId,[switch]$Apply)
$ErrorActionPreference = "Stop"
$Canonical = Join-Path $PSScriptRoot "04_BUILD_RAG_V2_INDEX_F.ps1"
if (!(Test-Path $Canonical)) { throw "Canonical hybrid indexer missing: $Canonical" }
Write-Warning "Legacy file-corpus indexer retired; using PostgreSQL stable-chunk indexing."
if ($DocumentId) { & $Canonical -DocumentId $DocumentId -Apply:$Apply }
else { & $Canonical -Apply:$Apply }
if ($LASTEXITCODE -ne 0) { throw "Canonical hybrid indexer failed." }
