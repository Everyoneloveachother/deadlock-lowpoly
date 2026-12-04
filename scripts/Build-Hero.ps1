<#
.SYNOPSIS
  Builds one low-poly model pak as a CANDIDATE: stock model + new meshes -> compiled .vmdl_c -> pakNN_dir.vpk,
  all inside its own folder builds\<Name>\<build id>\. Nothing else is touched.

.DESCRIPTION
  Implements the compile recipe in CLAUDE.md end to end:
    1. decompile the current stock model (cached per game build) and export a stock glb
    2. make sure Deadlock's pbr shader files are in the CS2 tools addon
    3. copy material sources and the new mesh files into the content addon
    4. rehost_vmdl.py: point the stock .vmdl at the new meshes
    5. resourcecompiler
    6. checks: compile result, vertex colours present, triangle budget, bone count equals stock
    7. stage the .vmdl_c plus the compiled material files, pack, strict pak check (vpk_check.py)

  Isolation: steps 3-5 use the CS2 addon folders, which are shared by every build of the same hero, so they
  run under one lock and the compiled model is copied into the build folder before the lock is released.
  Stage, check export, logs, pak and manifest.json live only in the build folder. out\release and the game
  are never written: use Promote-Build.ps1 to make a build the release, Install-Mods.ps1 to install.
  A failed build leaves a manifest with "result": "failed" and no pak.

.PARAMETER Name
  Short label used for folder names, e.g. victor.
.PARAMETER ModelPath
  Game-relative model path without extension, e.g. models/heroes_wip/frank/frank
.PARAMETER Mesh
  One or more 'stockMeshName=full path to mesh file (.dmx or .fbx)'. Stock meshes not named are dropped.
.PARAMETER Pak
  Pak number 1-99.
.PARAMETER Label
  Free text added to the build id, e.g. 'helmet' or 'calibration'.
.PARAMETER MaterialContent
  'content-relative folder=source folder' pairs holding material sources (.vmat and images).
  Default: the shared RuneScape material from the Victor mod.
.PARAMETER MaterialShip
  'pak-relative folder=source folder' pairs holding compiled materials (.vmat_c/.vtex_c) to ship.
  Default: the Victor mod's original compiled RuneScape material.
.PARAMETER ExtraFile
  'pak-relative path=source file' pairs for already-compiled files shipped unchanged
  (.vmdl_c/.vmat_c/.vtex_c only), e.g. an ability model a mod replaced.
.PARAMETER Recipe
  Path of the hero recipe this build came from (recorded in the manifest with its hash).
