<#
.SYNOPSIS
  Copies built pakNN_dir.vpk files into Deadlock's addons folder.

.DESCRIPTION
  Nothing is installed unless every selected pak passes the strict check (scripts\vpk_check.py: only
  .vmdl_c/.vmat_c/.vtex_c, every payload byte present and matching its CRC, references resolve) AND the
  resulting set in addons has no conflicting paths. There is no switch to skip this.
  On a machine without Python (the laptop) the paks must match the SHA-256 values in release.json, which
  Promote-Build.ps1 writes next to them after the strict check passed on the build machine.
  A pak about to be overwritten in addons is first copied to releases\archive\ if it is not there yet.
  Files already identical in addons are skipped. Other paks in addons are left alone unless -Exclusive
  is given, which parks them in <project>\parked\<timestamp>\ first.

.PARAMETER Source
  Folder holding the paks: out\release, or one build folder (builds\<hero>\<id>) to try a candidate.

.EXAMPLE
  .\Install-Mods.ps1 -Source ..\out\release -WhatIf
  .\Install-Mods.ps1 -Source ..\out\release -Include pak06
  .\Install-Mods.ps1 -Source ..\builds\warden\20261201_153000_helmet
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [Parameter(Mandatory)][string]$Source,
    [string[]]$Include,
    [switch]$Exclusive
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
# -WhatIf must stop only the writes. Left switched on, PowerShell also silently skips read-only steps
# (ForEach-Object <property>, Get-FileHash), so a dry run could not even run the content check.
$DryRun = [bool]$WhatIfPreference
$WhatIfPreference = $false
Import-Module (Join-Path $PSScriptRoot 'DeadlockCommon.psm1') -Force

$dl = Get-DeadlockPaths
$tools = Get-ToolPaths
if (-not (Test-Path $Source)) { Write-Result $false "source folder not found: $Source"; exit 1 }
$Source = (Resolve-Path -LiteralPath $Source).Path

$paks = @(Get-ChildItem $Source -Filter 'pak*_dir.vpk' | Sort-Object Name)
if ($Include) {
    $paks = @($paks | Where-Object { $n = $_.BaseName -replace '_dir$', ''; $Include -contains $n })
}
if ($paks.Count -eq 0) { Write-Result $false "no pakNN_dir.vpk files selected in $Source"; exit 1 }

foreach ($p in $paks) {
    if ($p.Name -notmatch '^pak(\d\d)_dir\.vpk$') { Write-Result $false "bad pak name (need pak01..pak99): $($p.Name)"; exit 1 }
}

if (Get-Process -Name 'deadlock', 'project8' -ErrorAction SilentlyContinue) {
    Write-Output 'NOTE: Deadlock is running. New paks load on the next game start.'
}

# ---- content check (never skipped) ----------------------------------------------
$names = @($paks | ForEach-Object Name)
$staying = @()
if ((Test-Path $dl.Addons) -and -not $Exclusive) {
    $staying = @(Get-ChildItem $dl.Addons -Filter '*.vpk' | Where-Object { $names -notcontains $_.Name } | ForEach-Object FullName)
}
if (Test-Path $tools.Python) {
    $t = Test-Pak -Path (@($paks | ForEach-Object FullName) + $staying)
    if (-not $t.Ok) {
        $t.Lines | Where-Object { $_ -match 'PROBLEM|CONFLICT|BAD|FAIL' } | Select-Object -First 12 | ForEach-Object { Write-Output ("  " + $_) }
        Write-Result $false 'content check failed; nothing installed'
        exit 1
    }
    Write-Output ("Strict content check passed for {0} pak(s), no conflict with the {1} other pak(s) in addons." -f $paks.Count, $staying.Count)
} else {
    $rj = Join-Path $Source 'release.json'
    if (-not (Test-Path $rj)) { Write-Result $false 'no Python here and no release.json next to the paks: cannot verify them; nothing installed'; exit 1 }
    $want = (Get-Content -LiteralPath $rj -Raw | ConvertFrom-Json).paks
    foreach ($p in $paks) {
        $w = $want.PSObject.Properties | Where-Object { $_.Name -eq $p.Name } | Select-Object -First 1
        if (-not $w -or $w.Value.sha256 -ne (Get-Sha256 $p.FullName)) {
            Write-Result $false "$($p.Name) does not match release.json; nothing installed"
            exit 1
        }
    }
    Write-Output ("{0} pak(s) match release.json (checked on the build machine)." -f $paks.Count)
}

# ---- copy ---------------------------------------------------------------------
if (-not (Test-Path $dl.Addons)) {
    if (-not $DryRun) { New-Item -ItemType Directory -Force -Path $dl.Addons | Out-Null }
}

if ($Exclusive -and (Test-Path $dl.Addons)) {
    $others = @(Get-ChildItem $dl.Addons -Filter '*.vpk' | Where-Object { $names -notcontains $_.Name })
    if ($others.Count -gt 0) {
        $park = Join-Path (Get-ProjectRoot) ('parked\' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
        foreach ($o in $others) {
            if (-not $DryRun) {
                New-Item -ItemType Directory -Force -Path $park | Out-Null
                Move-Item $o.FullName $park
            }
            Write-Output ("  parked  {0}" -f $o.Name)
        }
    }
}

$copied = 0; $same = 0
$log = Join-Path (Get-ProjectRoot) 'releases\installs.log'
foreach ($p in $paks) {
    $dst = Join-Path $dl.Addons $p.Name
    $sha = Get-Sha256 $p.FullName
    if ((Test-Path $dst) -and ((Get-Sha256 $dst) -eq $sha)) {
        Write-Output ("  same    {0}" -f $p.Name); $same++; continue
    }
    if (-not $DryRun) {
        if (Test-Path $dst) { [void](Save-PakArchive -Path $dst -Label (($p.Name -replace '_dir\.vpk$', '') + '_was_installed')) }
        Copy-Atomic -Source $p.FullName -Destination $dst
        New-Item -ItemType Directory -Force -Path (Split-Path $log) | Out-Null
        Add-Content -LiteralPath $log -Value ("{0}`tinstall`t{1}`t{2}`t{3}" -f (Get-Date).ToString('s'), $p.Name, $sha, $Source)
    }
    Write-Output ("  install {0}  ({1:N0} bytes, {2})" -f $p.Name, $p.Length, $sha.Substring(0, 12)); $copied++
}

$patched = $false
if (Test-Path $dl.GameInfo) { $patched = [bool](Select-String -Path $dl.GameInfo -Pattern '^\s*Game\s+citadel/addons' -Quiet) }
if (-not $patched) { Write-Output 'NOTE: gameinfo.gi has no addons search path yet. Run Patch-GameInfo.ps1 or the paks will not load.' }

if ($DryRun) { Write-Result $true ("dry run: {0} would be installed, {1} already up to date; nothing changed" -f $copied, $same); exit 0 }
Write-Result $true ("{0} installed, {1} already up to date, addons: {2}" -f $copied, $same, $dl.Addons)
exit 0
