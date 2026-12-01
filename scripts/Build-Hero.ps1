<#
.SYNOPSIS
  Builds one low-poly model pak: stock model + new meshes -> compiled .vmdl_c -> pakNN_dir.vpk.

.DESCRIPTION
  Implements the compile recipe in CLAUDE.md end to end:
    1. decompile the current stock model (cached per game build) and export a stock glb
    2. make sure Deadlock's pbr shader files are in the CS2 tools addon
    3. copy material sources and the new mesh files into the content addon
    4. rehost_vmdl.py: point the stock .vmdl at the new meshes
    5. resourcecompiler
    6. checks: compile result, vertex colours present, triangle budget, bone count equals stock
    7. stage the .vmdl_c plus the compiled material files, pack, content-check the pak
  Nothing is installed into the game; use Install-Mods.ps1 for that.

.PARAMETER Name
  Short label used for folder names, e.g. victor.
.PARAMETER ModelPath
  Game-relative model path without extension, e.g. models/heroes_wip/frank/frank
.PARAMETER Mesh
  One or more 'stockMeshName=full path to mesh file (.dmx or .fbx)'. Stock meshes not named are dropped.
.PARAMETER Pak
  Pak number 1-99.
.PARAMETER MaterialContent
  'content-relative folder=source folder' pairs holding material sources (.vmat and images).
  Default: the shared RuneScape material from the Victor mod.
.PARAMETER MaterialShip
  'pak-relative folder=source folder' pairs holding compiled materials (.vmat_c/.vtex_c) to ship.
  Default: the Victor mod's original compiled RuneScape material.
.PARAMETER ExtraFile
  'pak-relative path=source file' pairs for already-compiled files shipped unchanged
  (.vmdl_c/.vmat_c/.vtex_c only), e.g. an ability model a mod replaced.
.PARAMETER ListStockMeshes
  Only decompile the stock model and print its mesh names, then exit.

