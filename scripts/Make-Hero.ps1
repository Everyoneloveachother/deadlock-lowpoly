<#
.SYNOPSIS
  One command from a hero recipe to a candidate build with a comparison sheet.

    .\Make-Hero.ps1 -Hero warden -Label helmet

.DESCRIPTION
  Reads config\heroes\<Hero>.json and runs four stages:

    1. base    lowpoly_hero.py makes the plain generated body. Cached under cache\heroes\<hero>\base_<hash>\,
               where the hash covers the recipe's "generator" section, both generator scripts and the stock
               model files. It only reruns when one of those changes; editing a part never reruns it.
    2. parts   hero_parts.py adds the recipe's paint rules and named parts and exports the mesh files.
               Its report lists every part with a content hash and, against the previous candidate,
               exactly which parts changed.
    3. build   Build-Hero.ps1 compiles and packs a CANDIDATE in builds\<hero>\<id>\ (never the release).
    4. sheet   compare_sheet.py renders stock | current release | candidate from the same cameras into
               builds\<hero>\<id>\sheet\.

  Nothing is promoted or installed. -Probe prints the measured outline of lathe and box parts and stops
  after stage 2. -NoBuild stops after stage 2.

  -Base <hash> builds on that cached body (cache\heroes\<hero>\base_<hash>) whatever the generator scripts
  look like now. Use it when the generator is being changed for another hero and this hero must stay on the
  body its recipe was written against (the recipe's rules address that body by position).

.EXAMPLE
  .\Make-Hero.ps1 -Hero warden -Label helmet
  .\Make-Hero.ps1 -Hero warden -Probe
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Hero,
    [string]$Label = '',
    [string]$Views = '',
    [string]$Base = '',
    [switch]$Probe,
    [switch]$NoBuild,
    [switch]$NoSheet
)
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'DeadlockCommon.psm1') -Force
$root = Get-ProjectRoot
$dl = Get-DeadlockPaths
$tools = Get-ToolPaths
$started = Get-Date

$recipePath = Join-Path $root "config\heroes\$Hero.json"
if (-not (Test-Path $recipePath)) { Write-Result $false "no recipe: $recipePath"; exit 1 }
$recipe = Get-Content -LiteralPath $recipePath -Raw | ConvertFrom-Json
$model = $recipe.model
$rel = $model -replace '/', '\'
$leaf = $model.Substring($model.LastIndexOf('/') + 1)

function Invoke-Blender {
    param([string[]]$ArgList, [string]$LogFile, [string]$Pattern)
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $o = @(& $tools.Blender @ArgList 2>&1 | ForEach-Object { "$_" }) } finally { $ErrorActionPreference = $old }
    if ($LogFile) { [IO.File]::WriteAllLines($LogFile, $o) }
    return @($o | Where-Object { $_ -match $Pattern })
}

# ---- stock files for this game build (cached) -----------------------------------
$cache = Join-Path $root ("cache\{0}\stock" -f $dl.BuildId)
$glb = Join-Path $cache "glb_mat\$rel.glb"
$vmdl = Join-Path $cache "decompiled\$rel.vmdl"
$ErrorActionPreference = 'Continue'
if (-not (Test-Path $vmdl)) { & $tools.S2V -i $dl.MainPak -f "$model.vmdl_c" -d -o (Join-Path $cache 'decompiled') -q | Out-Null }
if (-not (Test-Path $glb)) { & $tools.S2V -i $dl.MainPak -f "$model.vmdl_c" -d --gltf_export_format glb --gltf_export_materials -o (Join-Path $cache 'glb_mat') -q | Out-Null }
$ErrorActionPreference = 'Stop'
if (-not (Test-Path $vmdl) -or -not (Test-Path $glb)) { Write-Result $false "stock files for $model could not be fetched"; exit 1 }

