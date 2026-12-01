<#
.SYNOPSIS
  Development helper: run lowpoly_hero.py --method loft on a stock hero and print its log lines.
  -Extra is one space-separated string of additional lowpoly_hero.py arguments.
#>
param(
    [Parameter(Mandatory)][string]$Name,
    [Parameter(Mandatory)][string]$ModelPath,      # e.g. models/heroes_staging/haze/haze
    [Parameter(Mandatory)][string]$Map,
    [Parameter(Mandatory)][string]$OutName,
    [string]$Budget = '',
    [string]$Extra = ''
)
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot '..\DeadlockCommon.psm1') -Force
$root = Get-ProjectRoot
$tools = Get-ToolPaths
$dl = Get-DeadlockPaths
$rel = $ModelPath -replace '/', '\'
$glb = Join-Path $root ("cache\{0}\stock\glb_mat\{1}.glb" -f $dl.BuildId, $rel)
$vmdl = Join-Path $root ("cache\{0}\stock\decompiled\{1}.vmdl" -f $dl.BuildId, $rel)
$out = Join-Path $root ("work\gen\{0}" -f $OutName)
# Stock files are cached per game build. After a game update fetch them again for the current build.
$cache = Join-Path $root ("cache\{0}\stock" -f $dl.BuildId)
$ErrorActionPreference = 'Continue'
if (-not (Test-Path $vmdl)) {
    Write-Output ("fetching stock {0}.vmdl for build {1}" -f $ModelPath, $dl.BuildId)
    & $tools.S2V -i $dl.MainPak -f "$ModelPath.vmdl_c" -d -o (Join-Path $cache 'decompiled') -q | Out-Null
}
if (-not (Test-Path $glb)) {
    Write-Output ("fetching stock {0}.glb with materials for build {1}" -f $ModelPath, $dl.BuildId)
    & $tools.S2V -i $dl.MainPak -f "$ModelPath.vmdl_c" -d --gltf_export_format glb --gltf_export_materials -o (Join-Path $cache 'glb_mat') -q | Out-Null
}
$ErrorActionPreference = 'Stop'
if (-not (Test-Path $vmdl) -or -not (Test-Path $glb)) { Write-Result $false "stock files for $ModelPath could not be fetched"; exit 1 }
$toolArgs = @('--glb', $glb, '--stock-vmdl', $vmdl, '--out-dir', $out, '--name', $Name, '--map', $Map, '--method', 'loft', '--preview')
if ($Budget) { $toolArgs += @('--budget', $Budget) }
$toolArgs += @($Extra -split '\s+' | Where-Object { $_ })
$ErrorActionPreference = 'Continue'
$o = & $tools.Blender -b --factory-startup --python (Join-Path $root 'scripts\lowpoly_hero.py') -- @toolArgs 2>&1
$o | Select-String -Pattern 'LOWPOLY|Error|Traceback|File "|^\s+\^|Exception' | ForEach-Object { $_.Line }
if ($o | Select-String -Pattern '^LOWPOLY PASS' -Quiet) { exit 0 } else { exit 1 }
