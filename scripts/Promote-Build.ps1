<#
.SYNOPSIS
  Makes a finished candidate build the release for its pak slot: out\release\pakNN_dir.vpk.
  Does not install anything and does not record any approval.

.DESCRIPTION
  1. the build's manifest must say "built" and the pak must still have the recorded SHA-256
  2. strict pak check on the candidate together with the other release paks (cross-pak conflicts)
  3. the pak it replaces is archived byte-for-byte under releases\archive\ first
  4. the new pak replaces the old one in a single move (the old file stays whole until then)
  5. releases\ledger.json gets a record: technical = pass, approval = none
  6. out\release\release.json lists the release set with hashes (used on machines without Python)

.PARAMETER Build
  A build folder (builds\<name>\<id>) or just <name>, meaning that hero's latest build.

.PARAMETER ListOnly
  Promotes nothing. Runs the strict check on the paks that are in the release now and (re)writes release.json.

.EXAMPLE
  .\Promote-Build.ps1 -ListOnly
  .\Promote-Build.ps1 -Build warden -WhatIf
  .\Promote-Build.ps1 -Build builds\warden\20261201_153000_helmet -Note 'helmet pass'
#>
[CmdletBinding(SupportsShouldProcess = $true, DefaultParameterSetName = 'Promote')]
param(
    [Parameter(Mandatory, ParameterSetName = 'Promote')][string]$Build,
    [Parameter(ParameterSetName = 'Promote')][string]$Note = '',
    # Only (re)write release.json for the paks that are in the release now, after the strict check.
    # Changes no pak and no ledger record. Needed before carrying out\release to a machine without Python.
    [Parameter(Mandatory, ParameterSetName = 'List')][switch]$ListOnly,
    [string]$ReleaseDir
)
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
# -WhatIf must stop only the writes. Left switched on, PowerShell also silently skips read-only steps
# (ForEach-Object <property>, Get-FileHash), so a dry run checked less than a real run or failed outright.
$DryRun = [bool]$WhatIfPreference
$WhatIfPreference = $false
Import-Module (Join-Path $PSScriptRoot 'DeadlockCommon.psm1') -Force
$root = Get-ProjectRoot
if (-not $ReleaseDir) { $ReleaseDir = Join-Path $root 'out\release' }

# release.json: what out\release must contain, for a machine that has no Python to run the strict check
function Write-ReleaseList {
    $set = [ordered]@{}
    foreach ($p in Get-ChildItem -LiteralPath $ReleaseDir -Filter 'pak*_dir.vpk' | Sort-Object Name) {
        $set[$p.Name] = [ordered]@{ sha256 = (Get-Sha256 $p.FullName); bytes = $p.Length }
    }
    [IO.File]::WriteAllText((Join-Path $ReleaseDir 'release.json'), ([ordered]@{ written = (Get-Date).ToString('s'); paks = $set } | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding($false)))
}

if ($ListOnly) {
    $all = @()
    if (Test-Path -LiteralPath $ReleaseDir) { $all = @(Get-ChildItem -LiteralPath $ReleaseDir -Filter 'pak*_dir.vpk' | Sort-Object Name) }
    if ($all.Count -eq 0) { Write-Result $false "no paks in $ReleaseDir; nothing listed"; exit 1 }
    $t = Test-Pak -Path @($all | ForEach-Object { $_.FullName })
    if (-not $t.Ok) {
        $t.Lines | Where-Object { $_ -match 'PROBLEM|CONFLICT|FAIL' } | Select-Object -First 10 | ForEach-Object { Write-Output "  $_" }
        Write-Result $false 'the release set fails the pak check; release.json not written'
        exit 1
    }
    foreach ($p in $all) { Write-Output ("  {0}  {1}  {2} bytes" -f $p.Name, (Get-Sha256 $p.FullName).Substring(0, 12), $p.Length) }
    if ($DryRun) { Write-Result $true 'dry run: the release set passes the pak check, release.json not written'; exit 0 }
    Write-ReleaseList
    Write-Result $true ("release.json lists {0} pak(s); no pak, ledger record or approval changed" -f $all.Count)
    exit 0
}

