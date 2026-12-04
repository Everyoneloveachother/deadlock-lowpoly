<#
.SYNOPSIS
  Stores one measurement run under bench\runs\<yyyyMMdd_HHmmss>_<label>\ : the frame-time capture exactly
  as the tool wrote it, plus run.json saying what was measured (paks, game build, settings hash, machine).

.DESCRIPTION
  This script only reads the game's state. It never starts the game, never changes a game file or setting,
  and never installs or removes paks. If the state does not match the label it stops and says which script
  to run (Install-Mods.ps1 / Uninstall-Mods.ps1). Windows PowerShell 5.1, no Python.

  Two ways to get the capture:
    capture   PresentMon (Intel, console application) is in tools\presentmon\ or given with -PresentMon.
              The game must already be running and showing the scene. After a countdown the script
              records -Seconds seconds of deadlock.exe and beeps at the start and at the end.
              Run PowerShell as administrator for this.
    import    -Import <file.csv> takes a capture you made yourself with any tool. Do this straight after
              the capture, before closing the game or changing paks, because the state recorded is the
              state at the moment this script runs.

  Labels: "stock" (no paks in the addons folder) or "mod" (paks installed). A suffix is allowed for
  variants, for example "mod_troopers" or "stock_lowshadows"; labels starting with "stock" must have no paks.
  Scenes are described in docs\BENCH.md: base, hero, crowd.

.EXAMPLE
  .\Start-Benchmark.ps1 -StateOnly
  .\Start-Benchmark.ps1 -Label stock -Scene hero
  .\Start-Benchmark.ps1 -Label mod -Scene crowd -Seconds 90
  .\Start-Benchmark.ps1 -Label mod -Scene hero -Import C:\captures\PresentMon-2026-12-03T141500.csv
#>
[CmdletBinding()]
param(
    [ValidatePattern('^(stock|mod)(_[a-z0-9]+)*$')][string]$Label,
    [ValidatePattern('^[a-z0-9_]+$')][string]$Scene = 'hero',
    [string]$Import,
    [ValidateRange(10, 600)][int]$Seconds = 60,
    [ValidateRange(0, 120)][int]$Countdown = 10,
    [string]$PresentMon,
    [string]$Process = 'deadlock.exe',
    [string]$Note = '',
    [string]$RunsDir,
    [switch]$StateOnly
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'DeadlockCommon.psm1') -Force

# SHA-256 of PresentMon-2.6.0-x64.exe as published by GitHub for the official release (read 2026-12-03).
$KnownPresentMon = @{ 'B2A706BC6AD475749E3B7E3409263AA1E6906D45BDCF993F6DBC0F660188F1AF' = 'PresentMon 2.6.0 x64, official release' }

$root = Get-ProjectRoot
if (-not $RunsDir) { $RunsDir = Join-Path $root 'bench\runs' }
if (-not $StateOnly -and -not $Label) { Write-Result $false 'give -Label stock or -Label mod (or -StateOnly to only look)'; exit 1 }
if ($Label) { $Label = $Label.ToLowerInvariant() }
$Scene = $Scene.ToLowerInvariant()

# ---- what is installed and how the game is set up (read-only) --------------------------------
$dl = Get-DeadlockPaths
$paks = @()
if (Test-Path -LiteralPath $dl.Addons) {
    foreach ($f in @(Get-ChildItem -LiteralPath $dl.Addons -Filter '*.vpk' -File | Sort-Object Name)) {
        $paks += [ordered]@{ name = $f.Name; bytes = $f.Length; sha256 = (Get-Sha256 $f.FullName) }
    }
}
$searchPath = $false; $gameInfoSha = $null
if (Test-Path -LiteralPath $dl.GameInfo) {
    $searchPath = [bool](Select-String -LiteralPath $dl.GameInfo -Pattern '^\s*Game\s+citadel/addons' -Quiet)
    $gameInfoSha = Get-Sha256 $dl.GameInfo
}

