<#
.SYNOPSIS
  Calibration test for the Blender -> FBX -> compiler route.
  Sends the Victor mod mesh (known good through the DMX route) through Blender unchanged and
  compares the compiled result with the DMX-route reference: bounds, centroid and colours must match.
  Extra arguments are passed through to lowpoly_hero.py, e.g. -ToolArgString '--data-scale 1 --fbx-up Z'
#>
param([string]$ToolArgString = '', [switch]$Quiet)
# One space-separated string, because `powershell.exe -File` does not pass arrays.
$ToolArgs = @($ToolArgString -split '\s+' | Where-Object { $_ })

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot '..\DeadlockCommon.psm1') -Force
$root = Get-ProjectRoot
$tools = Get-ToolPaths
$dl = Get-DeadlockPaths
$S = Join-Path $root 'scripts'
$out = Join-Path $root 'work\gen\victor_fbxtest'
$modGlb = Join-Path $root 'work\ref\victor\glb\models\heroes_wip\frank\frank.glb'
$modDmx = Join-Path $root 'work\ref\victor\decompiled\models\heroes_wip\frank\frank_runescape_body.dmx'
$stockVmdl = Join-Path $root ("cache\{0}\stock\decompiled\models\heroes_wip\frank\frank.vmdl" -f $dl.BuildId)
$refGlb = Join-Path $root 'work\diag\victor_dmx_reference.glb'

function Get-Report { param([string]$Glb)
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $j = & $tools.Python -I (Join-Path $S 'glb_info.py') $Glb --json 2>&1 | Out-String
    $ErrorActionPreference = $old
    return ($j | ConvertFrom-Json)
}
# A calibration build is its own candidate (name victor_calibration, test pak slot 01): it has its own
# build folder and never touches Victor's release, stage or check files. Returns the compiled model's glb.
function Build { param([string]$MeshFile, [string]$Label)
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $o = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $S 'Build-Hero.ps1') -Name victor_calibration -ModelPath models/heroes_wip/frank/frank -Pak 1 -Label $Label -Mesh "frank=$MeshFile" 2>&1
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    if ($code -ne 0) { $o | Select-Object -Last 6 | ForEach-Object { Write-Host "  $_" }; throw 'Build-Hero failed' }
    $line = $o | Where-Object { "$_" -match '^\s+build\s+:\s+.+$' } | Select-Object -Last 1
    if (-not $line) { throw 'Build-Hero did not report its build folder' }
    return (Join-Path (("$line" -replace '^\s+build\s+:\s+', '').Trim()) 'check\frank.glb')
}

if (-not (Test-Path $refGlb)) {
    $g = Build $modDmx 'dmx-reference'
    New-Item -ItemType Directory -Force -Path (Split-Path $refGlb) | Out-Null
    Copy-Item $g $refGlb -Force
}
$ref = (Get-Report $refGlb).meshes[0]

$old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
$bl = & $tools.Blender -b --factory-startup --python (Join-Path $S 'lowpoly_hero.py') -- --glb $modGlb --stock-vmdl $stockVmdl --out-dir $out --name victor --map 'frank=frank.body' --method keep @ToolArgs 2>&1
$ErrorActionPreference = $old
if (-not ($bl | Select-String -Pattern '^LOWPOLY PASS' -Quiet)) {
    $bl | Select-String -Pattern 'LOWPOLY|Error|Traceback|line \d+' | Select-Object -Last 8 | ForEach-Object { Write-Output "  $($_.Line)" }
    Write-Result $false 'lowpoly_hero.py failed'; exit 1
}
$chkGlb = Build (Join-Path $out 'victor_frank.fbx') 'fbx-route'
$got = (Get-Report $chkGlb).meshes[0]

$maxErr = 0.0
for ($i = 0; $i -lt 3; $i++) {
    foreach ($k in 'bounds_min', 'bounds_max', 'centroid') {
        $e = [math]::Abs($got.$k[$i] - $ref.$k[$i]); if ($e -gt $maxErr) { $maxErr = $e }
    }
}
$extRef = 0..2 | ForEach-Object { $ref.bounds_max[$_] - $ref.bounds_min[$_] }
$extGot = 0..2 | ForEach-Object { $got.bounds_max[$_] - $got.bounds_min[$_] }
$ratio = 0..2 | ForEach-Object { [math]::Round($extGot[$_] / $extRef[$_], 4) }
$lumErr = [math]::Abs($got.color.mean_luminance - $ref.color.mean_luminance)
if (-not $Quiet) {
    Write-Output ("  reference min {0} max {1} centroid {2}" -f ($ref.bounds_min -join ' '), ($ref.bounds_max -join ' '), ($ref.centroid -join ' '))
    Write-Output ("  fbx route min {0} max {1} centroid {2}" -f ($got.bounds_min -join ' '), ($got.bounds_max -join ' '), ($got.centroid -join ' '))
}
Write-Output ("  extent ratio x/y/z: {0}   max position error: {1:N4} m   colour luminance error: {2:N4}   unique colours {3}/{4}" -f ($ratio -join ' / '), $maxErr, $lumErr, $got.color.unique, $ref.color.unique)
# vertex splits differ slightly between the two routes, so the centroid may move by a few millimetres
$ok = ($maxErr -lt 0.02) -and ($lumErr -lt 0.01) -and ($got.color.unique -eq $ref.color.unique)
Write-Result $ok 'FBX route reproduces the DMX-route Victor'
if ($ok) { exit 0 } else { exit 1 }
