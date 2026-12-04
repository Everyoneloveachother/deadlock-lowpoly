<#
.SYNOPSIS
  Regression tests for the two failures found on 2026-12-01 and for the release flow built to prevent them.

  A. Pak checker: a pak cut down to header + directory (269 bytes for Warden) used to PASS. Now every
     payload byte is read; 26 cases in test_vpk_check.py.
  B. Build isolation: the Victor calibration build used to write into the release's stage and check
     folders. Now a failed build and an experimental build must leave out\release, the game's addons
     folder, the ledger and the archive byte-identical, and a promotion must keep the old binary.

  -Quick skips the two real compiles of part B (about a minute) and runs the rest.
  Prints PASS/FAIL lines; exit code 0 only if everything passed.
#>
param([switch]$Quick)
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot '..\DeadlockCommon.psm1') -Force
$root = Get-ProjectRoot
$dl = Get-DeadlockPaths
$tools = Get-ToolPaths
$S = Join-Path $root 'scripts'
$fails = 0
function Check { param([bool]$Ok, [string]$What)
    if (-not $Ok) { $script:fails++ }
    Write-Result $Ok $What
}
function Snapshot {
    # every byte that a candidate build must not change
    $h = [ordered]@{}
    foreach ($d in @((Join-Path $root 'out\release'), $dl.Addons, (Join-Path $root 'releases'))) {
        if (Test-Path $d) {
            foreach ($f in Get-ChildItem $d -Recurse -File | Sort-Object FullName) { $h[$f.FullName] = (Get-Sha256 $f.FullName) }
        }
    }
    return $h
}
function Same { param($A, $B)
    if ($A.Count -ne $B.Count) { return $false }
    foreach ($k in $A.Keys) { if (-not $B.Contains($k) -or $A[$k] -ne $B[$k]) { return $false } }
    return $true
}
function Run { param([string]$Script, [string[]]$ArgList)
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $o = @(& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $S $Script) @ArgList 2>&1 | ForEach-Object { "$_" })
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    return [pscustomobject]@{ Code = $code; Lines = $o }
}

