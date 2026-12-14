# Shared helpers for the Deadlock low-poly project. Windows PowerShell 5.1 compatible.

Set-StrictMode -Version 2

$script:ProjectRoot = Split-Path -Parent $PSScriptRoot
$script:DeadlockAppId = '1422450'
$script:Cs2AppId = '730'

function Get-ProjectRoot { return $script:ProjectRoot }

function Get-SteamRoot {
    $p = $null
    try { $p = (Get-ItemProperty -Path 'HKCU:\Software\Valve\Steam' -Name SteamPath -ErrorAction Stop).SteamPath } catch { }
    if (-not $p) { $p = 'C:\Program Files (x86)\Steam' }
    return ($p -replace '/', '\')
}

function Get-SteamLibraries {
    $root = Get-SteamRoot
    $libs = New-Object System.Collections.Generic.List[string]
    $libs.Add($root)
    $vdf = Join-Path $root 'steamapps\libraryfolders.vdf'
    if (Test-Path $vdf) {
        foreach ($line in Get-Content $vdf) {
            if ($line -match '^\s*"path"\s+"(.+)"\s*$') {
                $path = $Matches[1] -replace '\\\\', '\'
                if (-not ($libs -contains $path)) { $libs.Add($path) }
            }
        }
    }
    return $libs
}

function Find-SteamApp {
    param([Parameter(Mandatory)][string]$AppId)
    foreach ($lib in Get-SteamLibraries) {
        $manifest = Join-Path $lib ("steamapps\appmanifest_{0}.acf" -f $AppId)
        if (Test-Path $manifest) {
            $text = Get-Content $manifest
            $dir = $null; $build = $null
            foreach ($l in $text) {
                if ($l -match '^\s*"installdir"\s+"(.+)"') { $dir = $Matches[1] }
                if ($l -match '^\s*"buildid"\s+"(\d+)"') { $build = $Matches[1] }
            }
            if ($dir) {
                return [pscustomobject]@{
                    AppId    = $AppId
                    Library  = $lib
                    Manifest = $manifest
                    Root     = Join-Path $lib ("steamapps\common\{0}" -f $dir)
                    BuildId  = $build
                }
            }
        }
    }
    return $null
}

function Get-DeadlockPaths {
    $app = Find-SteamApp -AppId $script:DeadlockAppId
    if (-not $app) { throw 'Deadlock (app 1422450) is not installed in any Steam library.' }
    $citadel = Join-Path $app.Root 'game\citadel'
    $userCfg = $null
    $ud = Join-Path (Get-SteamRoot) 'userdata'
    if (Test-Path $ud) {
        $cands = @(Get-ChildItem $ud -Directory | ForEach-Object { Join-Path $_.FullName '1422450\local\cfg' } | Where-Object { Test-Path $_ })
        if ($cands.Count -gt 0) {
            $userCfg = ($cands | Sort-Object { (Get-Item $_).LastWriteTime } -Descending | Select-Object -First 1)
        }
    }
    return [pscustomobject]@{
        Root     = $app.Root
        BuildId  = $app.BuildId
        Citadel  = $citadel
        GameInfo = Join-Path $citadel 'gameinfo.gi'
        Addons   = Join-Path $citadel 'addons'
        MainPak  = Join-Path $citadel 'pak01_dir.vpk'
        UserCfg  = $userCfg
    }
}

function Get-Cs2Paths {
    $app = Find-SteamApp -AppId $script:Cs2AppId
    if (-not $app) { throw 'Counter-Strike 2 (app 730) is not installed.' }
    $rc = Join-Path $app.Root 'game\bin\win64\resourcecompiler.exe'
    return [pscustomobject]@{
        Root             = $app.Root
        ResourceCompiler = $rc
        HasTools         = (Test-Path $rc)
        ContentAddon     = Join-Path $app.Root 'content\csgo_addons\deadlock_lowpoly'
        GameAddon        = Join-Path $app.Root 'game\csgo_addons\deadlock_lowpoly'
    }
}

function Get-ToolPaths {
    $root = Get-ProjectRoot
    $blender = 'C:\Program Files\Blender Foundation\Blender 5.2\blender.exe'
    $portable = Get-ChildItem (Join-Path $root 'tools') -Filter blender.exe -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($portable) { $blender = $portable.FullName }
    $py = Join-Path (Split-Path $blender) '5.2\python\bin\python.exe'
    if (-not (Test-Path $py)) {
        $cand = Get-ChildItem (Split-Path $blender) -Filter python.exe -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($cand) { $py = $cand.FullName }
    }
    # Test hook (tests\Test-Safety.ps1): point at a missing file to act like the laptop, which has no Python.
    if ($env:DLP_PYTHON) { $py = $env:DLP_PYTHON }
    return [pscustomobject]@{
        S2V     = Join-Path $root 'tools\s2v\Source2Viewer-CLI.exe'
        Blender = $blender
        Python  = $py
    }
}

function Write-Result {
    param([Parameter(Mandatory)][bool]$Pass, [Parameter(Mandatory)][string]$Message)
    if ($Pass) { Write-Output ("PASS: {0}" -f $Message) } else { Write-Output ("FAIL: {0}" -f $Message) }
}

function Get-TextSha256 {
    param([Parameter(Mandatory)][AllowEmptyString()][string]$Text)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($Text)
        return ([BitConverter]::ToString($sha.ComputeHash($bytes)) -replace '-', '')
    } finally { $sha.Dispose() }
}

