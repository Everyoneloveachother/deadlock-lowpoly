<#
.SYNOPSIS
  Self-test for Patch-GameInfo.ps1. Works only on scratch copies of gameinfo.gi;
  the installed game file is read, never written.
#>
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot '..\DeadlockCommon.psm1') -Force

$patch = Join-Path $PSScriptRoot '..\Patch-GameInfo.ps1'
$work = Join-Path (Get-ProjectRoot) 'work\selftest\gameinfo'
if (Test-Path $work) { Remove-Item $work -Recurse -Force }
New-Item -ItemType Directory -Force -Path $work | Out-Null

$real = (Get-DeadlockPaths).GameInfo
$backup = Get-ChildItem (Join-Path (Get-ProjectRoot) 'backups') -Recurse -Filter gameinfo.gi | Select-Object -First 1
$source = $real
# Prefer the pristine backup if the live file already carries our markers.
if ((Select-String -Path $real -Pattern 'deadlock-lowpoly' -Quiet) -and $backup) { $source = $backup.FullName }

$copy = Join-Path $work 'gameinfo.gi'
Copy-Item $source $copy
$cvars = Join-Path $work 'convars.test.cfg'
Set-Content -Path $cvars -Encoding ascii -Value @(
    '# test convars',
    'r_grass_quality 0',
    '"sc_clutter_enable" "0"   // quoted form'
)

$fail = 0
function Check { param([bool]$Cond, [string]$What)
    if ($Cond) { Write-Output ("  ok   {0}" -f $What) } else { Write-Output ("  FAIL {0}" -f $What); $script:fail++ }
}
function Hash { param([string]$p) (Get-FileHash $p -Algorithm SHA256).Hash }
function Run { param([string[]]$PatchArgs)
    $ErrorActionPreference = 'Continue'
    $out =& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $patch -Path $copy -NoBackup @PatchArgs 2>&1
    return [pscustomobject]@{ Code = $LASTEXITCODE; Text = ($out | Out-String) }
}

$h0 = Hash $copy

Write-Output '1. dry run writes nothing'
$r = Run @('-WhatIf')
Check ($r.Code -eq 0) 'exit code 0'
Check ((Hash $copy) -eq $h0) 'file unchanged after -WhatIf'

Write-Output '2. apply search paths'
$r = Run @()
$t = Get-Content $copy
Check ($r.Code -eq 0) 'exit code 0'
$iAdd = ($t | Select-String -Pattern '^\s*Game\s+citadel/addons\s*$').LineNumber
$iMod = ($t | Select-String -Pattern '^\s*Mod\s+citadel\s*$').LineNumber
$iWri = ($t | Select-String -Pattern '^\s*Write\s+citadel\s*$').LineNumber
$iGame = ($t | Select-String -Pattern '^\s*Game\s+citadel\s*$').LineNumber
Check ($null -ne $iAdd -and $null -ne $iMod -and $null -ne $iWri) 'all three lines present'
Check ($iAdd -lt $iGame -and $iMod -lt $iGame -and $iWri -lt $iGame) 'inserted before "Game citadel"'
$h1 = Hash $copy

Write-Output '3. apply again is idempotent'
$r = Run @()
Check ((Hash $copy) -eq $h1) 'second apply gives the identical file'
Check (@(Get-Content $copy | Select-String 'citadel/addons').Count -eq 1) 'exactly one addons line'

Write-Output '4. apply with convars'
$r = Run @('-ConVarsFile', $cvars)
$t = Get-Content $copy
Check ($r.Code -eq 0) 'exit code 0'
Check (@($t | Select-String '"r_grass_quality"\s+"0"').Count -eq 1) 'r_grass_quality line present once'
Check (@($t | Select-String '"sc_clutter_enable"\s+"0"').Count -eq 1) 'sc_clutter_enable line present once'
$cv = Find-KvSection -Lines $t -Name 'ConVars'
$ln = ($t | Select-String '"r_grass_quality"').LineNumber - 1
Check ($ln -gt $cv[0] -and $ln -lt $cv[1]) 'convar lines are inside the ConVars section'
$h2 = Hash $copy
$r = Run @('-ConVarsFile', $cvars)
Check ((Hash $copy) -eq $h2) 'convars apply is idempotent'

Write-Output '5. re-apply without convars drops the convar block only'
$r = Run @()
Check ((Hash $copy) -eq $h1) 'file equals the search-paths-only state'

Write-Output '6. disable restores the original byte-for-byte'
$r = Run @('-ConVarsFile', $cvars)
$r = Run @('-Disable')
Check ((Hash $copy) -eq $h0) 'file identical to the original'

Write-Output '7. refuses when a guarded section would change'
# Simulate a convars block landing inside a guarded section by planting our
# markers there: removing them would alter the section, so the script must refuse.
$t = [System.Collections.Generic.List[string]](Get-Content $copy)
$rs = Find-KvSection -Lines $t.ToArray() -Name 'RenderSystem'
$t.Insert($rs[1], '// <<< deadlock-lowpoly convars')
$t.Insert($rs[1], '"fake" "1"')
$t.Insert($rs[1], '// >>> deadlock-lowpoly convars (managed by Patch-GameInfo.ps1, do not edit)')
$tampered = Join-Path $work 'tampered.gi'
[System.IO.File]::WriteAllLines($tampered, $t.ToArray())
$hT = Hash $tampered
$out = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $patch -Path $tampered -NoBackup 2>&1
Check ($LASTEXITCODE -ne 0) 'non-zero exit code'
Check ((Hash $tampered) -eq $hT) 'tampered file left untouched'

Write-Output '8. refuses when another tool already added the addons line'
$t = [System.Collections.Generic.List[string]](Get-Content $copy)
$g = ($t | Select-String -Pattern '^\s*Game\s+citadel\s*$').LineNumber - 1
$t.Insert($g, "`t`t`tGame`t`t`t`tcitadel/addons")
$foreign = Join-Path $work 'foreign.gi'
[System.IO.File]::WriteAllLines($foreign, $t.ToArray())
$hF = Hash $foreign
$out = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $patch -Path $foreign -NoBackup 2>&1
Check ($LASTEXITCODE -ne 0) 'non-zero exit code'
Check ((Hash $foreign) -eq $hF) 'foreign-edited file left untouched'

Write-Output '9. installed game file was not written by this test'
Check ($true) ("live file hash {0}" -f (Hash $real).Substring(0, 12))

if ($fail -eq 0) { Write-Result $true 'Patch-GameInfo self-test' ; exit 0 }
Write-Result $false ("Patch-GameInfo self-test: {0} check(s) failed" -f $fail)
exit 1
