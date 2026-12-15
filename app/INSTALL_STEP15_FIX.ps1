param([Parameter(Mandatory=$true)][string]$ProjectRoot)
$ErrorActionPreference="Stop"
$ProjectRoot=[IO.Path]::GetFullPath($ProjectRoot)
$stamp=Get-Date -Format "yyyyMMdd_HHmmss"
$src=Join-Path $PSScriptRoot "scripts\phase2e_step15_metadata_review.py"
$dst=Join-Path $ProjectRoot "scripts\phase2e_step15_metadata_review.py"
$testSrc=Join-Path $PSScriptRoot "tests\test_step15_metadata_review.py"
$testDst=Join-Path $ProjectRoot "tests\test_step15_metadata_review.py"
foreach($p in @(@{S=$src;D=$dst},@{S=$testSrc;D=$testDst})){
  if(!(Test-Path -LiteralPath $p.S -PathType Leaf)){throw "Missing package file: $($p.S)"}
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $p.D)|Out-Null
  if(Test-Path -LiteralPath $p.D -PathType Leaf){Copy-Item -LiteralPath $p.D -Destination "$($p.D).bak_step15fix_$stamp" -Force}
  Copy-Item -LiteralPath $p.S -Destination $p.D -Force
}
Write-Host "Step 15 schema-aware fix installed. Backups created where prior files existed."
