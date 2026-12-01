<#
.SYNOPSIS
  Moves paks out of Deadlock's addons folder into <project>\parked\<timestamp>\.
  Nothing is deleted. With no -Include, every .vpk in addons is parked.

.EXAMPLE
  .\Uninstall-Mods.ps1 -WhatIf
  .\Uninstall-Mods.ps1 -Include pak01
  .\Uninstall-Mods.ps1            # park everything; then Patch-GameInfo.ps1 -Disable for a full rollback
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param([string[]]$Include)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'DeadlockCommon.psm1') -Force

$dl = Get-DeadlockPaths
if (-not (Test-Path $dl.Addons)) { Write-Result $true 'addons folder does not exist; nothing to remove'; exit 0 }

$paks = @(Get-ChildItem $dl.Addons -Filter '*.vpk' | Sort-Object Name)
if ($Include) {
    $paks = @($paks | Where-Object { $n = $_.BaseName -replace '_dir$', ''; $Include -contains $n })
}
if ($paks.Count -eq 0) { Write-Result $true 'no matching paks in addons'; exit 0 }

if (Get-Process -Name 'deadlock', 'project8' -ErrorAction SilentlyContinue) {
    Write-Result $false 'Deadlock is running and has these files open. Close the game first.'
    exit 1
}

$park = Join-Path (Get-ProjectRoot) ('parked\' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
$n = 0
foreach ($p in $paks) {
    if ($PSCmdlet.ShouldProcess($p.FullName, "Move to $park")) {
        New-Item -ItemType Directory -Force -Path $park | Out-Null
        Move-Item $p.FullName $park
    }
    Write-Output ("  parked {0}" -f $p.Name); $n++
}
Write-Result $true ("{0} pak(s) moved to {1}" -f $n, $park)
exit 0