.EXAMPLE
  .\Build-Hero.ps1 -Name victor -ModelPath models/heroes_wip/frank/frank -Pak 6 `
     -Mesh 'frank=C:\DeadlockModding\work\ref\victor\decompiled\models\heroes_wip\frank\frank_runescape_body.dmx'
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Name,
    [Parameter(Mandatory)][string]$ModelPath,
    [string[]]$Mesh = @(),
    [int]$Pak = 0,
    [string[]]$MaterialContent,
    [string[]]$MaterialShip,
    [string[]]$ExtraFile = @(),
    [int]$TriangleBudget = 2500,
    [string]$OutDir,
    [switch]$ListStockMeshes
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'DeadlockCommon.psm1') -Force

# `powershell.exe -File` passes 'a=1,b=2' as one string, so split list parameters on
# commas that are followed by another 'name=' pair.
function Expand-PairList {
    param([string[]]$Items)
    $out = @()
    foreach ($i in @($Items)) { if ($i) { $out += @($i -split ',(?=[^,=]+=)') } }
    return , $out
}
$Mesh = Expand-PairList $Mesh
$ExtraFile = Expand-PairList $ExtraFile
if ($MaterialContent) { $MaterialContent = Expand-PairList $MaterialContent }
if ($MaterialShip) { $MaterialShip = Expand-PairList $MaterialShip }

$root = Get-ProjectRoot
$dl = Get-DeadlockPaths
$cs = Get-Cs2Paths
$tools = Get-ToolPaths
if (-not $cs.HasTools) { Write-Result $false 'CS2 Workshop Tools (resourcecompiler.exe) not installed'; exit 1 }
if (-not (Test-Path $tools.S2V)) { Write-Result $false "Source 2 Viewer CLI missing: $($tools.S2V)"; exit 1 }

$ModelPath = ($ModelPath -replace '\\', '/') -replace '\.vmdl(_c)?$', ''
$modelDir = $ModelPath.Substring(0, $ModelPath.LastIndexOf('/'))
$modelLeaf = $ModelPath.Substring($ModelPath.LastIndexOf('/') + 1)
$winPath = $ModelPath -replace '/', '\'
$winDir = $modelDir -replace '/', '\'
if (-not $OutDir) { $OutDir = Join-Path $root 'out\release' }
$logDir = Join-Path $root 'work\logs'
New-Item -ItemType Directory -Force -Path $logDir, $OutDir | Out-Null

function Invoke-Native {
    param([string]$Exe, [string[]]$ArgList, [string]$LogFile)
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
        if ($LogFile) { & $Exe @ArgList *> $LogFile } else { & $Exe @ArgList 2>&1 | Out-Null }
        return $LASTEXITCODE
    } finally { $ErrorActionPreference = $old }
}
function Get-GlbReport {
    param([string]$Glb)
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try { $json = & $tools.Python -I (Join-Path $PSScriptRoot 'glb_info.py') $Glb --json 2>&1 | Out-String } finally { $ErrorActionPreference = $old }
    return ($json | ConvertFrom-Json)
}

# ---- 1. stock decompile + glb (cached per build) --------------------------------
$cache = Join-Path $root ("cache\{0}\stock" -f $dl.BuildId)
$stockVmdl = Join-Path $cache ("decompiled\{0}.vmdl" -f $winPath)
$stockGlb = Join-Path $cache ("glb\{0}.glb" -f $winPath)
if (-not (Test-Path $stockVmdl)) {
    New-Item -ItemType Directory -Force -Path (Join-Path $cache 'decompiled') | Out-Null
    [void](Invoke-Native $tools.S2V @('-i', $dl.MainPak, '-f', "$ModelPath.vmdl_c", '-d', '-o', (Join-Path $cache 'decompiled'), '-q') (Join-Path $logDir "decompile_$Name.log"))
}
if (-not (Test-Path $stockVmdl)) { Write-Result $false "stock model not found in the game: $ModelPath.vmdl_c"; exit 1 }
if (-not (Test-Path $stockGlb)) {
    New-Item -ItemType Directory -Force -Path (Join-Path $cache 'glb') | Out-Null
    [void](Invoke-Native $tools.S2V @('-i', $dl.MainPak, '-f', "$ModelPath.vmdl_c", '--gltf_export_format', 'glb', '-o', (Join-Path $cache 'glb'), '-q') (Join-Path $logDir "glb_$Name.log"))
}

$stockMeshes = @(Select-String -Path $stockVmdl -Pattern '_class = "RenderMeshFile"' -Context 0, 1 | ForEach-Object {
        if ($_.Context.PostContext[0] -match 'name = "([^"]+)"') { $Matches[1] } })
if ($ListStockMeshes) {
    Write-Output ("Stock meshes of {0}: {1}" -f $ModelPath, ($stockMeshes -join ', '))
    if (Test-Path $stockGlb) {
        $r = Get-GlbReport $stockGlb
        Write-Output ("Stock top level: {0} triangles, {1} vertices, {2} draw calls, {3} bones" -f $r.triangles, $r.vertices, @($r.meshes).Count, $r.bones)
    }
    exit 0
}
if ($Mesh.Count -eq 0) { Write-Result $false 'no -Mesh given'; exit 1 }
if ($Pak -lt 1 -or $Pak -gt 99) { Write-Result $false '-Pak must be 1..99'; exit 1 }

# ---- 2. Deadlock pbr shader files in the tools addon ------------------------------
$shCache = Join-Path $root ("cache\{0}\shaders" -f $dl.BuildId)
$shSrc = Join-Path $shCache 'shaders\vfx'
if (-not (Test-Path (Join-Path $shSrc 'pbr_pc_50_features.vcs'))) {
    New-Item -ItemType Directory -Force -Path $shCache | Out-Null
    [void](Invoke-Native $tools.S2V @('-i', (Join-Path $dl.Citadel 'shaders_pc_dir.vpk'), '-f', 'shaders/vfx/pbr_pc_', '-o', $shCache, '-q') (Join-Path $logDir 'shaders_extract.log'))
}
if (-not (Test-Path (Join-Path $shSrc 'pbr_pc_50_features.vcs'))) { Write-Result $false 'could not extract Deadlock pbr shader files'; exit 1 }
$shDst = Join-Path $cs.GameAddon 'shaders\vfx'
New-Item -ItemType Directory -Force -Path $shDst | Out-Null
foreach ($f in Get-ChildItem $shSrc -Filter 'pbr_pc_*') {
    $d = Join-Path $shDst $f.Name
    if (-not (Test-Path $d) -or ((Get-Item $d).Length -ne $f.Length)) { Copy-Item $f.FullName $d -Force }
}

# ---- 3. material sources + meshes into the content addon ----------------------------
if (-not $MaterialContent) { $MaterialContent = @('materials=' + (Join-Path $root 'work\ref\victor\decompiled\materials')) }
if (-not $MaterialShip) { $MaterialShip = @('materials=' + (Join-Path $root 'work\ref\victor\raw\materials')) }
foreach ($pair in $MaterialContent) {
    $rel, $src = $pair -split '=', 2
    if (-not (Test-Path $src)) { Write-Result $false "material source folder missing: $src"; exit 1 }
    $dst = Join-Path $cs.ContentAddon ($rel -replace '/', '\')
    foreach ($f in Get-ChildItem $src -Recurse -File | Where-Object { $_.Extension -in '.vmat', '.png', '.tga', '.exr', '.txt', '.json' }) {
        $t = Join-Path $dst $f.FullName.Substring($src.TrimEnd('\').Length + 1)
        New-Item -ItemType Directory -Force -Path (Split-Path $t) | Out-Null
        Copy-Item $f.FullName $t -Force
    }
}

$contentModelDir = Join-Path $cs.ContentAddon $winDir
New-Item -ItemType Directory -Force -Path (Join-Path $contentModelDir 'lowpoly') | Out-Null
$meshArgs = @()
foreach ($spec in $Mesh) {
    $mname, $mfile = $spec -split '=', 2
    if (-not (Test-Path $mfile)) { Write-Result $false "mesh file missing: $mfile"; exit 1 }
    if ($stockMeshes -notcontains $mname) { Write-Result $false ("'{0}' is not a stock mesh name. Stock has: {1}" -f $mname, ($stockMeshes -join ', ')); exit 1 }
    $ext = [IO.Path]::GetExtension($mfile)
    $leaf = "{0}_{1}{2}" -f $Name, $mname, $ext
    Copy-Item $mfile (Join-Path $contentModelDir "lowpoly\$leaf") -Force
    $meshArgs += @('--mesh', ("{0}={1}/lowpoly/{2}" -f $mname, $modelDir, $leaf))
}

# ---- 4. rehost ----------------------------------------------------------------------
$outVmdl = Join-Path $cs.ContentAddon "$winPath.vmdl"
$old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
$rh = & $tools.Python -I (Join-Path $PSScriptRoot 'rehost_vmdl.py') --stock $stockVmdl --out $outVmdl @meshArgs 2>&1
$rhCode = $LASTEXITCODE
$ErrorActionPreference = $old
$rh | ForEach-Object { Write-Output ("  rehost: {0}" -f $_) }
if ($rhCode -ne 0) { Write-Result $false 'rehost_vmdl.py failed'; exit 1 }

# ---- 4b. stock support files the .vmdl still references (animations, hulls, bind pose) ---
$decompRoot = Join-Path $cache 'decompiled'
$refs = @(Select-String -Path $outVmdl -Pattern '^\s*\w*file\w*\s*=\s*"([^"]+\.(dmx|fbx|vmdl_prefab|vsnap))"' | ForEach-Object { $_.Matches[0].Groups[1].Value } | Sort-Object -Unique)
$copiedSupport = 0; $missingSupport = @()
foreach ($r in $refs) {
    $relWin = $r -replace '/', '\'
    $dst = Join-Path $cs.ContentAddon $relWin
    $src = Join-Path $decompRoot $relWin
    if (Test-Path $src) {
        if (-not (Test-Path $dst) -or ((Get-Item $dst).Length -ne (Get-Item $src).Length)) {
            New-Item -ItemType Directory -Force -Path (Split-Path $dst) | Out-Null
            Copy-Item $src $dst -Force
            $copiedSupport++
        }
    } elseif (-not (Test-Path $dst)) { $missingSupport += $r }
}
Write-Output ("  support files: {0} referenced, {1} copied" -f $refs.Count, $copiedSupport)
if ($missingSupport.Count -gt 0) {
    $missingSupport | Select-Object -First 5 | ForEach-Object { Write-Output ("  missing: {0}" -f $_) }
    Write-Result $false ("{0} referenced source file(s) not found" -f $missingSupport.Count)
    exit 1
}

# ---- 5. compile ---------------------------------------------------------------------
$compiled = Join-Path $cs.GameAddon "$winPath.vmdl_c"
if (Test-Path $compiled) { Remove-Item $compiled -Force }
$log = Join-Path $logDir "compile_$Name.log"
[void](Invoke-Native $cs.ResourceCompiler @('-nop4', '-f', '-i', $outVmdl) $log)
$summary = Select-String -Path $log -Pattern '(\d+) compiled, (\d+) failed' | Select-Object -Last 1
$failed = -1
if ($summary) { $failed = [int]$summary.Matches[0].Groups[2].Value }
$errors = @(Select-String -Path $log -Pattern 'RESOURCE COMPILE ERROR|No valid vcs|\[FAIL\]' | ForEach-Object { $_.Line.Trim() } | Select-Object -Unique -First 8)
if ($failed -ne 0 -or $errors.Count -gt 0 -or -not (Test-Path $compiled)) {
    $errors | ForEach-Object { Write-Output ("  {0}" -f $_) }
    Write-Result $false "compile failed, see $log"
    exit 1
}

# ---- 6. checks ----------------------------------------------------------------------
$chk = Join-Path $root "work\check\$Name"
if (Test-Path $chk) { Remove-Item $chk -Recurse -Force }
New-Item -ItemType Directory -Force -Path $chk | Out-Null
$chkGlb = Join-Path $chk "$modelLeaf.glb"
[void](Invoke-Native $tools.S2V @('-i', $compiled, '--gltf_export_format', 'glb', '-o', $chkGlb, '--game', $dl.Citadel, '-q') (Join-Path $logDir "check_$Name.log"))
if (-not (Test-Path $chkGlb)) { Write-Result $false 'could not export the compiled model for checking'; exit 1 }
$rep = Get-GlbReport $chkGlb
$stockRep = $null
if (Test-Path $stockGlb) { $stockRep = Get-GlbReport $stockGlb }

$problems = @()
$noColor = @($rep.meshes | Where-Object { $_.attributes -notcontains 'COLOR_0' })
if ($noColor.Count -gt 0) { $problems += ("no vertex colours on: {0} (would render dark)" -f (($noColor | ForEach-Object { $_.mesh }) -join ', ')) }
if ($rep.triangles -gt $TriangleBudget) { $problems += ("{0} triangles exceeds the budget of {1}" -f $rep.triangles, $TriangleBudget) }
# The skeleton is the Bone nodes of the stock .vmdl. The stock glb can show more: Source 2 Viewer exports every
# cloth particle of a stock model as a "$cloth_..." bone, and our models carry no cloth.
$skeletonBones = @(Select-String -Path $stockVmdl -Pattern '_class = "Bone"').Count
if ($rep.bones -ne $skeletonBones -and -not ($stockRep -and $rep.bones -eq $stockRep.bones)) {
    $problems += ("bone count {0} differs from the stock skeleton's {1}" -f $rep.bones, $skeletonBones)
}

Write-Output ("  result : {0} triangles, {1} vertices, {2} draw call(s), {3} bones, {4:N0} bytes" -f $rep.triangles, $rep.vertices, @($rep.meshes).Count, $rep.bones, (Get-Item $compiled).Length)
if ($stockRep) {
    Write-Output ("  stock  : {0} triangles, {1} vertices, {2} draw call(s), {3} bones" -f $stockRep.triangles, $stockRep.vertices, @($stockRep.meshes).Count, $stockRep.bones)
}
if ($problems.Count -gt 0) {
    $problems | ForEach-Object { Write-Output ("  PROBLEM: {0}" -f $_) }
    Write-Result $false "$Name failed its checks; nothing packed"
    exit 1
}

# ---- 7. stage + pack ----------------------------------------------------------------
$stage = Join-Path $root ("stage\pak{0:D2}_{1}" -f $Pak, $Name)
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path (Join-Path $stage $winDir) | Out-Null
Copy-Item $compiled (Join-Path $stage "$winPath.vmdl_c")
foreach ($pair in $MaterialShip) {
    $rel, $src = $pair -split '=', 2
    if (-not (Test-Path $src)) { Write-Result $false "compiled material folder missing: $src"; exit 1 }
    $dst = Join-Path $stage ($rel -replace '/', '\')
    New-Item -ItemType Directory -Force -Path $dst | Out-Null
    Get-ChildItem $src -File | Where-Object { $_.Name -match '\.(vmat_c|vtex_c)$' } | ForEach-Object { Copy-Item $_.FullName $dst -Force }
}
# Already-compiled files shipped as-is: 'pak-relative path=source file' (model/material/texture only).
foreach ($pair in $ExtraFile) {
    $rel, $src = $pair -split '=', 2
    if (-not (Test-Path $src)) { Write-Result $false "extra file missing: $src"; exit 1 }
    if ($rel -notmatch '\.(vmdl_c|vmat_c|vtex_c)$') { Write-Result $false "extra file type not allowed: $rel"; exit 1 }
    $dst = Join-Path $stage ($rel -replace '/', '\')
    New-Item -ItemType Directory -Force -Path (Split-Path $dst) | Out-Null
    Copy-Item $src $dst -Force
}
$pakFile = Join-Path $OutDir ("pak{0:D2}_dir.vpk" -f $Pak)
if (Test-Path $pakFile) { Remove-Item $pakFile -Force }
[void](Invoke-Native $tools.S2V @('-i', $stage, '--vpk_create', $pakFile, '-q') (Join-Path $logDir "pack_$Name.log"))
if (-not (Test-Path $pakFile)) { Write-Result $false 'packing failed'; exit 1 }
$old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
$vl = & $tools.Python -I (Join-Path $PSScriptRoot 'vpk_list.py') $pakFile 2>&1
$vlCode = $LASTEXITCODE
$ErrorActionPreference = $old
if ($vlCode -ne 0) { $vl | Select-Object -Last 4 | ForEach-Object { Write-Output ("  {0}" -f $_) }; Write-Result $false 'pak content check failed'; exit 1 }

Write-Result $true ("{0} -> {1} ({2:N0} bytes)" -f $Name, $pakFile, (Get-Item $pakFile).Length)
exit 0