if (-not (Test-Path -LiteralPath $Build)) {
    $latest = Join-Path $root "builds\$Build\latest.txt"
    if (-not (Test-Path -LiteralPath $latest)) { Write-Result $false "no build folder and no latest build for '$Build'"; exit 1 }
    $Build = Join-Path $root ("builds\$Build\" + (Get-Content -LiteralPath $latest -Raw).Trim())
}
$Build = (Resolve-Path -LiteralPath $Build).Path
$mf = Join-Path $Build 'manifest.json'
if (-not (Test-Path -LiteralPath $mf)) { Write-Result $false "no manifest.json in $Build"; exit 1 }
$m = Get-Content -LiteralPath $mf -Raw | ConvertFrom-Json
if ($m.result -ne 'built') { Write-Result $false "build $($m.build_id) is '$($m.result)', not 'built'; nothing promoted"; exit 1 }
$pak = Join-Path $Build $m.outputs.pak
if (-not (Test-Path -LiteralPath $pak)) { Write-Result $false "pak missing: $pak"; exit 1 }
$sha = Get-Sha256 $pak
if ($sha -ne $m.outputs.pak_sha256) { Write-Result $false 'pak no longer matches the hash in its manifest; nothing promoted'; exit 1 }

$dstName = $m.outputs.pak
$dst = Join-Path $ReleaseDir $dstName
$others = @()
if (Test-Path -LiteralPath $ReleaseDir) { $others = @(Get-ChildItem -LiteralPath $ReleaseDir -Filter 'pak*_dir.vpk' | Where-Object { $_.Name -ne $dstName } | ForEach-Object FullName) }
$t = Test-Pak -Path (@($pak) + $others)
if (-not $t.Ok) {
    $t.Lines | Where-Object { $_ -match 'PROBLEM|CONFLICT|FAIL' } | Select-Object -First 10 | ForEach-Object { Write-Output "  $_" }
    Write-Result $false 'candidate fails the pak check against the release set; nothing promoted'
    exit 1
}

$replaced = $null
if (Test-Path -LiteralPath $dst) {
    $replaced = Get-Sha256 $dst
    if ($replaced -eq $sha) { Write-Result $true "$dstName in the release already is this build ($($sha.Substring(0,12)))"; exit 0 }
}
Write-Output ("  promote {0}  {1}  ->  {2}" -f $m.name, $sha.Substring(0, 12), $dst)
if ($replaced) { Write-Output ("  replaces {0} (kept in releases\archive)" -f $replaced.Substring(0, 12)) }
if ($DryRun) { Write-Result $true 'dry run: all checks passed, nothing changed'; exit 0 }

$ledger = @(Get-Ledger)
if ($replaced) {
    $oldArchive = Save-PakArchive -Path $dst -Label ("{0}_{1}" -f ($dstName -replace '_dir\.vpk$', ''), $m.name)
    if (-not ($ledger | Where-Object { $_.sha256 -eq $replaced })) {
        $ledger += [pscustomobject][ordered]@{
            sha256 = $replaced; pak = [int]$m.pak; hero = $m.name; archive = $oldArchive
            note = 'found in out\release without a ledger record when it was replaced'
            technical = [ordered]@{ pak_check = 'unknown' }; approval = [ordered]@{ status = 'none' }
        }
    }
}
Copy-Atomic -Source $pak -Destination $dst
$archive = Save-PakArchive -Path $dst -Label ("{0}_{1}" -f ($dstName -replace '_dir\.vpk$', ''), $m.name)

$meshes = @($m.inputs.meshes | ForEach-Object { [ordered]@{ stock_mesh = $_.stock_mesh; path = $_.path; sha256 = $_.sha256 } })
$rec = [pscustomobject][ordered]@{
    sha256     = $sha
    pak        = [int]$m.pak
    hero       = $m.name
    model      = $m.model
    bytes      = [int64]$m.outputs.pak_bytes
    built      = $m.finished
    game_build = $m.game_build
    stock_crc  = $m.stock_crc
    build      = $Build.Substring($root.Length + 1)
    recipe     = $m.recipe
    sources    = $meshes
    pipeline   = $m.pipeline
    archive    = $archive
    promoted   = (Get-Date).ToString('s')
    replaced   = $replaced
    note       = $Note
    technical  = [ordered]@{ pak_check = 'pass'; checked = (Get-Date).ToString('s'); build_checks = $m.checks; model_audit = 'not run' }
    approval   = [ordered]@{ status = 'none'; scope = ''; words = ''; date = ''; seen_in_game = $false }
}
$ledger = @($ledger | Where-Object { $_.sha256 -ne $sha }) + $rec
Save-Ledger -Paks $ledger

Write-ReleaseList

Write-Result $true ("{0} is now {1} build {2} ({3}); not installed, approval: none" -f $dstName, $m.name, $m.build_id, $sha.Substring(0, 12))
exit 0