# Returns the [start,end] line indexes (inclusive, end = closing brace line) of a
# KeyValues section named $Name, searching $Lines from $From. $null if absent.
function Find-KvSection {
    param(
        [Parameter(Mandatory)][AllowEmptyCollection()][AllowEmptyString()][string[]]$Lines,
        [Parameter(Mandatory)][string]$Name,
        [int]$From = 0
    )
    $pattern = '^\s*"?' + [regex]::Escape($Name) + '"?\s*(//.*)?$'
    for ($i = $From; $i -lt $Lines.Count; $i++) {
        if ($Lines[$i] -notmatch $pattern) { continue }
        # next non-blank, non-comment line must open a brace
        $j = $i + 1
        while ($j -lt $Lines.Count -and ($Lines[$j] -match '^\s*(//.*)?$')) { $j++ }
        if ($j -ge $Lines.Count -or ($Lines[$j] -notmatch '^\s*\{')) { continue }
        $depth = 0
        for ($k = $j; $k -lt $Lines.Count; $k++) {
            $code = $Lines[$k] -replace '//.*$', ''
            $code = $code -replace '"[^"]*"', '""'
            $depth += ([regex]::Matches($code, '\{')).Count
            $depth -= ([regex]::Matches($code, '\}')).Count
            if ($depth -eq 0) { return @($i, $k) }
        }
        return $null
    }
    return $null
}

# ---- hashes, safe copies -------------------------------------------------------------------
function Get-Sha256 {
    param([Parameter(Mandatory)][string]$Path)
    # .NET directly, not Get-FileHash: Get-FileHash returns nothing when the calling script runs with
    # -WhatIf, which made every dry run (Promote-Build, Install-Mods) fail on its first hash.
    $full = (Resolve-Path -LiteralPath $Path).ProviderPath
    $algo = [Security.Cryptography.SHA256]::Create()
    $fs = [IO.File]::OpenRead($full)
    try { return ([BitConverter]::ToString($algo.ComputeHash($fs)) -replace '-', '') }
    finally { $fs.Dispose(); $algo.Dispose() }
}

# Copies only when the bytes differ. Size alone is not enough: a game update can change a file
# without changing its length.
function Copy-IfChanged {
    param([Parameter(Mandatory)][string]$Source, [Parameter(Mandatory)][string]$Destination)
    if ((Test-Path -LiteralPath $Destination) -and
        ((Get-Item -LiteralPath $Destination).Length -eq (Get-Item -LiteralPath $Source).Length) -and
        ((Get-Sha256 $Destination) -eq (Get-Sha256 $Source))) { return $false }
    $dir = Split-Path -Parent $Destination
    if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    Copy-Item -LiteralPath $Source -Destination $Destination -Force
    return $true
}