# ---- 1. base (cached by what it is made from) ------------------------------------
$gen = $recipe.generator
$sha = [Security.Cryptography.SHA256]::Create()
$key = ($gen | ConvertTo-Json -Depth 6 -Compress) + '|' + (Get-Sha256 (Join-Path $PSScriptRoot 'lowpoly_hero.py')) + '|' +
    (Get-Sha256 (Join-Path $PSScriptRoot 'lowpoly_loft.py')) + '|' + (Get-Sha256 $glb) + '|' + (Get-Sha256 $vmdl)
$baseHash = ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($key))) -replace '-', '').Substring(0, 12)
$baseDir = Join-Path $root "cache\heroes\$Hero\base_$baseHash"
$baseBlend = Join-Path $baseDir 'base.blend'
if ($Base) {
    $baseHash = ($Base -replace '^base_', '').ToUpper()
    $baseDir = Join-Path $root "cache\heroes\$Hero\base_$baseHash"
    $baseBlend = Join-Path $baseDir 'base.blend'
    if (-not (Test-Path $baseBlend)) { Write-Result $false "no cached body to pin: $baseDir"; exit 1 }
    Write-Output "  base   : pinned ($baseHash); the generator scripts were not consulted"
} elseif (Test-Path $baseBlend) {
    Write-Output "  base   : cached ($baseHash)"
} else {
    New-Item -ItemType Directory -Force -Path $baseDir | Out-Null
    $a = @('-b', '--factory-startup', '--python', (Join-Path $PSScriptRoot 'lowpoly_hero.py'), '--',
        '--glb', $glb, '--stock-vmdl', $vmdl, '--out-dir', $baseDir, '--name', $Hero, '--map', $gen.map,
        '--method', 'loft', '--preview', '--budget', $gen.budget, '--save-base', $baseBlend) + @($gen.args)
    $t = Get-Date
    $lines = Invoke-Blender $a (Join-Path $baseDir 'generator.log') '^LOWPOLY (PASS|FAIL|WARNING|mesh)|Traceback|Error'
    $lines | ForEach-Object { Write-Output "    $_" }
    if (-not (Test-Path $baseBlend) -or -not ($lines -match '^LOWPOLY PASS')) {
        Remove-Item $baseBlend -ErrorAction SilentlyContinue
        Write-Result $false "base generation failed; log: $baseDir\generator.log"; exit 1
    }
    Write-Output ("  base   : generated in {0:N0} s ({1}); previews in {2}" -f ((Get-Date) - $t).TotalSeconds, $baseHash, $baseDir)
}

# ---- 2. parts -------------------------------------------------------------------
$candRoot = Join-Path $root "work\candidates\$Hero"
$id = Get-Date -Format 'yyyyMMdd_HHmmss'
if ($Label) { $id += '_' + ($Label -replace '[^A-Za-z0-9\-]', '-') }
$cand = Join-Path $candRoot $id
New-Item -ItemType Directory -Force -Path $cand | Out-Null
$prevFile = Join-Path $candRoot 'latest.txt'
$a = @('-b', '--factory-startup', $baseBlend, '--python', (Join-Path $PSScriptRoot 'hero_parts.py'), '--',
    '--recipe', $recipePath, '--out-dir', $cand)
if (Test-Path $prevFile) {
    $prev = Join-Path $candRoot ((Get-Content -LiteralPath $prevFile -Raw).Trim() + '\parts_report.json')
    if (Test-Path $prev) { $a += @('--prev', $prev) }
}
if ($Probe) { $a += '--probe' }
$lines = Invoke-Blender $a (Join-Path $cand 'parts.log') '^PARTS|Traceback|Error|File "|^\s+\^'
$lines | ForEach-Object { Write-Output "    $_" }
if (-not ($lines -match '^PARTS PASS')) { Write-Result $false "parts stage failed; log: $cand\parts.log"; exit 1 }
Copy-Item -LiteralPath $recipePath (Join-Path $cand "$Hero.recipe.json")
if ($Probe -or $NoBuild) { Write-Result $true "parts only: $cand"; exit 0 }
$report = Get-Content -LiteralPath (Join-Path $cand 'parts_report.json') -Raw | ConvertFrom-Json