$videoFile = $null
$cands = @()
if ($dl.UserCfg) { $cands += (Join-Path $dl.UserCfg 'video.txt') }
$cands += (Join-Path $dl.Citadel 'cfg\video.txt')
foreach ($c in $cands) { if (Test-Path -LiteralPath $c) { $videoFile = $c; break } }
$videoSha = $null; $resolution = $null; $renderScale = $null; $vsync = $null
if ($videoFile) {
    $videoSha = Get-Sha256 $videoFile
    $vt = Get-Content -LiteralPath $videoFile -Raw
    $w = $null; $h = $null
    if ($vt -match '"setting\.defaultres"\s+"(\d+)"') { $w = $Matches[1] }
    if ($vt -match '"setting\.defaultresheight"\s+"(\d+)"') { $h = $Matches[1] }
    if ($w -and $h) { $resolution = "${w}x${h}" }
    if ($vt -match '"setting\.mat_viewportscale"\s+"([^"]+)"') { $renderScale = $Matches[1] }
    if ($vt -match '"setting\.mat_vsync"\s+"([^"]+)"') { $vsync = $Matches[1] }
}
$fpsMax = $null
if ($dl.UserCfg) {
    $mc = Join-Path $dl.UserCfg 'machine_convars.vcfg'
    if ((Test-Path -LiteralPath $mc) -and ((Get-Content -LiteralPath $mc -Raw) -match '"fps_max"\s+"([^"]+)"')) { $fpsMax = $Matches[1] }
}

$procName = [IO.Path]::GetFileNameWithoutExtension($Process)
$gameProc = @(Get-Process -Name $procName -ErrorAction SilentlyContinue)
$gameRunning = ($gameProc.Count -gt 0)
$gameStarted = $null; $gameStartedAt = $null; $gameCmd = $null
if ($gameRunning) {
    try { $gameStartedAt = $gameProc[0].StartTime; $gameStarted = $gameStartedAt.ToString('s') } catch { }
    try { $gameCmd = [string](@(Get-CimInstance Win32_Process -Filter ("Name='{0}'" -f $Process))[0].CommandLine) } catch { }
}

$machine = [ordered]@{ name = $env:COMPUTERNAME; model = $null; cpu = $null; cores = $null; threads = $null; ram_gb = $null; gpus = @(); os = $null }
try { $cs = Get-CimInstance Win32_ComputerSystem; $machine.model = ('{0} {1}' -f $cs.Manufacturer, $cs.Model).Trim(); $machine.ram_gb = [Math]::Round($cs.TotalPhysicalMemory / 1GB, 1) } catch { }
try { $cpu = @(Get-CimInstance Win32_Processor)[0]; $machine.cpu = ([string]$cpu.Name).Trim(); $machine.cores = [int]$cpu.NumberOfCores; $machine.threads = [int]$cpu.NumberOfLogicalProcessors } catch { }
try { $machine.gpus = @(Get-CimInstance Win32_VideoController | ForEach-Object { [ordered]@{ name = [string]$_.Name; driver = [string]$_.DriverVersion } }) } catch { }
try { $os = Get-CimInstance Win32_OperatingSystem; $machine.os = ('{0} {1}' -f $os.Caption, $os.Version).Trim() } catch { }

$power = [ordered]@{ line = 'Unknown'; has_battery = $null; battery_percent = $null; plan = $null }
try {
    Add-Type -AssemblyName System.Windows.Forms
    $pst = [System.Windows.Forms.SystemInformation]::PowerStatus
    $power.line = [string]$pst.PowerLineStatus
    $power.has_battery = ([string]$pst.BatteryChargeStatus -notmatch 'NoSystemBattery')
    if ($power.has_battery) { $power.battery_percent = [int][Math]::Round($pst.BatteryLifePercent * 100) }
} catch { }
try {
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $txt = (& powercfg.exe /getactivescheme 2>$null | Out-String).Trim()
    $ErrorActionPreference = $old
    if ($txt -match '\(([^()]+)\)\s*$') { $power.plan = $Matches[1].Trim() } elseif ($txt) { $power.plan = $txt }
} catch { $ErrorActionPreference = 'Stop' }