# Replaces $Destination with $Source in one step: the old file stays whole until the new one is complete.
function Copy-Atomic {
    param([Parameter(Mandatory)][string]$Source, [Parameter(Mandatory)][string]$Destination)
    $dir = Split-Path -Parent $Destination
    if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    $tmp = "$Destination.incoming"
    Copy-Item -LiteralPath $Source -Destination $tmp -Force
    if ((Get-Sha256 $tmp) -ne (Get-Sha256 $Source)) { Remove-Item -LiteralPath $tmp -Force; throw "copy of $Source did not verify" }
    # A pak the running game has open cannot be replaced. Leave nothing behind in that case.
    try {
        Move-Item -LiteralPath $tmp -Destination $Destination -Force -ErrorAction Stop
    } catch {
        Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
        throw "could not replace $Destination (is it in use? close the game and run again): $($_.Exception.Message)"
    }
}

# ---- python ---------------------------------------------------------------------------------
# Runs one of our scripts under Blender's Python in isolated mode. Returns @{ Code; Lines }.
function Invoke-ProjectPython {
    param([Parameter(Mandatory)][string]$Script, [string[]]$ArgList = @())
    $tools = Get-ToolPaths
    if (-not (Test-Path -LiteralPath $tools.Python)) { throw "Python not found: $($tools.Python)" }
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
        $lines = @(& $tools.Python -I (Join-Path $PSScriptRoot $Script) @ArgList 2>&1 | ForEach-Object { "$_" })
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $old }
    return [pscustomobject]@{ Code = $code; Lines = $lines }
}

# ---- stock index ----------------------------------------------------------------------------
# Every path in the stock game with its CRC, cached under the hash of the game's pak directory file,
# so a game update can never be mistaken for the build it replaced.
function Get-StockIndexPath {
    $dl = Get-DeadlockPaths
    $key = (Get-Sha256 $dl.MainPak).Substring(0, 16)
    $dir = Join-Path (Get-ProjectRoot) 'cache\stock_index'
    $idx = Join-Path $dir "$key.json"
    if (-not (Test-Path -LiteralPath $idx)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
        $paks = @($dl.MainPak)
        $core = Join-Path $dl.Root 'game\core\pak01_dir.vpk'
        if (Test-Path -LiteralPath $core) { $paks += $core }
        $r = Invoke-ProjectPython 'vpk_check.py' (@('--build-stock-index', $idx) + $paks)
        if ($r.Code -ne 0) { throw ("could not index the stock game: " + ($r.Lines -join ' ')) }
    }
    return $idx
}

# CRC (8 hex digits) of stock files by game-relative path; '' when the stock game has no such file.
function Get-StockCrc {
    param([Parameter(Mandatory)][string[]]$Path)
    $r = Invoke-ProjectPython 'vpk_check.py' (@('--stock-index', (Get-StockIndexPath), '--lookup') + $Path)
    if ($r.Code -ne 0) { throw ("stock lookup failed: " + ($r.Lines -join ' ')) }
    $out = @{}
    foreach ($l in $r.Lines) { $p, $c = $l -split "`t", 2; if ($p) { $out[$p] = $c } }
    return $out
}

# Strict pak check (vpk_check.py). Returns @{ Ok; Lines }.
function Test-Pak {
    param([Parameter(Mandatory)][string[]]$Path)
    $r = Invoke-ProjectPython 'vpk_check.py' (@($Path) + @('--stock-index', (Get-StockIndexPath)))
    return [pscustomobject]@{ Ok = ($r.Code -eq 0); Lines = $r.Lines }
}

# ---- one writer at a time for the shared compiler folders -----------------------------------
# resourcecompiler always writes game\csgo_addons\deadlock_lowpoly\<model path>.vmdl_c, so two builds
# of one hero cannot overlap. A build holds this lock while it uses the addon folders and takes its
# own copy of the result before releasing it.
function Enter-BuildLock {
    param([int]$TimeoutSeconds = 900)
    $m = New-Object System.Threading.Mutex($false, 'Global\DeadlockLowpolyBuild')
    try { $got = $m.WaitOne([TimeSpan]::FromSeconds($TimeoutSeconds)) } catch [System.Threading.AbandonedMutexException] { $got = $true }
    if (-not $got) { $m.Dispose(); throw "another build has held the compiler folders for more than $TimeoutSeconds s" }
    return $m
}
function Exit-BuildLock {
    param($Mutex)
    if ($Mutex) { try { $Mutex.ReleaseMutex() } catch { }; $Mutex.Dispose() }
}

