<#
.SYNOPSIS
  Copies built pakNN_dir.vpk files into Deadlock's addons folder.

.DESCRIPTION
  Every pak is content-checked first (scripts\vpk_list.py): only model, material
  and texture files are allowed unless -AllowExtensions adds more. Files already
  identical in addons are skipped. Other paks in addons are left alone unless
  -Exclusive is given, which parks them in <project>\parked\<timestamp>\ first.

.EXAMPLE
  .\Install-Mods.ps1 -Source ..\out\release -WhatIf
  .\Install-Mods.ps1 -Source ..\out\release -Include pak06
  .\Install-Mods.ps1 -Source ..\out\test -Exclusive
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [Parameter(Mandatory)][string]$Source,
    [string[]]$Include,
    [string]$AllowExtensions = '',
    [switch]$Exclusive,
    [switch]$SkipContentCheck
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'DeadlockCommon.psm1') -Force

$dl = Get-DeadlockPaths
$tools = Get-ToolPaths
if (-not (Test-Path $Source)) { Write-Result $false "source folder not found: $Source"; exit 1 }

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

# ---- content check -----------------------------------------------------------
if (-not $SkipContentCheck) {
    if (Test-Path $tools.Python) {
        foreach ($p in $paks) {
            $a = @('-I', (Join-Path $PSScriptRoot 'vpk_list.py'), $p.FullName)
            if ($AllowExtensions) { $a += @('--allow', $AllowExtensions) }
            $out = & $tools.Python @a 2>&1
            if ($LASTEXITCODE -ne 0) {
                $out | Select-Object -Last 6 | ForEach-Object { Write-Output ("  " + $_) }
                Write-Result $false "content check failed for $($p.Name); nothing installed"
                exit 1
            }
        }
        Write-Output ("Content check passed for {0} pak(s)." -f $paks.Count)
    } else {
        Write-Output 'NOTE: no Python found, content check skipped (paks were checked when built).'
    }
}

# ---- copy ---------------------------------------------------------------------
if (-not (Test-Path $dl.Addons)) {
    if ($PSCmdlet.ShouldProcess($dl.Addons, 'Create addons folder')) { New-Item -ItemType Directory -Force -Path $dl.Addons | Out-Null }
}

if ($Exclusive -and (Test-Path $dl.Addons)) {
    $others = @(Get-ChildItem $dl.Addons -Filter '*.vpk' | Where-Object { ($paks | ForEach-Object Name) -notcontains $_.Name })
    if ($others.Count -gt 0) {
        $park = Join-Path (Get-ProjectRoot) ('parked\' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
        foreach ($o in $others) {
            if ($PSCmdlet.ShouldProcess($o.FullName, "Park in $park")) {
                New-Item -ItemType Directory -Force -Path $park | Out-Null
                Move-Item $o.FullName $park
            }
            Write-Output ("  parked  {0}" -f $o.Name)
        }
    }
}

$copied = 0; $same = 0
foreach ($p in $paks) {
    $dst = Join-Path $dl.Addons $p.Name
    if ((Test-Path $dst) -and ((Get-FileHash $dst).Hash -eq (Get-FileHash $p.FullName).Hash)) {
        Write-Output ("  same    {0}" -f $p.Name); $same++; continue
    }
    if ($PSCmdlet.ShouldProcess($dst, "Copy $($p.Name)")) { Copy-Item $p.FullName $dst -Force }
    Write-Output ("  install {0}  ({1:N0} bytes)" -f $p.Name, $p.Length); $copied++
}

$patched = $false
if (Test-Path $dl.GameInfo) { $patched = [bool](Select-String -Path $dl.GameInfo -Pattern '^\s*Game\s+citadel/addons' -Quiet) }
if (-not $patched) { Write-Output 'NOTE: gameinfo.gi has no addons search path yet. Run Patch-GameInfo.ps1 or the paks will not load.' }

Write-Result $true ("{0} installed, {1} already up to date, addons: {2}" -f $copied, $same, $dl.Addons)
exit 0