.PARAMETER Inputs
  Extra 'name=file' pairs recorded in the manifest with their hashes (generator report, part files).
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
    [string]$Label = '',
    [string[]]$MaterialContent,
    [string[]]$MaterialShip,
    [string[]]$ExtraFile = @(),
    [int]$TriangleBudget = 2500,
    [string]$Recipe = '',
    [string[]]$Inputs = @(),
    [string]$BuildRoot,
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
$Inputs = Expand-PairList $Inputs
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
$cacheLog = Join-Path $root 'work\logs'
New-Item -ItemType Directory -Force -Path $cacheLog | Out-Null
if (-not (Test-Path $stockVmdl)) {
    New-Item -ItemType Directory -Force -Path (Join-Path $cache 'decompiled') | Out-Null
    [void](Invoke-Native $tools.S2V @('-i', $dl.MainPak, '-f', "$ModelPath.vmdl_c", '-d', '-o', (Join-Path $cache 'decompiled'), '-q') (Join-Path $cacheLog "decompile_$Name.log"))
}
if (-not (Test-Path $stockVmdl)) { Write-Result $false "stock model not found in the game: $ModelPath.vmdl_c"; exit 1 }
if (-not (Test-Path $stockGlb)) {
    New-Item -ItemType Directory -Force -Path (Join-Path $cache 'glb') | Out-Null
    [void](Invoke-Native $tools.S2V @('-i', $dl.MainPak, '-f', "$ModelPath.vmdl_c", '--gltf_export_format', 'glb', '-o', (Join-Path $cache 'glb'), '-q') (Join-Path $cacheLog "glb_$Name.log"))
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

# ---- the build's own folder -------------------------------------------------------
if (-not $BuildRoot) { $BuildRoot = Join-Path $root 'builds' }
$buildId = Get-Date -Format 'yyyyMMdd_HHmmss'
if ($Label) { $buildId += '_' + ($Label -replace '[^A-Za-z0-9\-]', '-') }
$build = Join-Path $BuildRoot (Join-Path $Name $buildId)
$n = 1
while (Test-Path $build) { $n++; $build = Join-Path $BuildRoot (Join-Path $Name ("{0}_{1}" -f $buildId, $n)) }
$logDir = Join-Path $build 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$started = Get-Date

$stockCrc = (Get-StockCrc -Path "$ModelPath.vmdl_c")["$ModelPath.vmdl_c"]
$manifest = [ordered]@{
    name       = $Name
    build_id   = (Split-Path -Leaf $build)
    label      = $Label
    result     = 'running'
    started    = $started.ToString('s')
    pak        = $Pak
    model      = "$ModelPath.vmdl_c"
    game_build = $dl.BuildId
    stock_crc  = $stockCrc
    pipeline   = (Get-PipelineVersion)
    recipe     = $null
    inputs     = [ordered]@{ meshes = @(); extra_files = @(); other = @(); materials_ship = @() }
    checks     = [ordered]@{}
    outputs    = [ordered]@{}
    problems   = @()
}
if ($Recipe) { $manifest.recipe = [ordered]@{ path = $Recipe; sha256 = (Get-Sha256 $Recipe) } }
function Save-Manifest {
    [IO.File]::WriteAllText((Join-Path $build 'manifest.json'), ($manifest | ConvertTo-Json -Depth 10), (New-Object Text.UTF8Encoding($false)))
}
function Stop-Build {
    param([string]$Message, [string[]]$Detail = @())
    $manifest.result = 'failed'
    $manifest.problems = @($Message) + @($Detail)
    $manifest.finished = (Get-Date).ToString('s')
    Save-Manifest
    $Detail | ForEach-Object { Write-Output ("  {0}" -f $_) }
    Write-Result $false ("{0} ({1}); nothing packed, release untouched" -f $Message, $build)
    exit 1
}
Save-Manifest

foreach ($pair in $Inputs) {
    $k, $f = $pair -split '=', 2
    if (Test-Path -LiteralPath $f) { $manifest.inputs.other += [ordered]@{ name = $k; path = $f; sha256 = (Get-Sha256 $f) } }
}

$compiledPrivate = Join-Path $build "compiled\$modelLeaf.vmdl_c"
New-Item -ItemType Directory -Force -Path (Split-Path $compiledPrivate) | Out-Null

$lock = Enter-BuildLock
try {
    # ---- 2. Deadlock pbr shader files in the tools addon ------------------------------
    $shCache = Join-Path $root ("cache\{0}\shaders" -f $dl.BuildId)
    $shSrc = Join-Path $shCache 'shaders\vfx'
    if (-not (Test-Path (Join-Path $shSrc 'pbr_pc_50_features.vcs'))) {
        New-Item -ItemType Directory -Force -Path $shCache | Out-Null
        [void](Invoke-Native $tools.S2V @('-i', (Join-Path $dl.Citadel 'shaders_pc_dir.vpk'), '-f', 'shaders/vfx/pbr_pc_', '-o', $shCache, '-q') (Join-Path $logDir 'shaders_extract.log'))
    }
    if (-not (Test-Path (Join-Path $shSrc 'pbr_pc_50_features.vcs'))) { Stop-Build 'could not extract Deadlock pbr shader files' }
    $shDst = Join-Path $cs.GameAddon 'shaders\vfx'
    foreach ($f in Get-ChildItem $shSrc -Filter 'pbr_pc_*') { [void](Copy-IfChanged $f.FullName (Join-Path $shDst $f.Name)) }

    # ---- 3. material sources + meshes into the content addon ----------------------------
    if (-not $MaterialContent) { $MaterialContent = @('materials=' + (Join-Path $root 'work\ref\victor\decompiled\materials')) }
    if (-not $MaterialShip) { $MaterialShip = @('materials=' + (Join-Path $root 'work\ref\victor\raw\materials')) }
    foreach ($pair in $MaterialContent) {
        $rel, $src = $pair -split '=', 2
        if (-not (Test-Path $src)) { Stop-Build "material source folder missing: $src" }
        $dst = Join-Path $cs.ContentAddon ($rel -replace '/', '\')
        foreach ($f in Get-ChildItem $src -Recurse -File | Where-Object { $_.Extension -in '.vmat', '.png', '.tga', '.exr', '.txt', '.json' }) {
            [void](Copy-IfChanged $f.FullName (Join-Path $dst $f.FullName.Substring($src.TrimEnd('\').Length + 1)))
        }
    }

    $contentModelDir = Join-Path $cs.ContentAddon $winDir
    New-Item -ItemType Directory -Force -Path (Join-Path $contentModelDir 'lowpoly') | Out-Null
    $meshArgs = @()
    foreach ($spec in $Mesh) {
        $mname, $mfile = $spec -split '=', 2
        if (-not (Test-Path $mfile)) { Stop-Build "mesh file missing: $mfile" }
        if ($stockMeshes -notcontains $mname) { Stop-Build ("'{0}' is not a stock mesh name. Stock has: {1}" -f $mname, ($stockMeshes -join ', ')) }
        $ext = [IO.Path]::GetExtension($mfile)
        $leaf = "{0}_{1}{2}" -f $Name, $mname, $ext
        Copy-Item $mfile (Join-Path $contentModelDir "lowpoly\$leaf") -Force
        $meshArgs += @('--mesh', ("{0}={1}/lowpoly/{2}" -f $mname, $modelDir, $leaf))
        $manifest.inputs.meshes += [ordered]@{ stock_mesh = $mname; path = (Resolve-Path $mfile).Path; sha256 = (Get-Sha256 $mfile); bytes = (Get-Item $mfile).Length }
    }

    # ---- 4. rehost ----------------------------------------------------------------------
    $outVmdl = Join-Path $cs.ContentAddon "$winPath.vmdl"
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $rh = & $tools.Python -I (Join-Path $PSScriptRoot 'rehost_vmdl.py') --stock $stockVmdl --out $outVmdl @meshArgs 2>&1
    $rhCode = $LASTEXITCODE
    $ErrorActionPreference = $old
    $rh | ForEach-Object { "$_" } | Set-Content (Join-Path $logDir 'rehost.log')
    $rh | ForEach-Object { Write-Output ("  rehost: {0}" -f $_) }
    if ($rhCode -ne 0) { Stop-Build 'rehost_vmdl.py failed' }
    Copy-Item $outVmdl (Join-Path $build "$modelLeaf.vmdl") -Force

    # ---- 4b. stock support files the .vmdl still references (animations, hulls, bind pose) ---
    $decompRoot = Join-Path $cache 'decompiled'
    $refs = @(Select-String -Path $outVmdl -Pattern '^\s*\w*file\w*\s*=\s*"([^"]+\.(dmx|fbx|vmdl_prefab|vsnap))"' | ForEach-Object { $_.Matches[0].Groups[1].Value } | Sort-Object -Unique)
    $copiedSupport = 0; $missingSupport = @()
    foreach ($r in $refs) {
        $relWin = $r -replace '/', '\'
        $dst = Join-Path $cs.ContentAddon $relWin
        $src = Join-Path $decompRoot $relWin
        if (Test-Path $src) { if (Copy-IfChanged $src $dst) { $copiedSupport++ } }
        elseif (-not (Test-Path $dst)) { $missingSupport += $r }
    }
    Write-Output ("  support files: {0} referenced, {1} copied" -f $refs.Count, $copiedSupport)
    if ($missingSupport.Count -gt 0) {
        Stop-Build ("{0} referenced source file(s) not found" -f $missingSupport.Count) @($missingSupport | Select-Object -First 5 | ForEach-Object { "missing: $_" })
    }

    # ---- 5. compile ---------------------------------------------------------------------
    $compiled = Join-Path $cs.GameAddon "$winPath.vmdl_c"
    if (Test-Path $compiled) { Remove-Item $compiled -Force }
    $log = Join-Path $logDir 'compile.log'
    [void](Invoke-Native $cs.ResourceCompiler @('-nop4', '-f', '-i', $outVmdl) $log)
    $summary = Select-String -Path $log -Pattern '(\d+) compiled, (\d+) failed' | Select-Object -Last 1
    $failed = -1
    if ($summary) { $failed = [int]$summary.Matches[0].Groups[2].Value }
    $errors = @(Select-String -Path $log -Pattern 'RESOURCE COMPILE ERROR|No valid vcs|\[FAIL\]' | ForEach-Object { $_.Line.Trim() } | Select-Object -Unique -First 8)
    if ($failed -ne 0 -or $errors.Count -gt 0 -or -not (Test-Path $compiled)) { Stop-Build "compile failed, see $log" $errors }
    # from here on the build works on its own copy; the shared folders are free for the next build
    Copy-Item $compiled $compiledPrivate -Force
} finally { Exit-BuildLock $lock }

# ---- 6. checks ----------------------------------------------------------------------
$chk = Join-Path $build 'check'
New-Item -ItemType Directory -Force -Path $chk | Out-Null
$chkGlb = Join-Path $chk "$modelLeaf.glb"
[void](Invoke-Native $tools.S2V @('-i', $compiledPrivate, '--gltf_export_format', 'glb', '-o', $chkGlb, '--game', $dl.Citadel, '-q') (Join-Path $logDir 'check_export.log'))
if (-not (Test-Path $chkGlb)) { Stop-Build 'could not export the compiled model for checking' }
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
$manifest.checks = [ordered]@{
    triangles = $rep.triangles; vertices = $rep.vertices; draw_calls = @($rep.meshes).Count; bones = $rep.bones
    triangle_budget = $TriangleBudget; stock_skeleton_bones = $skeletonBones
    vertex_colours = ($noColor.Count -eq 0)
}
if ($stockRep) { $manifest.checks.stock = [ordered]@{ triangles = $stockRep.triangles; vertices = $stockRep.vertices; draw_calls = @($stockRep.meshes).Count } }

Write-Output ("  result : {0} triangles, {1} vertices, {2} draw call(s), {3} bones, {4:N0} bytes" -f $rep.triangles, $rep.vertices, @($rep.meshes).Count, $rep.bones, (Get-Item $compiledPrivate).Length)
if ($stockRep) {
    Write-Output ("  stock  : {0} triangles, {1} vertices, {2} draw call(s), {3} bones" -f $stockRep.triangles, $stockRep.vertices, @($stockRep.meshes).Count, $stockRep.bones)
}
if ($problems.Count -gt 0) { Stop-Build "$Name failed its checks" @($problems | ForEach-Object { "PROBLEM: $_" }) }

# ---- 7. stage + pack ----------------------------------------------------------------
$stage = Join-Path $build 'stage'
New-Item -ItemType Directory -Force -Path (Join-Path $stage $winDir) | Out-Null
Copy-Item $compiledPrivate (Join-Path $stage "$winPath.vmdl_c")
foreach ($pair in $MaterialShip) {
    $rel, $src = $pair -split '=', 2
    if (-not (Test-Path $src)) { Stop-Build "compiled material folder missing: $src" }
    $dst = Join-Path $stage ($rel -replace '/', '\')
    New-Item -ItemType Directory -Force -Path $dst | Out-Null
    Get-ChildItem $src -File | Where-Object { $_.Name -match '\.(vmat_c|vtex_c)$' } | ForEach-Object {
        Copy-Item $_.FullName $dst -Force
        $manifest.inputs.materials_ship += [ordered]@{ path = ("{0}/{1}" -f $rel, $_.Name); sha256 = (Get-Sha256 $_.FullName) }
    }
}
# Already-compiled files shipped as-is: 'pak-relative path=source file' (model/material/texture only).
foreach ($pair in $ExtraFile) {
    $rel, $src = $pair -split '=', 2
    if (-not (Test-Path $src)) { Stop-Build "extra file missing: $src" }
    if ($rel -notmatch '\.(vmdl_c|vmat_c|vtex_c)$') { Stop-Build "extra file type not allowed: $rel" }
    $dst = Join-Path $stage ($rel -replace '/', '\')
    New-Item -ItemType Directory -Force -Path (Split-Path $dst) | Out-Null
    Copy-Item $src $dst -Force
    $manifest.inputs.extra_files += [ordered]@{ path = $rel; source = $src; sha256 = (Get-Sha256 $src) }
}
# Pack under a temporary name; the pak only gets its real name after the strict check passed.
$pakFile = Join-Path $build ("pak{0:D2}_dir.vpk" -f $Pak)
$pakTmp = Join-Path $build ("unchecked_{0:D2}_dir.vpk" -f $Pak)
[void](Invoke-Native $tools.S2V @('-i', $stage, '--vpk_create', $pakTmp, '-q') (Join-Path $logDir 'pack.log'))
if (-not (Test-Path $pakTmp)) { Stop-Build 'packing failed' }
$t = Test-Pak -Path $pakTmp
$t.Lines | Set-Content (Join-Path $logDir 'pak_check.log')
if (-not $t.Ok) {
    Remove-Item $pakTmp -Force
    Stop-Build 'pak content check failed' @($t.Lines | Select-Object -Last 8)
}
Move-Item $pakTmp $pakFile

$manifest.outputs = [ordered]@{
    pak          = (Split-Path -Leaf $pakFile)
    pak_sha256   = (Get-Sha256 $pakFile)
    pak_bytes    = (Get-Item $pakFile).Length
    vmdl_c_sha256 = (Get-Sha256 $compiledPrivate)
    vmdl_c_bytes = (Get-Item $compiledPrivate).Length
    check_glb    = "check\$modelLeaf.glb"
}
$manifest.result = 'built'
$manifest.finished = (Get-Date).ToString('s')
$manifest.seconds = [int]((Get-Date) - $started).TotalSeconds
Save-Manifest
[IO.File]::WriteAllText((Join-Path (Split-Path -Parent $build) 'latest.txt'), (Split-Path -Leaf $build))

Write-Output ("  build  : {0}" -f $build)
Write-Result $true ("{0} candidate -> {1} ({2:N0} bytes, sha256 {3})" -f $Name, $pakFile, (Get-Item $pakFile).Length, $manifest.outputs.pak_sha256.Substring(0, 12))
exit 0
