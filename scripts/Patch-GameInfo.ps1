<#
.SYNOPSIS
  Patches Deadlock's gameinfo.gi in place: adds the addons search paths and,
  optionally, a managed block of convars. Never replaces the file with an old copy.

.DESCRIPTION
  Two managed blocks, each wrapped in marker comments so they can be found,
  refreshed, and removed exactly:
    1. SearchPaths: "Game citadel/addons", "Mod citadel", "Write citadel",
       inserted before the first "Game citadel" line.
    2. ConVars (only with -ConVarsFile): one line per convar, inserted before the
       closing brace of the ConVars section.
  The seven sections Deadlock checks for matchmaking are hashed before and after;
  the script refuses to write if any of them would change.

.PARAMETER Path
  gameinfo.gi to patch. Defaults to the installed game's file.
.PARAMETER ConVarsFile
  Text file with one "name value" pair per line (# or // comments allowed).
.PARAMETER Disable
  Remove both managed blocks.
.PARAMETER NoBackup
  Skip the backup (used by the self-test on scratch copies).

.EXAMPLE
  .\Patch-GameInfo.ps1 -WhatIf
  .\Patch-GameInfo.ps1 -ConVarsFile ..\config\convars.desktop.cfg
  .\Patch-GameInfo.ps1 -Disable
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$Path,
    [string]$ConVarsFile,
    [switch]$Disable,
    [switch]$NoBackup
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'DeadlockCommon.psm1') -Force

$GuardedSections = 'Engine2', 'MaterialSystem2', 'NetworkSystem', 'Particles', 'RenderSystem', 'SceneSystem', 'WorldRenderer'
$PathsBegin = '// >>> deadlock-lowpoly searchpaths (managed by Patch-GameInfo.ps1, do not edit)'
$PathsEnd   = '// <<< deadlock-lowpoly searchpaths'
$CvarsBegin = '// >>> deadlock-lowpoly convars (managed by Patch-GameInfo.ps1, do not edit)'
$CvarsEnd   = '// <<< deadlock-lowpoly convars'

function Remove-ManagedBlock {
    param([System.Collections.Generic.List[string]]$Lines, [string]$Begin, [string]$End)
    $removed = $false
    while ($true) {
        $b = -1; $e = -1
        for ($i = 0; $i -lt $Lines.Count; $i++) {
            if ($Lines[$i].Trim() -eq $Begin) { $b = $i; break }
        }
        if ($b -lt 0) { break }
        for ($i = $b; $i -lt $Lines.Count; $i++) {
            if ($Lines[$i].Trim() -eq $End) { $e = $i; break }
        }
        if ($e -lt 0) { throw "Found '$Begin' without its closing marker; fix gameinfo.gi by hand or verify game files in Steam." }
        $Lines.RemoveRange($b, $e - $b + 1)
        $removed = $true
    }
    return $removed
}

function Get-GuardedHashes {
    param([AllowEmptyString()][string[]]$Lines)
    $h = @{}
    foreach ($name in $GuardedSections) {
        $range = Find-KvSection -Lines $Lines -Name $name
        if ($null -eq $range) { $h[$name] = 'ABSENT' }
        else { $h[$name] = Get-TextSha256 -Text (($Lines[$range[0]..$range[1]]) -join "`n") }
    }
    return $h
}

function Read-ConVars {
    param([string]$File)
    $pairs = New-Object System.Collections.Generic.List[object]
    foreach ($raw in Get-Content $File) {
        $line = ($raw -replace '(#|//).*$', '').Trim()
        if (-not $line) { continue }
        if ($line -notmatch '^"?([A-Za-z0-9_\.]+)"?\s+"?([^"]*?)"?$') { throw "Cannot parse convar line: $raw" }
        $pairs.Add([pscustomobject]@{ Name = $Matches[1]; Value = $Matches[2] })
    }
    return $pairs
}

# ---- load ---------------------------------------------------------------
if (-not $Path) { $Path = (Get-DeadlockPaths).GameInfo }
if (-not (Test-Path $Path)) { Write-Result $false "gameinfo.gi not found at $Path"; exit 1 }

$bytes = [System.IO.File]::ReadAllBytes($Path)
$hasBom = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
$encoding = New-Object System.Text.UTF8Encoding($hasBom)
$text = $encoding.GetString($bytes, $(if ($hasBom) { 3 } else { 0 }), $bytes.Length - $(if ($hasBom) { 3 } else { 0 }))
$newline = "`n"
if ($text.Contains("`r`n")) { $newline = "`r`n" }
$endsWithNewline = $text.EndsWith($newline)
$original = $text -split [regex]::Escape($newline)

$lines = New-Object System.Collections.Generic.List[string]
$lines.AddRange([string[]]$original)
$guardBefore = Get-GuardedHashes -Lines $original