# ---- show it ---------------------------------------------------------------------------------
Write-Output ("Machine      : {0} ({1}); {2}; {3} GB RAM" -f $machine.name, $machine.model, $machine.cpu, $machine.ram_gb)
Write-Output ("Graphics     : {0}" -f ((@($machine.gpus | ForEach-Object { '{0} (driver {1})' -f $_.name, $_.driver })) -join '; '))
$batt = 'no battery'
if ($power.has_battery) { $batt = "battery $($power.battery_percent)%" }
Write-Output ("Power        : mains {0}; {1}; power plan: {2}" -f $power.line, $batt, $power.plan)
Write-Output ("Game build   : {0}; running: {1}" -f $dl.BuildId, $(if ($gameRunning) { "yes, since $gameStarted" } else { 'no' }))
Write-Output ("Settings     : {0}; resolution {1}, render scale {2}, vsync {3}, fps_max {4}" -f $(if ($videoSha) { 'video.txt ' + $videoSha.Substring(0, 12) } else { 'video.txt NOT FOUND' }), $resolution, $renderScale, $vsync, $fpsMax)
Write-Output ("Paks in game : {0}; addons search path in gameinfo.gi: {1}" -f $(if ($paks.Count) { (@($paks | ForEach-Object { '{0} {1}' -f ($_.name -replace '_dir\.vpk$', ''), $_.sha256.Substring(0, 12) }) -join ', ') } else { 'none (stock)' }), $(if ($searchPath) { 'present' } else { 'absent' }))
if ($power.line -eq 'Offline') { Write-Output 'WARNING: running on battery. Plug the laptop in; battery runs are not comparable with mains runs.' }
if (-not $videoSha) { Write-Output 'WARNING: the video settings file was not found, so identical settings cannot be proven for this run.' }
if ($vsync -and $vsync -notmatch '^(0|false)$') { Write-Output 'WARNING: vertical sync is on. The frame rate is then tied to the screen and a difference cannot show.' }
if ($StateOnly) { exit 0 }

# ---- the label must match what is really installed --------------------------------------------
$isStock = ($Label -eq 'stock' -or $Label -like 'stock_*')
if ($isStock -and $paks.Count -gt 0) {
    Write-Result $false ("label '{0}' but {1} pak(s) are in the game's addons folder. To measure stock: close the game, run scripts\Uninstall-Mods.ps1, start the game again." -f $Label, $paks.Count)
    exit 1
}
if (-not $isStock -and $paks.Count -eq 0) {
    Write-Result $false ("label '{0}' but no paks are installed. To measure the mod: close the game, run scripts\Install-Mods.ps1 -Source ..\out\release, start the game again." -f $Label)
    exit 1
}
if (-not $isStock -and -not $searchPath) {
    Write-Result $false 'paks are in the addons folder but gameinfo.gi has no addons search path, so the game does not load them. Run scripts\Patch-GameInfo.ps1 (game closed), then start the game.'
    exit 1
}
if ($gameRunning -and $gameStartedAt) {
    $changed = @()
    if ((Test-Path -LiteralPath $dl.Addons) -and ((Get-Item -LiteralPath $dl.Addons).LastWriteTime -gt $gameStartedAt)) { $changed += 'the addons folder' }
    if ((Test-Path -LiteralPath $dl.GameInfo) -and ((Get-Item -LiteralPath $dl.GameInfo).LastWriteTime -gt $gameStartedAt)) { $changed += 'gameinfo.gi' }
    if ($changed.Count -gt 0) {
        Write-Result $false (($changed -join ' and ') + ' changed after the game was started, so the running game does not show what is installed now. Restart the game.')
        exit 1
    }
}