$work = Join-Path $env:TEMP ('dlp_safety_' + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Force -Path $work | Out-Null
try {
    # ---- A. pak checker -----------------------------------------------------------
    $real = Join-Path $root 'out\release\pak41_dir.vpk'
    if (-not (Test-Path $real)) { $real = (Get-ChildItem (Join-Path $root 'out\release') -Filter 'pak*_dir.vpk' | Select-Object -First 1).FullName }
    $vw = Join-Path $work 'vpk'; New-Item -ItemType Directory -Force -Path $vw | Out-Null
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $o = & $tools.Python -I (Join-Path $PSScriptRoot 'test_vpk_check.py') $real (Get-StockIndexPath) $vw 2>&1
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    $o | Where-Object { "$_" -match '^FAIL' } | ForEach-Object { Write-Output "  $_" }
    Check ($code -eq 0) ("pak checker: {0} cases" -f @($o | Where-Object { "$_" -match '^(PASS|FAIL): ' }).Count)

    # the installer must refuse the truncated pak and leave addons alone
    $before = Snapshot
    $bad = Join-Path $work 'badsrc'; New-Item -ItemType Directory -Force -Path $bad | Out-Null
    Copy-Item (Join-Path $vw 'truncated_dir.vpk') (Join-Path $bad 'pak41_dir.vpk')
    $r = Run 'Install-Mods.ps1' @('-Source', $bad)
    Check ($r.Code -ne 0 -and (Same $before (Snapshot))) 'installer refuses a pak with no payload; addons unchanged'

    # an install dry run of a different pak06 must pass its checks and change nothing
    $alt = Join-Path $work 'altsrc'; New-Item -ItemType Directory -Force -Path $alt | Out-Null
    $cal = Get-ChildItem (Join-Path $root 'releases\archive') -Filter '*AC095935D245*' | Select-Object -First 1
    if ($cal) {
        Copy-Item $cal.FullName (Join-Path $alt 'pak06_dir.vpk')
        $r = Run 'Install-Mods.ps1' @('-Source', $alt, '-WhatIf')
        $skipped = @($r.Lines | Where-Object { $_ -match '^What if:' }).Count
        Check ($r.Code -eq 0 -and $skipped -eq 0 -and (@($r.Lines | Where-Object { $_ -match 'dry run: 1 would be installed' }).Count -eq 1) -and (Same $before (Snapshot))) 'install -WhatIf runs all checks and changes nothing'
    } else { Write-Output 'NOTE: calibration pak not in the archive, install dry-run test skipped.' }

    # ---- B. build isolation -------------------------------------------------------
    $dmx = Join-Path $root 'work\ref\victor\decompiled\models\heroes_wip\frank\frank_runescape_body.dmx'
    $buildRoot = Join-Path $work 'builds'
    if (-not $Quick) {
        # B1. a build that fails its checks (budget of 100 triangles)
        $r = Run 'Build-Hero.ps1' @('-Name', 'victor', '-ModelPath', 'models/heroes_wip/frank/frank', '-Pak', '6', '-Label', 'must-fail', '-TriangleBudget', '100', '-BuildRoot', $buildRoot, '-Mesh', "frank=$dmx")
        $bdir = Get-ChildItem (Join-Path $buildRoot 'victor') -Directory | Sort-Object Name | Select-Object -Last 1
        $mf = Get-Content (Join-Path $bdir.FullName 'manifest.json') -Raw | ConvertFrom-Json
        Check ($r.Code -ne 0 -and $mf.result -eq 'failed') 'failed build: exit code and manifest say failed'
        Check (@(Get-ChildItem $bdir.FullName -Filter '*.vpk').Count -eq 0) 'failed build: no pak left behind'
        Check (Same $before (Snapshot)) 'failed build: release, addons, ledger and archive untouched'

        # B2. an experimental build of the SAME hero and pak slot as the release
        $r = Run 'Build-Hero.ps1' @('-Name', 'victor', '-ModelPath', 'models/heroes_wip/frank/frank', '-Pak', '6', '-Label', 'experiment', '-BuildRoot', $buildRoot, '-Mesh', "frank=$dmx")
        $bdir = Get-ChildItem (Join-Path $buildRoot 'victor') -Directory | Sort-Object Name | Select-Object -Last 1
        $mf = Get-Content (Join-Path $bdir.FullName 'manifest.json') -Raw | ConvertFrom-Json
        $pak = Join-Path $bdir.FullName 'pak06_dir.vpk'
        Check ($r.Code -eq 0 -and $mf.result -eq 'built' -and (Test-Path $pak)) 'experimental build: built in its own folder'
        Check ((Test-Path (Join-Path $bdir.FullName 'stage')) -and (Test-Path (Join-Path $bdir.FullName 'check\frank.glb')) -and (Test-Path (Join-Path $bdir.FullName 'logs\compile.log'))) 'experimental build: stage, check and logs are inside the build folder'
        Check (Same $before (Snapshot)) 'experimental build: release, addons, ledger and archive untouched'

        # B3. promotion, against a scratch copy of the release so the real one is not changed by a test
        $rel2 = Join-Path $work 'release'; New-Item -ItemType Directory -Force -Path $rel2 | Out-Null
        Copy-Item (Join-Path $root 'out\release\pak*_dir.vpk') $rel2
        $env:DLP_LEDGER = Join-Path $work 'ledger.json'
        $env:DLP_ARCHIVE = Join-Path $work 'archive'
        try {
            $oldSha = Get-Sha256 (Join-Path $rel2 'pak06_dir.vpk')
            $r = Run 'Promote-Build.ps1' @('-Build', $bdir.FullName, '-ReleaseDir', $rel2, '-WhatIf')
            # a dry run must run every check a real run does (no "What if:" lines from skipped read steps),
            # succeed, and write nothing: not the release, not the ledger, not the archive
            $skipped = @($r.Lines | Where-Object { $_ -match '^What if:' }).Count
            Check ($r.Code -eq 0 -and $skipped -eq 0 -and (Get-Sha256 (Join-Path $rel2 'pak06_dir.vpk')) -eq $oldSha -and -not (Test-Path $env:DLP_LEDGER) -and -not (Test-Path $env:DLP_ARCHIVE)) 'promote -WhatIf runs all checks and changes nothing'
            # a build whose pak was altered after it was built must be refused
            $tam = Join-Path $work 'tampered'; Copy-Item $bdir.FullName $tam -Recurse
            $bytes = [IO.File]::ReadAllBytes((Join-Path $tam 'pak06_dir.vpk')); $bytes[400] = $bytes[400] -bxor 0xFF
            [IO.File]::WriteAllBytes((Join-Path $tam 'pak06_dir.vpk'), $bytes)
            $r = Run 'Promote-Build.ps1' @('-Build', $tam, '-ReleaseDir', $rel2)
            Check ($r.Code -ne 0 -and (Get-Sha256 (Join-Path $rel2 'pak06_dir.vpk')) -eq $oldSha) 'promote refuses a pak that no longer matches its manifest; release unchanged'
            $r = Run 'Promote-Build.ps1' @('-Build', $bdir.FullName, '-ReleaseDir', $rel2)
            $newSha = Get-Sha256 (Join-Path $rel2 'pak06_dir.vpk')
            $arch = @(Get-ChildItem $env:DLP_ARCHIVE -Filter ('*_{0}.vpk' -f $oldSha.Substring(0, 12)))
            Check ($r.Code -eq 0 -and $newSha -eq $mf.outputs.pak_sha256) 'promote puts the candidate in the release slot'
            Check ($arch.Count -eq 1 -and (Get-Sha256 $arch[0].FullName) -eq $oldSha) 'promote keeps the replaced binary, byte for byte'
            $led = @((Get-Content $env:DLP_LEDGER -Raw | ConvertFrom-Json).paks)
            $rec = $led | Where-Object { $_.sha256 -eq $newSha }
            Check ($rec -and $rec.approval.status -eq 'none' -and $rec.technical.pak_check -eq 'pass') 'promote records technical = pass and approval = none (never approves by itself)'
            # -ListOnly: writes only release.json (the list a machine without Python installs from), and
            # that list must name exactly the paks in the folder with their real hashes
            $rj = Join-Path $rel2 'release.json'
            Remove-Item $rj -ErrorAction SilentlyContinue
            $pakState = (@(Get-ChildItem $rel2 -Filter 'pak*_dir.vpk' | Sort-Object Name | ForEach-Object { $_.Name + ':' + (Get-Sha256 $_.FullName) }) -join ' ')
            $ledState = Get-Sha256 $env:DLP_LEDGER
            $r = Run 'Promote-Build.ps1' @('-ListOnly', '-ReleaseDir', $rel2, '-WhatIf')
            Check ($r.Code -eq 0 -and -not (Test-Path $rj)) 'promote -ListOnly -WhatIf checks the release set and writes nothing'
            $r = Run 'Promote-Build.ps1' @('-ListOnly', '-ReleaseDir', $rel2)
            $listed = ''
            if (Test-Path $rj) { $listed = (@((Get-Content $rj -Raw | ConvertFrom-Json).paks.PSObject.Properties | Sort-Object Name | ForEach-Object { $_.Name + ':' + $_.Value.sha256 }) -join ' ') }
            $pakNow = (@(Get-ChildItem $rel2 -Filter 'pak*_dir.vpk' | Sort-Object Name | ForEach-Object { $_.Name + ':' + (Get-Sha256 $_.FullName) }) -join ' ')
            Check ($r.Code -eq 0 -and $listed -eq $pakState -and $pakNow -eq $pakState -and (Get-Sha256 $env:DLP_LEDGER) -eq $ledState) 'promote -ListOnly writes release.json matching the paks; paks and ledger unchanged'
            # the laptop has no Python: the installer must then go by release.json and nothing else
            $env:DLP_PYTHON = Join-Path $work 'no_python_here.exe'
            try {
                $r = Run 'Install-Mods.ps1' @('-Source', $rel2, '-Include', 'pak06', '-WhatIf')
                Check ($r.Code -eq 0 -and (@($r.Lines | Where-Object { $_ -match 'match release\.json' }).Count -eq 1) -and (Same $before (Snapshot))) 'without Python: a pak listed in release.json passes the install check (dry run, nothing changed)'
                $rel3 = Join-Path $work 'release_tampered'; Copy-Item $rel2 $rel3 -Recurse
                $p6 = Join-Path $rel3 'pak06_dir.vpk'
                $bytes = [IO.File]::ReadAllBytes($p6); $bytes[400] = $bytes[400] -bxor 0xFF; [IO.File]::WriteAllBytes($p6, $bytes)
                $r = Run 'Install-Mods.ps1' @('-Source', $rel3, '-Include', 'pak06')
                Check ($r.Code -ne 0 -and (Same $before (Snapshot))) 'without Python: a pak that differs from release.json is refused; addons unchanged'
                Remove-Item (Join-Path $rel3 'release.json')
                $r = Run 'Install-Mods.ps1' @('-Source', $rel3, '-Include', 'pak07')
                Check ($r.Code -ne 0 -and (Same $before (Snapshot))) 'without Python and without release.json nothing is installed'
            } finally { Remove-Item Env:\DLP_PYTHON -ErrorAction SilentlyContinue }
        } finally { Remove-Item Env:\DLP_LEDGER, Env:\DLP_ARCHIVE -ErrorAction SilentlyContinue }
        Check (Same $before (Snapshot)) 'after all of the above: real release, addons, ledger and archive untouched'
    } else { Write-Output 'NOTE: -Quick given, the compile-based isolation tests were skipped.' }
} finally { Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue }

Write-Result ($fails -eq 0) ("safety regression: {0} failure(s)" -f $fails)
if ($fails -eq 0) { exit 0 } else { exit 1 }