# ---- strip existing managed blocks (makes the patch idempotent) -----------
[void](Remove-ManagedBlock -Lines $lines -Begin $PathsBegin -End $PathsEnd)
[void](Remove-ManagedBlock -Lines $lines -Begin $CvarsBegin -End $CvarsEnd)

if (-not $Disable) {
    # ---- search paths ----------------------------------------------------
    $arr = $lines.ToArray()
    $sp = Find-KvSection -Lines $arr -Name 'SearchPaths'
    if ($null -eq $sp) { Write-Result $false 'SearchPaths section not found; gameinfo.gi layout changed.'; exit 1 }
    $anchor = -1
    for ($i = $sp[0]; $i -le $sp[1]; $i++) {
        if ($arr[$i] -match '^\s*Game\s+citadel\s*(//.*)?$') { $anchor = $i; break }
    }
    if ($anchor -lt 0) { Write-Result $false 'No "Game citadel" line inside SearchPaths; layout changed.'; exit 1 }
    $unmanaged = @($arr[$sp[0]..$sp[1]] | Where-Object { $_ -match '^\s*Game\s+citadel/addons\b' })
    if ($unmanaged.Count -gt 0) {
        Write-Result $false 'SearchPaths already has an unmanaged "Game citadel/addons" line (another tool or a manual edit). Remove it or verify game files first.'
        exit 1
    }
    $indent = ([regex]::Match($arr[$anchor], '^\s*')).Value
    $block = @(
        ($indent + $PathsBegin),
        ($indent + "Game`t`t`t`tcitadel/addons"),
        ($indent + "Mod`t`t`t`t`tcitadel"),
        ($indent + "Write`t`t`t`tcitadel"),
        ($indent + $PathsEnd)
    )
    $lines.InsertRange($anchor, [string[]]$block)

    # ---- convars ---------------------------------------------------------
    if ($ConVarsFile) {
        if (-not (Test-Path $ConVarsFile)) { Write-Result $false "ConVars file not found: $ConVarsFile"; exit 1 }
        $pairs = Read-ConVars -File $ConVarsFile
        if ($pairs.Count -gt 0) {
            $arr = $lines.ToArray()
            $cv = Find-KvSection -Lines $arr -Name 'ConVars'
            if ($null -eq $cv) { Write-Result $false 'ConVars section not found; layout changed.'; exit 1 }
            $closeIndent = ([regex]::Match($arr[$cv[1]], '^\s*')).Value
            $inner = $closeIndent + "`t"
            $cblock = New-Object System.Collections.Generic.List[string]
            $cblock.Add($inner + $CvarsBegin)
            foreach ($p in $pairs) { $cblock.Add(('{0}"{1}"{2}"{3}"' -f $inner, $p.Name, "`t`t", $p.Value)) }
            $cblock.Add($inner + $CvarsEnd)
            $lines.InsertRange($cv[1], [string[]]$cblock)
        }
    }
}

# ---- safety: guarded sections must be untouched ---------------------------
$final = $lines.ToArray()
$guardAfter = Get-GuardedHashes -Lines $final
foreach ($name in $GuardedSections) {
    if ($guardBefore[$name] -ne $guardAfter[$name]) {
        Write-Result $false "Guarded section '$name' would change. Nothing written."
        exit 1
    }
}

$newText = $final -join $newline
if ($newText -ceq $text) {
    Write-Result $true ("no change needed ({0})" -f $Path)
    exit 0
}

$added = @($final | Where-Object { $original -cnotcontains $_ })
$removedLines = @($original | Where-Object { $final -cnotcontains $_ })
Write-Output ("Lines added: {0}, removed: {1}" -f $added.Count, $removedLines.Count)
foreach ($l in $added) { Write-Output ("  + " + $l.Trim()) }
foreach ($l in $removedLines) { Write-Output ("  - " + $l.Trim()) }

if ($PSCmdlet.ShouldProcess($Path, 'Write patched gameinfo.gi')) {
    if (-not $NoBackup) {
        $build = 'unknown'
        try { $build = (Get-DeadlockPaths).BuildId } catch { }
        $sha = (Get-FileHash $Path -Algorithm SHA256).Hash.Substring(0, 8)
        $bdir = Join-Path (Get-ProjectRoot) 'backups\gameinfo'
        New-Item -ItemType Directory -Force -Path $bdir | Out-Null
        $bfile = Join-Path $bdir ("{0}_{1}.gi" -f $build, $sha)
        if (-not (Test-Path $bfile)) { Copy-Item $Path $bfile }
        Write-Output ("Backup: {0}" -f $bfile)
    }
    $out = $encoding.GetBytes($newText)
    if ($hasBom) { $out = [byte[]](@(0xEF, 0xBB, 0xBF) + $out) }
    [System.IO.File]::WriteAllBytes($Path, $out)
    $state = 'patched'
    if ($Disable) { $state = 'managed blocks removed' }
    Write-Result $true ("{0}: {1}" -f $state, $Path)
} else {
    Write-Result $true 'dry run only, nothing written'
}
exit 0