# ---- find the capture source before creating anything -----------------------------------------
$mode = 'presentmon'; $exe = $null
if ($Import) {
    $mode = 'import'
    if (-not (Test-Path -LiteralPath $Import -PathType Leaf)) { Write-Result $false "capture file not found: $Import"; exit 1 }
} else {
    if ($PresentMon) { $exe = $PresentMon }
    else {
        $found = @(Get-ChildItem -LiteralPath (Join-Path $root 'tools') -Filter 'presentmon' -Directory -ErrorAction SilentlyContinue |
            ForEach-Object { Get-ChildItem -LiteralPath $_.FullName -Filter 'PresentMon*.exe' -File } | Sort-Object Name -Descending)
        if ($found.Count -gt 0) { $exe = $found[0].FullName }
    }
    if (-not $exe -or -not (Test-Path -LiteralPath $exe -PathType Leaf)) {
        Write-Result $false 'no capture tool. Either put the PresentMon console exe in tools\presentmon\ (see docs\BENCH.md; downloads need your approval), or capture with your own tool and pass the file with -Import <file.csv>.'
        exit 1
    }
    if (-not $gameRunning) { Write-Result $false "$Process is not running. Start the game, set up the scene (docs\BENCH.md), then run this again."; exit 1 }
}

# ---- run folder -------------------------------------------------------------------------------
New-Item -ItemType Directory -Force -Path $RunsDir | Out-Null
$runId = '{0}_{1}' -f (Get-Date -Format 'yyyyMMdd_HHmmss'), $Label
while (Test-Path -LiteralPath (Join-Path $RunsDir $runId)) { Start-Sleep -Seconds 1; $runId = '{0}_{1}' -f (Get-Date -Format 'yyyyMMdd_HHmmss'), $Label }
$runDir = Join-Path $RunsDir $runId
New-Item -ItemType Directory -Path $runDir | Out-Null
if ($videoFile) { Copy-Item -LiteralPath $videoFile -Destination (Join-Path $runDir 'video.txt') }
$csv = Join-Path $runDir 'capture.csv'
$capture = [ordered]@{ source = $mode; file = $null; sha256 = $null; usable = $false; check = $null }

if ($mode -eq 'import') {
    $src = Get-Item -LiteralPath $Import
    Copy-Item -LiteralPath $src.FullName -Destination $csv
    $capture.original_file = $src.FullName
    $capture.original_written = $src.LastWriteTime.ToString('s')
} else {
    $item = Get-Item -LiteralPath $exe
    $toolSha = Get-Sha256 $item.FullName
    $ver = [string]$item.VersionInfo.ProductVersion
    $major = 2
    if ($item.Name -match 'PresentMon-(\d+)\.') { $major = [int]$Matches[1] } elseif ($ver -match '^(\d+)\.') { $major = [int]$Matches[1] }
    $signer = $null
    try { $sig = Get-AuthenticodeSignature -LiteralPath $item.FullName; if ($sig.SignerCertificate) { $signer = ('{0}: {1}' -f $sig.Status, $sig.SignerCertificate.Subject) } else { $signer = [string]$sig.Status } } catch { }
    $known = $KnownPresentMon[$toolSha]
    Write-Output ("Capture tool : {0} (version {1}); {2}" -f $item.Name, $ver, $(if ($known) { "matches $known" } else { 'NOT the release this script was written against (2.6.0); signature: ' + $signer }))
    $admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    if (-not $admin) { Write-Output 'NOTE: this PowerShell is not running as administrator. PresentMon normally needs that; trying anyway.' }

    # PresentMon 1.x takes single-dash options, 2.x double-dash.
    if ($major -lt 2) { $argLine = '-process_name {0} -output_file "{1}" -timed {2} -terminate_after_timed -stop_existing_session -no_top' -f $Process, $csv, $Seconds }
    else { $argLine = '--process_name {0} --output_file "{1}" --timed {2} --terminate_after_timed --stop_existing_session --no_console_stats' -f $Process, $csv, $Seconds }

    Write-Output ''
    Write-Output ("Switch to the game now. Recording starts in {0} s and lasts {1} s. One beep = started, two beeps = finished." -f $Countdown, $Seconds)
    if ($Countdown -gt 0) { Start-Sleep -Seconds $Countdown }
    try { [Console]::Beep(880, 250) } catch { }
    $so = Join-Path $runDir 'presentmon_stdout.txt'; $se = Join-Path $runDir 'presentmon_stderr.txt'
    $p = Start-Process -FilePath $item.FullName -ArgumentList $argLine -NoNewWindow -PassThru -RedirectStandardOutput $so -RedirectStandardError $se
    $null = $p.Handle
    $timedOut = $false
    if (-not $p.WaitForExit(($Seconds + 45) * 1000)) { $timedOut = $true; try { $p.Kill() } catch { } }
    try { [Console]::Beep(880, 150); [Console]::Beep(880, 150) } catch { }
    $capture.tool = $item.Name
    $capture.tool_version = $ver
    $capture.tool_sha256 = $toolSha
    $capture.tool_signature = $signer
    $capture.command = ('{0} {1}' -f $item.Name, $argLine)
    $capture.seconds_requested = $Seconds
    $capture.exit_code = $(if ($timedOut) { 'killed after timeout' } else { [string]$p.ExitCode })
}