# ---- 3. build (candidate only) --------------------------------------------------
$pairs = @()
foreach ($p in $report.fbx.PSObject.Properties) { $pairs += ('{0}={1}' -f $p.Name, $p.Value) }
$b = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $PSScriptRoot 'Build-Hero.ps1'),
    '-Name', $Hero, '-ModelPath', $model, '-Pak', "$($recipe.pak)", '-Mesh', ($pairs -join ','),
    '-TriangleBudget', "$($recipe.triangle_budget)", '-Recipe', $recipePath,
    '-Inputs', ("parts_report={0},base={1}" -f (Join-Path $cand 'parts_report.json'), $baseBlend))
if ($Label) { $b += @('-Label', $Label) }
$ErrorActionPreference = 'Continue'
$o = @(& powershell.exe @b 2>&1 | ForEach-Object { "$_" })
$code = $LASTEXITCODE
$ErrorActionPreference = 'Stop'
$o | Where-Object { $_ -match 'PASS|FAIL|build  :|triangles|WARN' } | ForEach-Object { Write-Output "    $_" }
$buildLine = $o | Where-Object { $_ -match '^\s*build\s*:\s*(.+)$' } | Select-Object -First 1
if ($code -ne 0 -or -not $buildLine) { Write-Result $false 'build failed; the release is untouched'; exit 1 }
$build = ($buildLine -replace '^\s*build\s*:\s*', '').Trim()
[IO.File]::WriteAllText($prevFile, $id)      # only a candidate that built becomes "the previous one"
Copy-Item -LiteralPath (Join-Path $cand 'parts_report.json') (Join-Path $build 'parts_report.json')

# ---- 4. comparison sheet: stock | current release | candidate ---------------------
if (-not $NoSheet) {
    $sheet = Join-Path $build 'sheet'
    New-Item -ItemType Directory -Force -Path $sheet | Out-Null
    $cols = @('--col', ("stock={0}:texture" -f $glb))
    $relPak = Join-Path $root ("out\release\pak{0:D2}_dir.vpk" -f [int]$recipe.pak)
    if (Test-Path $relPak) {
        $relSha = (Get-Sha256 $relPak).Substring(0, 12)
        $relDir = Join-Path $root "cache\release_glb\$relSha"
        $relGlb = Join-Path $relDir "$rel.glb"
        if (-not (Test-Path $relGlb)) {
            New-Item -ItemType Directory -Force -Path $relDir | Out-Null
            $ErrorActionPreference = 'Continue'
            & $tools.S2V -i $relPak -f "$model.vmdl_c" -d --gltf_export_format glb -o $relDir -q | Out-Null
            $ErrorActionPreference = 'Stop'
        }
        if (Test-Path $relGlb) { $cols += @('--col', ("current={0}:vertex" -f $relGlb)) }
    }
    $cols += @('--col', ("candidate={0}:vertex" -f (Join-Path $build "check\$leaf.glb")))
    $a = @('-b', '--factory-startup', '--python', (Join-Path $PSScriptRoot 'compare_sheet.py'), '--',
        '--out', (Join-Path $sheet $Hero)) + $cols
    if ($Views) { $a += @('--views', $Views) }
    $lines = Invoke-Blender $a (Join-Path $build 'logs\sheet.log') '^SHEET|Traceback|Error'
    $lines | Where-Object { $_ -match 'column|done|FAIL|Traceback|Error' } | ForEach-Object { Write-Output "    $_" }
    if (-not ($lines -match '^SHEET done')) { Write-Result $false "sheet failed; log: $build\logs\sheet.log"; exit 1 }
    Write-Output "  sheet  : $sheet"
}
$secs = ((Get-Date) - $started).TotalSeconds
Write-Output ("  parts  : {0} triangles of {1}" -f $report.triangles, $report.budget)
Write-Output "  build  : $build"
Write-Result $true ("{0} candidate in {1:N0} s; not promoted, not installed" -f $Hero, $secs)
exit 0
