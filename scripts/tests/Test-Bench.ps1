<#
.SYNOPSIS
  Checks the benchmark scripts with made-up capture files whose right answer is known.

.DESCRIPTION
  Writes synthetic captures in the PresentMon 1.x layout (msBetweenPresents), the PresentMon 2.x
  --v2_metrics layout (FrameTime), the PresentMon 2.6.0 default layout (MsBetweenPresents) and a bare
  one-column layout, then checks that Compare-Bench.ps1
  reports a clear difference, reports "no measurable difference" for noise, refuses a verdict with too few
  runs, survives malformed files, and refuses runs that are not comparable. Also checks that
  Start-Benchmark.ps1 -Import records the real installed state and refuses a label that does not match it.

  Everything is written under bench\runs\_selftest\ (ignored by git, skipped by Compare-Bench.ps1) and
  removed at the end unless -Keep is given. Nothing in the game folder is written.
  Prints PASS/FAIL lines; exit code 0 only if all pass.
#>
[CmdletBinding()]
param([switch]$Keep)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path (Split-Path -Parent $PSScriptRoot) 'DeadlockCommon.psm1') -Force

$root = Get-ProjectRoot
$scripts = Join-Path $root 'scripts'
$selftest = Join-Path $root 'bench\runs\_selftest'
$scratch = Join-Path $selftest ([guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Force -Path $scratch | Out-Null
$script:fails = 0
function Check { param([bool]$Ok, [string]$Message) Write-Result $Ok $Message; if (-not $Ok) { $script:fails++ } }

# ---- synthetic captures ----------------------------------------------------------------------
$Headers = @{
    # PresentMon 1.x
    pm1    = 'Application,ProcessID,SwapChainAddress,Runtime,SyncInterval,PresentFlags,Dropped,TimeInSeconds,msInPresentAPI,msBetweenPresents,AllowsTearing,PresentMode,msUntilRenderComplete,msUntilDisplayed,msBetweenDisplayChange,msUntilRenderStart,msGPUActive,msGPUVideoActive,msSinceInput'
    # PresentMon 2.x with --v2_metrics (FrameTime, as in CsvOutput.cpp of v2.6.0)
    pm2old = 'Application,ProcessID,SwapChainAddress,PresentRuntime,SyncInterval,PresentFlags,AllowsTearing,PresentMode,CPUStartTime,FrameTime,CPUBusy,CPUWait,GPULatency,GPUTime,GPUBusy,GPUWait,DisplayLatency,DisplayedTime,AnimationError,AnimationTime,AllInputToPhotonLatency,ClickToPhotonLatency'
    # PresentMon 2.6.0 default, columns as documented in its README-ConsoleApplication.md
    pm2    = 'Application,ProcessID,SwapChainAddress,PresentRuntime,SyncInterval,PresentFlags,AllowsTearing,PresentMode,CPUStartTime,MsCPUBusy,MsCPUWait,MsGPULatency,MsGPUTime,MsGPUBusy,MsGPUWait,DisplayLatency,DisplayedTime,MsAnimationError,AnimationTime,MsClickToPhotonLatency,MsAllInputToPhotonLatency,InstrumentedLatency,MsBetweenPresents,MsInPresentAPI,MsBetweenDisplayChange,MsUntilDisplayed,MsRenderPresentLatency,MsBetweenSimulationStart,MsPCLatency,MsBetweenAppStart'
    # any other tool: one column
    plain  = 'frametime_ms'
}
# One row as a format string: {0} frame time, {1} time stamp, {2} GPU busy time, {3} process, {4} swap chain.
function Get-RowTemplate {
    param([string]$Header)
    $cells = foreach ($n in $Header.Split(',')) {
        switch -Regex ($n) {
            '^Application$' { '{3}'; break }
            '^ProcessID$' { '4242'; break }
            '^SwapChainAddress$' { '{4}'; break }
            '^(Runtime|PresentRuntime)$' { 'DXGI'; break }
            '^PresentMode$' { 'Hardware: Independent Flip'; break }
            '^(msBetweenPresents|FrameTime|MsBetweenAppStart|MsBetweenDisplayChange|DisplayedTime|frametime_ms|MsBetweenSimulationStart)$' { '{0}'; break }
            '^(TimeInSeconds|CPUStartTime|AnimationTime)$' { '{1}'; break }
            '^(msGPUActive|MsGPUBusy|GPUBusy|MsGPUTime|GPUTime)$' { '{2}'; break }
            'PhotonLatency|InstrumentedLatency|PCLatency|msSinceInput' { 'NA'; break }
            default { '0' }
        }
    }
    return ($cells -join ',')
}
function New-Capture {
    param([string]$Path, [string]$Format, [double]$MeanMs, [int]$Seed, [double]$Seconds = 22, [switch]$OtherApps, [string]$App = 'deadlock.exe')
    $inv = [Globalization.CultureInfo]::InvariantCulture
    $rng = New-Object System.Random($Seed)
    $tpl = Get-RowTemplate $Headers[$Format]
    $sb = New-Object System.Text.StringBuilder
    [void]$sb.AppendLine($Headers[$Format])
    $n = [int]($Seconds * 1000 / $MeanMs)
    $t = 0.0
    for ($i = 0; $i -lt $n; $i++) {
        $ft = $MeanMs + ($rng.NextDouble() - 0.5) * 1.6
        if ($i % 50 -eq 25) { $ft += $MeanMs * 1.5 }                  # a hitch every 50th frame
        $t += $ft
        $fs = $ft.ToString('F4', $inv)
        if ($i -eq 0 -and $Format -eq 'pm2') { $fs = 'NA' }           # first frame has no predecessor
        [void]$sb.AppendLine([string]::Format($tpl, $fs, ($t / 1000).ToString('F6', $inv), ($ft * 0.8).ToString('F4', $inv), $App, '0x000001F2A0B0C0D0'))
        if ($OtherApps) {
            # the desktop compositor, and a second small swap chain of the game: neither may count
            if ($i % 3 -eq 0) { [void]$sb.AppendLine([string]::Format($tpl, '16.6667', ($t / 1000).ToString('F6', $inv), '1.0000', 'dwm.exe', '0x000001F2FFFF0000')) }
            if ($i % 50 -eq 0) { [void]$sb.AppendLine([string]::Format($tpl, '0.5000', ($t / 1000).ToString('F6', $inv), '0.1000', 'deadlock.exe', '0x000001F2EEEE0000')) }
        }
    }
    [IO.File]::WriteAllText($Path, $sb.ToString(), [Text.Encoding]::ASCII)
}
function New-Run {
    param([string]$Case, [string]$Id, [string]$Label, [string]$Format = 'pm1', [double]$MeanMs = 10, [int]$Seed = 1,
        [string]$Settings = ('A' * 64), [string]$Build = '100', [string]$Session = '2026-01-01T10:00:00', [string]$FpsMax = '400', [string]$GameInfo = ('D' * 64),
        [double]$Seconds = 22, [switch]$OtherApps, [switch]$NoJson, [string]$CsvName = 'capture.csv', [string]$RawText)
    $d = Join-Path (Join-Path $scratch $Case) $Id
    New-Item -ItemType Directory -Force -Path $d | Out-Null
    $csv = Join-Path $d $CsvName
    if ($PSBoundParameters.ContainsKey('RawText')) { [IO.File]::WriteAllText($csv, $RawText, [Text.Encoding]::ASCII) }
    else { New-Capture -Path $csv -Format $Format -MeanMs $MeanMs -Seed $Seed -Seconds $Seconds -OtherApps:$OtherApps }
    if ($NoJson) { return }
    $paks = @()
    if ($Label -like 'mod*') { $paks = @([ordered]@{ name = 'pak06_dir.vpk'; bytes = 1; sha256 = ('C' * 64) }) }
    $doc = [ordered]@{
        schema = 1; id = $Id; label = $Label; scene = 'hero'
        machine = [ordered]@{ name = 'TESTBOX' }
        power = [ordered]@{ line = 'Online'; plan = 'Balanced' }
        game = [ordered]@{ build_id = $Build; process_started = $Session; gameinfo_sha256 = $GameInfo }
        settings = [ordered]@{ video_sha256 = $Settings; fps_max = $FpsMax }
        paks = $paks
        capture = [ordered]@{ file = $CsvName; usable = $true }
    }
    [IO.File]::WriteAllText((Join-Path $d 'run.json'), ($doc | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding($false)))
}
# Three stock and three mod runs (or as many as there are values), two game sessions per label.
function New-Case {
    param([string]$Case, [double[]]$Stock, [double[]]$Mod, [string]$StockFormat = 'pm1', [string]$ModFormat = 'pm1',
        [string]$ModSettings = ('A' * 64), [string]$ModBuild = '100', [string]$FpsMax = '400', [string]$ModFpsMax, [switch]$OtherApps)
    if (-not $ModFpsMax) { $ModFpsMax = $FpsMax }
    for ($i = 0; $i -lt $Stock.Length; $i++) {
        New-Run -Case $Case -Id ('20260101_10000{0}_stock' -f $i) -Label stock -Format $StockFormat -MeanMs $Stock[$i] -Seed (100 + $i) -Session ('2026-01-01T10:0{0}:00' -f ($i % 2)) -FpsMax $FpsMax -OtherApps:$OtherApps
    }
    for ($i = 0; $i -lt $Mod.Length; $i++) {
        New-Run -Case $Case -Id ('20260101_11000{0}_mod' -f $i) -Label mod -Format $ModFormat -MeanMs $Mod[$i] -Seed (200 + $i) -Session ('2026-01-01T11:0{0}:00' -f ($i % 2)) -Settings $ModSettings -Build $ModBuild -FpsMax $ModFpsMax -OtherApps:$OtherApps
    }
}
function Invoke-Script {
    param([string]$Script, [string[]]$Arguments)
    $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $lines = @(& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $scripts $Script) @Arguments 2>&1 | ForEach-Object { "$_" })
    $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    return [pscustomobject]@{ Code = $code; Lines = $lines; Text = ($lines -join "`n") }
}
function Invoke-Compare {
    param([string]$Case, [string[]]$More = @())
    return (Invoke-Script 'Compare-Bench.ps1' (@('-RunsDir', (Join-Path $scratch $Case), '-ReportsDir', (Join-Path $scratch ($Case + '_reports'))) + $More))
}
$Crash = 'At line:|CategoryInfo|Exception'

Write-Output "Synthetic runs in $scratch"

# 1. clear difference, PresentMon 1.x layout, with other processes in the file
New-Case -Case clear -Stock 10.0, 10.1, 9.9 -Mod 8.5, 8.6, 8.4 -OtherApps
$r = Invoke-Compare clear
$pct = 0.0
if ($r.Text -match 'VERDICT hero/TESTBOX average frame time: mod is FASTER by [\d.]+ ms \(([\d.]+)%\)') { $pct = [double]::Parse($Matches[1], [Globalization.CultureInfo]::InvariantCulture) }
Check ($r.Code -eq 0 -and $pct -gt 13 -and $pct -lt 17) ("clear difference (PresentMon 1.x columns): mod reported FASTER by about 15% (got {0}%, exit {1})" -f $pct, $r.Code)
Check ($r.Text -match 'VERDICT hero/TESTBOX 1% low FPS: mod is FASTER') 'clear difference: 1% low FPS also reported better'
$stockAvg = 0.0
if ($r.Text -match '(?m)^stock\s+3\s+([\d.]+)') { $stockAvg = [double]::Parse($Matches[1], [Globalization.CultureInfo]::InvariantCulture) }
Check ($stockAvg -gt 10.1 -and $stockAvg -lt 10.5) ("only the game's own frames are counted, not dwm.exe or a second swap chain (stock average {0} ms)" -f $stockAvg)
$rep = @(Get-ChildItem -LiteralPath (Join-Path $scratch 'clear_reports') -Filter '*.md' -ErrorAction SilentlyContinue)
$repOk = $false
if ($rep.Count -eq 1) {
    $txt = Get-Content -LiteralPath $rep[0].FullName -Raw
    $repOk = $true
    foreach ($d in Get-ChildItem -LiteralPath (Join-Path $scratch 'clear') -Directory) { if ($txt -notmatch [regex]::Escape($d.Name)) { $repOk = $false } }
    if ($txt -notmatch 'mod is FASTER') { $repOk = $false }
}
Check $repOk 'a report file is written and lists all six runs and the verdict'

# 2. clear difference the other way, PresentMon 2.x --v2_metrics layout (FrameTime)
New-Case -Case slower -Stock 10.0, 10.1, 9.9 -Mod 11.5, 11.6, 11.4 -StockFormat pm2old -ModFormat pm2old
$r = Invoke-Compare slower
Check ($r.Code -eq 0 -and $r.Text -match 'average frame time: mod is SLOWER by') ("a slower mod is reported SLOWER (PresentMon 2.x FrameTime column; exit {0})" -f $r.Code)

# 3. noise only, PresentMon 2.6.0 default layout (MsBetweenPresents)
New-Case -Case noise -Stock 10.00, 10.20, 9.90 -Mod 10.05, 9.95, 10.15 -StockFormat pm2 -ModFormat pm2
$r = Invoke-Compare noise
Check ($r.Code -eq 0 -and $r.Text -match 'average frame time: no measurable difference' -and $r.Text -notmatch 'average frame time: mod is') ("noise only is reported as no measurable difference (PresentMon 2.x MsBetweenPresents column; exit {0})" -f $r.Code)
Check ($r.Text -match '(?m)^stock\s+3\s.*\s80%\s*$') 'GPU busy share is read from the PresentMon 2.x capture (80% in the synthetic data)'

# 4. too few runs
New-Case -Case fewruns -Stock 10.0, 10.1 -Mod 8.5, 8.6, 8.4
$r = Invoke-Compare fewruns
Check ($r.Code -eq 2 -and $r.Text -match 'NOT ENOUGH RUNS' -and $r.Text -notmatch 'is FASTER|is SLOWER|no measurable') ("two stock runs give no verdict, only NOT ENOUGH RUNS (exit {0})" -f $r.Code)

# 5. malformed captures must be named and left out, never crash the comparison
New-Case -Case malformed -Stock 10.0, 10.1, 9.9 -Mod 8.5, 8.6
New-Run -Case malformed -Id 20260101_120001_mod -Label mod -RawText "this is not a capture file`r`n<html>404</html>`r`n1;2;3`r`n"
New-Run -Case malformed -Id 20260101_120002_mod -Label mod -RawText ''
New-Run -Case malformed -Id 20260101_120003_mod -Label mod -RawText ($Headers['pm1'] + "`r`n" + (((1..300) | ForEach-Object { 'deadlock.exe,4242,0x1,DXGI,0,512,0,NA,NA,NA' }) -join "`r`n") + "`r`n")
New-Run -Case malformed -Id 20260101_120004_mod -Label mod -Format pm1 -MeanMs 8.5 -Seed 7 -Seconds 0.2
New-Run -Case malformed -Id 20260101_120005_mod -Label mod -Format pm1 -MeanMs 8.5 -Seed 8 -Seconds 6
New-Run -Case malformed -Id 20260101_120006_mod -Label mod -RawText ($Headers['pm1'] + "`r`n" + (((1..300) | ForEach-Object { 'dwm.exe,900,0x1,DXGI,0,512,0,1.0,0.1,16.6667' }) -join "`r`n") + "`r`n")
$r = Invoke-Compare malformed
$unusable = @($r.Lines | Where-Object { $_ -match 'UNUSABLE' }).Count
Check ($r.Code -eq 2 -and $unusable -eq 6 -and $r.Text -match 'NOT ENOUGH RUNS' -and $r.Text -notmatch $Crash) ("six malformed captures (not a CSV, empty, no numbers, 20 frames, 6 seconds, wrong process) are each reported UNUSABLE and nothing crashes (found {0}, exit {1})" -f $unusable, $r.Code)
Check ($r.Text -match 'no frames from deadlock.exe; the file has: dwm.exe') 'a capture of the wrong process says which processes it holds'

# 6. settings changed between stock and mod
New-Case -Case settings -Stock 10.0, 10.1, 9.9 -Mod 8.5, 8.6, 8.4 -ModSettings ('B' * 64)
$r = Invoke-Compare settings
Check ($r.Code -eq 2 -and $r.Text -match 'NOT COMPARABLE: the game video settings changed' -and $r.Text -notmatch 'is FASTER') ("different video settings between stock and mod block the verdict (exit {0})" -f $r.Code)
$r = Invoke-Compare settings @('-AllowSettingsChange')
Check ($r.Code -eq 0 -and $r.Text -match 'average frame time: mod is FASTER' -and $r.Text -match 'NOTE: -AllowSettingsChange') ("-AllowSettingsChange compares them anyway and says so (exit {0})" -f $r.Code)

# 7. game updated between stock and mod
New-Case -Case build -Stock 10.0, 10.1, 9.9 -Mod 8.5, 8.6, 8.4 -ModBuild '101'
$r = Invoke-Compare build
Check ($r.Code -eq 2 -and $r.Text -match 'NOT COMPARABLE: the game was updated') ("a game update between stock and mod blocks the verdict (exit {0})" -f $r.Code)

# 7b. frame-rate limit: changed between labels, and reached
New-Case -Case fpsmax -Stock 10.0, 10.1, 9.9 -Mod 8.5, 8.6, 8.4 -FpsMax '400' -ModFpsMax '0'
$r = Invoke-Compare fpsmax
Check ($r.Code -eq 2 -and $r.Text -match 'NOT COMPARABLE: the frame-rate limit \(fps_max\) changed') ("a changed fps_max between stock and mod blocks the verdict (exit {0})" -f $r.Code)
New-Case -Case capped -Stock 10.00, 10.02, 9.98 -Mod 10.01, 9.99, 10.03 -FpsMax '98'
$r = Invoke-Compare capped
Check ($r.Code -eq 0 -and $r.Text -match 'average frame time: no measurable difference' -and $r.Text -match 'NOTE: the "stock" runs average 97 FPS, which is the frame-rate limit') ("runs sitting at the fps_max limit are pointed out (exit {0})" -f $r.Code)

# 7c. gameinfo.gi changed between labels (for example a convar block added)
New-Case -Case gameinfo -Stock 10.0, 10.1, 9.9 -Mod 8.5, 8.6
New-Run -Case gameinfo -Id 20260101_110002_mod -Label mod -MeanMs 8.4 -Seed 202 -GameInfo ('E' * 64)
$r = Invoke-Compare gameinfo
Check ($r.Code -eq 2 -and $r.Text -match 'NOT COMPARABLE: gameinfo.gi') ("a changed gameinfo.gi between runs blocks the verdict (exit {0})" -f $r.Code)

# 8. stock captured with one tool version, mod with another
New-Case -Case mixed -Stock 10.0, 10.1, 9.9 -Mod 8.5, 8.6, 8.4 -StockFormat pm1 -ModFormat pm2old
$r = Invoke-Compare mixed
Check ($r.Code -eq 2 -and $r.Text -match 'NOT COMPARABLE: the runs use different frame-time columns') ("mixing PresentMon 1.x and 2.x FrameTime captures blocks the verdict (exit {0})" -f $r.Code)

# 9. bare folders: a CSV from any tool, no run.json, label taken from the folder name
$i = 0
foreach ($m in 10.0, 10.1, 9.9) { $i++; New-Run -Case bare -Id "stock_$i" -Label stock -Format plain -MeanMs $m -Seed (300 + $i) -NoJson -CsvName 'export from some tool.csv' }
$i = 0
foreach ($m in 8.5, 8.6, 8.4) { $i++; New-Run -Case bare -Id "mod_$i" -Label mod -Format plain -MeanMs $m -Seed (400 + $i) -NoJson -CsvName 'export from some tool.csv' }
$r = Invoke-Compare bare
Check ($r.Code -eq 0 -and $r.Text -match 'average frame time: mod is FASTER' -and $r.Text -match 'NOTE: 6 run\(s\) have no run.json') ("a folder with just a one-column CSV is enough to analyse, and the missing run.json is pointed out (exit {0})" -f $r.Code)

# 10. the numbers themselves: 990 frames of 10 ms and 10 frames of 50 ms
$tpl = Get-RowTemplate $Headers['pm1']
$sb = New-Object System.Text.StringBuilder
[void]$sb.AppendLine($Headers['pm1'])
for ($i = 0; $i -lt 1000; $i++) {
    $ft = '10.0000'
    if ($i % 100 -eq 50) { $ft = '50.0000' }
    [void]$sb.AppendLine([string]::Format($tpl, $ft, '0.0', '8.0000', 'deadlock.exe', '0x1'))
}
$exactDir = Join-Path $scratch 'exact'
New-Item -ItemType Directory -Force -Path $exactDir | Out-Null
[IO.File]::WriteAllText((Join-Path $exactDir 'capture.csv'), $sb.ToString(), [Text.Encoding]::ASCII)
$r = Invoke-Script 'Compare-Bench.ps1' @('-CheckRun', $exactDir, '-MinSeconds', '5')
$want = 'CAPTURE OK: 1000 frames, 10.4 s, avg 10.40 ms (96.2 FPS), median 10.00 ms, p95 10.00 ms, p99 10.40 ms, 1% low 20.0 FPS, 0.1% low 20.0 FPS, column msBetweenPresents (PresentMon 1.x)'
Check ($r.Code -eq 0 -and $r.Text.Trim() -eq $want) ("known frame times give the hand-calculated numbers (got: {0})" -f $r.Text.Trim())

# 11. Start-Benchmark.ps1 -Import against the real installed state (read-only)
$dl = $null
try { $dl = Get-DeadlockPaths } catch { }
if (-not $dl) {
    Write-Output 'SKIP: Deadlock is not installed here, Start-Benchmark.ps1 not exercised'
} else {
    function Get-AddonsListing { if (Test-Path -LiteralPath $dl.Addons) { return (@(Get-ChildItem -LiteralPath $dl.Addons -File | Sort-Object Name | ForEach-Object { '{0}|{1}|{2}' -f $_.Name, $_.Length, $_.LastWriteTimeUtc.Ticks }) -join ';') } else { return '' } }
    $before = Get-AddonsListing
    $pakCount = 0
    if (Test-Path -LiteralPath $dl.Addons) { $pakCount = @(Get-ChildItem -LiteralPath $dl.Addons -Filter '*.vpk' -File).Count }
    $right = 'stock'; $wrong = 'mod'
    if ($pakCount -gt 0) { $right = 'mod'; $wrong = 'stock' }
    $sbRuns = Join-Path $scratch 'startbench'
    $sample = Join-Path $scratch 'sample capture.csv'
    New-Capture -Path $sample -Format pm2 -MeanMs 10 -Seed 9

    $r = Invoke-Script 'Start-Benchmark.ps1' @('-StateOnly', '-RunsDir', $sbRuns)
    Check ($r.Code -eq 0 -and $r.Text -match 'Paks in game' -and -not (Test-Path -LiteralPath $sbRuns)) ("-StateOnly prints the state and stores nothing (exit {0})" -f $r.Code)

    $r = Invoke-Script 'Start-Benchmark.ps1' @('-Label', $wrong, '-Scene', 'selftest', '-Import', $sample, '-RunsDir', $sbRuns)
    Check ($r.Code -eq 1 -and $r.Text -match 'FAIL: label' -and -not (Test-Path -LiteralPath $sbRuns)) ("with {0} pak(s) installed, label '{1}' is refused and nothing is stored (exit {2})" -f $pakCount, $wrong, $r.Code)

    $r = Invoke-Script 'Start-Benchmark.ps1' @('-Label', $right, '-Scene', 'selftest', '-Import', $sample, '-RunsDir', $sbRuns)
    if ($r.Code -ne 0 -and $r.Text -match 'no addons search path|Restart the game') {
        Write-Output ("SKIP: the current game state does not allow a '{0}' run ({1})" -f $right, (@($r.Lines | Where-Object { $_ -match '^FAIL' }) -join ' '))
    } else {
        $ok = $false; $detail = "exit $($r.Code)"
        $dirs = @(Get-ChildItem -LiteralPath $sbRuns -Directory -ErrorAction SilentlyContinue)
        if ($r.Code -eq 0 -and $dirs.Count -eq 1 -and $dirs[0].Name -match ('^\d{8}_\d{6}_' + $right + '$')) {
            $j = Get-Content -LiteralPath (Join-Path $dirs[0].FullName 'run.json') -Raw | ConvertFrom-Json
            $shaOk = (@($j.paks | Where-Object { $_ -and $_.sha256 -notmatch '^[0-9A-F]{64}$' }).Count -eq 0)
            $ok = ($j.label -eq $right) -and ($j.scene -eq 'selftest') -and (@($j.paks | Where-Object { $_ }).Count -eq $pakCount) -and $shaOk -and
                ($j.game.build_id -eq $dl.BuildId) -and ($j.machine.name -eq $env:COMPUTERNAME) -and $j.capture.usable -and
                ($j.capture.sha256 -eq (Get-Sha256 $sample)) -and ((Get-Sha256 (Join-Path $dirs[0].FullName 'capture.csv')) -eq (Get-Sha256 $sample))
            $detail = "paks recorded: $(@($j.paks | Where-Object { $_ }).Count), settings hash: $($j.settings.video_sha256)"
            Check ([bool]($j.settings.video_sha256 -match '^[0-9A-F]{64}$') -and (Test-Path -LiteralPath (Join-Path $dirs[0].FullName 'video.txt'))) 'the game video settings file is hashed and a copy kept in the run folder'
        }
        Check $ok ("-Import stores the capture byte for byte with a run.json naming label, paks with SHA-256, build and machine ({0})" -f $detail)
    }
    # The capture path, with a stand-in for PresentMon: a batch file that writes a sample capture to the
    # --output_file / -output_file it is given. The "game" is this PowerShell, which is certainly running.
    $fakeDir = Join-Path $scratch 'faketool'
    New-Item -ItemType Directory -Force -Path $fakeDir | Out-Null
    New-Capture -Path (Join-Path $fakeDir 'sample.csv') -Format pm2 -MeanMs 10 -Seed 11 -App 'powershell.exe'
    $bat = "@echo off`r`nsetlocal`r`nset ""HERE=%~dp0""`r`n:loop`r`nif ""%~1""=="""" goto done`r`nif ""%~1""==""--output_file"" set ""OUT=%~2""`r`nif ""%~1""==""-output_file"" set ""OUT=%~2""`r`nshift`r`ngoto loop`r`n:done`r`ncopy /y ""%HERE%sample.csv"" ""%OUT%"" >nul`r`necho stand-in capture tool wrote %OUT%`r`nexit /b 0`r`n"
    foreach ($v in @(@('PresentMon-2.6.0-x64.cmd', '--process_name powershell.exe --output_file ', '--timed 10 --terminate_after_timed'), @('PresentMon-1.10.0-x64.cmd', '-process_name powershell.exe -output_file ', ' -timed 10 -terminate_after_timed'))) {
        $fake = Join-Path $fakeDir $v[0]
        [IO.File]::WriteAllText($fake, $bat, [Text.Encoding]::ASCII)
        $capRuns = Join-Path $scratch ('capture_' + $v[0].Substring(11, 1))
        $r = Invoke-Script 'Start-Benchmark.ps1' @('-Label', $right, '-Scene', 'selftest', '-PresentMon', $fake, '-Process', 'powershell.exe', '-Seconds', '10', '-Countdown', '0', '-RunsDir', $capRuns)
        if ($r.Code -ne 0 -and $r.Text -match 'no addons search path|Restart the game') {
            Write-Output ("SKIP: capture path with {0}: the current state does not allow a '{1}' run" -f $v[0], $right)
            continue
        }
        $ok = $false; $detail = "exit $($r.Code)"
        $dirs = @(Get-ChildItem -LiteralPath $capRuns -Directory -ErrorAction SilentlyContinue)
        if ($r.Code -eq 0 -and $dirs.Count -eq 1) {
            $j = Get-Content -LiteralPath (Join-Path $dirs[0].FullName 'run.json') -Raw | ConvertFrom-Json
            $detail = $j.capture.command
            $single = ($v[0] -like 'PresentMon-1*')
            $ok = ($j.capture.source -eq 'presentmon') -and $j.capture.usable -and $j.capture.command.Contains($v[1]) -and $j.capture.command.Contains($v[2]) -and
                ($single -eq (-not $j.capture.command.Contains('--'))) -and $j.game.running -and
                ((Get-Content -LiteralPath (Join-Path $dirs[0].FullName 'presentmon_stdout.txt') -Raw) -match 'stand-in capture tool wrote') -and
                ((Get-Sha256 (Join-Path $dirs[0].FullName 'capture.csv')) -eq (Get-Sha256 (Join-Path $fakeDir 'sample.csv')))
        }
        Check $ok ("capture with a stand-in for {0}: right option style, capture and tool output kept in the run folder ({1})" -f ($v[0] -replace '-x64\.cmd$', ''), $detail)
    }
    Check ((Get-AddonsListing) -eq $before) "the game's addons folder is exactly as it was"
}

if (-not $Keep) {
    Remove-Item -LiteralPath $scratch -Recurse -Force
    if (@(Get-ChildItem -LiteralPath $selftest -Force).Count -eq 0) { Remove-Item -LiteralPath $selftest -Force }
}
Write-Output ''
if ($script:fails -eq 0) { Write-Output 'ALL PASS'; exit 0 }
Write-Output ("{0} check(s) FAILED" -f $script:fails)
exit 1
