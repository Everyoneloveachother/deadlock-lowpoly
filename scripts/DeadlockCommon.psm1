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

Export-ModuleMember -Function *