# ---- version of the pipeline ----------------------------------------------------------------
function Get-PipelineVersion {
    $root = Get-ProjectRoot
    $commit = ''; $dirty = $null
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
        $commit = (& git -C $root rev-parse --short HEAD 2>$null | Out-String).Trim()
        $dirty = [bool]((& git -C $root status --porcelain -- scripts config art 2>$null | Out-String).Trim())
    } catch { } finally { $ErrorActionPreference = $old }
    $files = [ordered]@{}
    foreach ($f in 'Build-Hero.ps1', 'rehost_vmdl.py', 'lowpoly_hero.py', 'lowpoly_loft.py', 'lowpoly_compose.py', 'vpk_check.py') {
        $p = Join-Path $PSScriptRoot $f
        if (Test-Path -LiteralPath $p) { $files[$f] = (Get-Sha256 $p).Substring(0, 16) }
    }
    return [ordered]@{ commit = $commit; uncommitted_changes = $dirty; scripts = $files }
}

# ---- release ledger -------------------------------------------------------------------------
# releases\ledger.json: one record per pak binary this project ever released or installed, keyed by
# SHA-256. "installed" is never stored (Get-ModState.ps1 reads it from the game); "technical" and
# "approval" are separate fields and only the owner's words go into "approval".
# Tests point these at a scratch folder through the environment so they never touch the real ledger.
function Get-LedgerPath {
    if ($env:DLP_LEDGER) { return $env:DLP_LEDGER }
    return (Join-Path (Get-ProjectRoot) 'releases\ledger.json')
}
function Get-Ledger {
    $p = Get-LedgerPath
    if (-not (Test-Path -LiteralPath $p)) { return @() }
    $j = Get-Content -LiteralPath $p -Raw | ConvertFrom-Json
    return @($j.paks)
}
function Save-Ledger {
    param([Parameter(Mandatory)][AllowEmptyCollection()][object[]]$Paks)
    $p = Get-LedgerPath
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $p) | Out-Null
    $doc = [ordered]@{
        about = 'One record per pak binary, keyed by sha256. technical = what the checks say; approval = the owner''s words only. Installed state is read live by scripts\Get-ModState.ps1.'
        paks  = @($Paks)
    }
    $tmp = "$p.tmp"
    [IO.File]::WriteAllText($tmp, ($doc | ConvertTo-Json -Depth 12), (New-Object Text.UTF8Encoding($false)))
    Move-Item -LiteralPath $tmp -Destination $p -Force
}
# Keeps a byte-exact copy of a pak under releases\archive\ and returns its project-relative path.
function Save-PakArchive {
    param([Parameter(Mandatory)][string]$Path, [Parameter(Mandatory)][string]$Label)
    $sha = Get-Sha256 $Path
    $dir = Join-Path (Get-ProjectRoot) 'releases\archive'
    if ($env:DLP_ARCHIVE) { $dir = $env:DLP_ARCHIVE }
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $name ='{0}_{1}.vpk' -f ($Label -replace '[^A-Za-z0-9_\-]', '_'), $sha.Substring(0, 12)
    $existing = Get-ChildItem -LiteralPath $dir -Filter ('*_{0}.vpk' -f $sha.Substring(0, 12)) | Select-Object -First 1
    if ($existing) { return ('releases\archive\' + $existing.Name) }
    Copy-Item -LiteralPath $Path -Destination (Join-Path $dir $name)
    if ((Get-Sha256 (Join-Path $dir $name)) -ne $sha) { throw "archive copy of $Path did not verify" }
    return ('releases\archive\' + $name)
}

Export-ModuleMember -Function *