$checkLines = @('CAPTURE UNUSABLE: the tool wrote no file')
$checkCode = 1
if (Test-Path -LiteralPath $csv) {
    $capture.file = 'capture.csv'
    $capture.sha256 = Get-Sha256 $csv
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $checkLines = @(& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'Compare-Bench.ps1') -CheckRun $csv -Process $Process 2>&1 | ForEach-Object { "$_" })
    $checkCode = $LASTEXITCODE
    $ErrorActionPreference = $old
}
$capture.usable = ($checkCode -eq 0)
$capture.check = ($checkLines -join ' | ')

$doc = [ordered]@{
    schema   = 1
    id       = $runId
    label    = $Label
    scene    = $Scene
    note     = $Note
    created  = (Get-Date).ToString('s')
    machine  = $machine
    power    = $power
    game     = [ordered]@{ build_id = $dl.BuildId; running = $gameRunning; process_started = $gameStarted; command_line = $gameCmd; addons_search_path = $searchPath; gameinfo_sha256 = $gameInfoSha }
    settings = [ordered]@{ video_file = $videoFile; video_sha256 = $videoSha; video_copy = $(if ($videoFile) { 'video.txt' } else { $null }); resolution = $resolution; render_scale = $renderScale; vsync = $vsync; fps_max = $fpsMax }
    paks     = @($paks)
    capture  = $capture
}
[IO.File]::WriteAllText((Join-Path $runDir 'run.json'), ($doc | ConvertTo-Json -Depth 6), (New-Object Text.UTF8Encoding($false)))

Write-Output ''
Write-Output ("Run stored: {0}" -f $runDir)
foreach ($l in $checkLines) { Write-Output $l }
if (-not $capture.usable) {
    if ($mode -eq 'presentmon') { Write-Output 'If the file is missing or empty: open PowerShell as administrator, make sure the game window was in front, and look at presentmon_stderr.txt in the run folder.' }
    Write-Result $false "run $runId stored but its capture is not usable; Compare-Bench.ps1 will leave it out"
    exit 1
}

# how many usable runs this label and scene have on this machine
$n = 0
foreach ($d in @(Get-ChildItem -LiteralPath $RunsDir -Directory | Where-Object { $_.Name -notlike '_*' })) {
    $jp = Join-Path $d.FullName 'run.json'
    if (-not (Test-Path -LiteralPath $jp)) { continue }
    try {
        $j = Get-Content -LiteralPath $jp -Raw | ConvertFrom-Json
        if ($j.label -eq $Label -and $j.scene -eq $Scene -and $j.machine.name -eq $machine.name -and $j.capture.usable) { $n++ }
    } catch { continue }
}
Write-Result $true ("run {0} stored: label {1}, scene {2}. Usable '{1}' runs for this scene on this machine: {3} (a verdict needs 3 per label)." -f $runId, $Label, $Scene, $n)
Write-Output 'When both labels have their runs: scripts\Compare-Bench.ps1'
exit 0
