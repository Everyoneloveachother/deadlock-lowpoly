<#
.SYNOPSIS
  Shows, per pak slot, three separate things: what is INSTALLED in the game right now, whether that
  binary passes the TECHNICAL checks, and what the owner has APPROVED (from releases\ledger.json).

.DESCRIPTION
  Read-only. Sources of truth:
    installed  = the files in <game>\citadel\addons, by SHA-256
    release    = the files in out\release, by SHA-256
    technical  = scripts\vpk_check.py run now on the installed binary (plus cross-pak conflicts)
    approved   = the ledger record of that exact binary; only the owner's words are stored there
  -Json prints the same as one JSON document. -Archive also copies any installed or release binary
  that is not yet in releases\archive\ (the one thing this script can write).

.EXAMPLE
  .\Get-ModState.ps1
  .\Get-ModState.ps1 -Archive
#>
[CmdletBinding()]
param([switch]$Json, [switch]$Archive)
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'DeadlockCommon.psm1') -Force
$root = Get-ProjectRoot
$dl = Get-DeadlockPaths
$release = Join-Path $root 'out\release'
$ledger = @(Get-Ledger)

function Get-PakSet { param([string]$Dir)
    $h = @{}
    if (Test-Path -LiteralPath $Dir) {
        foreach ($f in Get-ChildItem -LiteralPath $Dir -Filter '*.vpk') { $h[$f.Name] = [pscustomobject]@{ Path = $f.FullName; Sha = (Get-Sha256 $f.FullName); Bytes = $f.Length } }
    }
    return $h
}
$inst = Get-PakSet $dl.Addons
$rel = Get-PakSet $release

$conflicts = @()
$perPak = @{}
if ($inst.Count -gt 0) {
    $r = Invoke-ProjectPython 'vpk_check.py' (@($inst.Values | ForEach-Object Path) + @('--stock-index', (Get-StockIndexPath), '--json'))
    $doc = ($r.Lines -join "`n") | ConvertFrom-Json
    foreach ($p in $doc.paks) { $perPak[(Split-Path -Leaf $p.vpk)] = @($p.problems) }
    $conflicts = @($doc.conflicts)
}

$rows = @()
foreach ($name in (@($inst.Keys) + @($rel.Keys) | Sort-Object -Unique)) {
    $i = $inst[$name]; $q = $rel[$name]
    $sha = $null
    if ($i) { $sha = $i.Sha } elseif ($q) { $sha = $q.Sha }
    $rec = $ledger | Where-Object { $_.sha256 -eq $sha } | Select-Object -First 1
    $installed = 'no'
    if ($i -and $q -and $i.Sha -eq $q.Sha) { $installed = 'yes (= release)' }
    elseif ($i -and $q) { $installed = 'yes, DIFFERS from release' }
    elseif ($i) { $installed = 'yes, not in release' }
    $tech = 'not installed'
    if ($i) { if (@($perPak[$name]).Count -eq 0) { $tech = 'pak check pass' } else { $tech = 'FAIL: ' + (@($perPak[$name])[0]) } }
    if ($rec -and $rec.technical -and ($rec.technical.PSObject.Properties.Name -contains 'model_audit')) { $tech += '; audit: ' + $rec.technical.model_audit }
    $hero = '?'; $appr = 'NO LEDGER RECORD'
    if ($rec) {
        $hero = $rec.hero
        $appr = $rec.approval.status
        if ($rec.approval.PSObject.Properties.Name -contains 'scope' -and $rec.approval.scope) { $appr += ': ' + $rec.approval.scope }
    }
    if ($Archive) {
        foreach ($b in @($i, $q)) { if ($b) { [void](Save-PakArchive -Path $b.Path -Label ("{0}_{1}" -f ($name -replace '_dir\.vpk$', ''), $hero)) } }
    }
    $rows += [pscustomobject]@{ Pak = ($name -replace '_dir\.vpk$', ''); Hero = $hero; Sha = $sha.Substring(0, 12); Installed = $installed; Technical = $tech; Approved = $appr }
}

if ($Json) {
    [ordered]@{ game_build = $dl.BuildId; addons = $dl.Addons; rows = $rows; conflicts = $conflicts } | ConvertTo-Json -Depth 6
    exit 0
}
Write-Output ("Game build {0}; addons: {1}" -f $dl.BuildId, $dl.Addons)
$patched = $false
if (Test-Path $dl.GameInfo) { $patched = [bool](Select-String -Path $dl.GameInfo -Pattern '^\s*Game\s+citadel/addons' -Quiet) }
Write-Output ("gameinfo.gi addons search path: {0}" -f $(if ($patched) { 'present' } else { 'ABSENT (paks will not load)' }))
Write-Output ''
foreach ($r in $rows) {
    Write-Output ("{0}  {1,-9} {2}" -f $r.Pak, $r.Hero, $r.Sha)
    Write-Output ("    installed : {0}" -f $r.Installed)
    Write-Output ("    technical : {0}" -f $r.Technical)
    Write-Output ("    approved  : {0}" -f $r.Approved)
}
foreach ($c in $conflicts) { Write-Output ("CONFLICT between installed paks: {0}" -f $c) }
$unknown = @($rows | Where-Object { $_.Approved -eq 'NO LEDGER RECORD' })
if ($unknown.Count -gt 0) { Write-Output ("NOTE: {0} binary(ies) without a ledger record: {1}" -f $unknown.Count, (($unknown | ForEach-Object Pak) -join ', ')) }
exit 0
