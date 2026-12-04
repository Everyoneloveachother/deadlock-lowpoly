<#
.SYNOPSIS
  Reads the measurement runs under bench\runs and prints stock versus mod as a plain table, with a verdict
  that says whether the difference is larger than the run-to-run noise. Writes bench\reports\<id>.md.

.DESCRIPTION
  Read-only except for the report file. Needs no Python and no game install.

  A run is one folder under bench\runs holding a capture CSV (capture.csv, or the only .csv in the folder)
  and normally a run.json written by Start-Benchmark.ps1. A folder without run.json is still analysed if
  its name ends in the label (for example "stock_1", "mod_2"); its settings then cannot be proven.

  Capture formats understood (column names are matched without regard to case):
    PresentMon 1.x, and 2.x --v1_metrics   msBetweenPresents
    PresentMon 2.6.0 default               MsBetweenPresents
    PresentMon 2.x --v2_metrics            FrameTime
    anything else                          frametime_ms, FrameTimeMs, frametime, or name one with -Column
  The first of these found in the file is used; all runs of one comparison must use the same one.
  Rows are limited to the game's process when the file has an Application column.

  Numbers per run: average, median, 95th and 99th percentile frame time (ms); average FPS;
  1% low and 0.1% low FPS = the average of the slowest 1% / 0.1% of frames, written as FPS.
  Runs are compared only inside one machine and one scene.

  Verdict: needs at least 3 usable runs per label. A difference counts only if (a) every run of one label
  is on the same side of every run of the other and (b) the difference of the means is larger than the
  noise (95% two-sided Welch test on the per-run values). Otherwise the answer is "no measurable difference".

  Exit code: 0 = every comparison gave a verdict; 2 = a comparison could not be made (too few runs, runs
  not comparable, nothing to compare); 1 = the script itself failed.

.EXAMPLE
  .\Compare-Bench.ps1
  .\Compare-Bench.ps1 -Scene hero
  .\Compare-Bench.ps1 -Exclude 20261203_141500_stock
  .\Compare-Bench.ps1 -Baseline stock -Candidate stock_lowshadows -AllowSettingsChange
  .\Compare-Bench.ps1 -CheckRun ..\bench\runs\20261203_141500_stock
#>
[CmdletBinding()]
param(
    [string]$RunsDir,
    [string]$ReportsDir,
    [string]$Baseline = 'stock',
    [string]$Candidate = 'mod',
    [string]$Scene,
    [string[]]$Exclude = @(),
    [string]$Process = 'deadlock.exe',
    [string]$Column,
    [double]$MinSeconds = 20,
    [switch]$AllowSettingsChange,
    [string]$CheckRun,
    [switch]$NoReport
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
# Numbers are always written with a decimal point, whatever the Windows region is.
[Threading.Thread]::CurrentThread.CurrentCulture = [Globalization.CultureInfo]::InvariantCulture
Import-Module (Join-Path $PSScriptRoot 'DeadlockCommon.psm1') -Force

$MinRuns = 3
$FrameColumns = @('MsBetweenPresents', 'FrameTime', 'MsBetweenAppStart', 'frametime_ms', 'FrameTimeMs', 'frametime')
$GpuColumns = @('MsGPUBusy', 'GPUBusy', 'msGPUActive')
# Two-sided 95% Student t, index = degrees of freedom (1..30).
$T95 = @(0, 12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131,
    2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042)

# ---- reading one capture file ---------------------------------------------------------------
function Read-Capture {
    param([string]$Path, [string]$ProcessName, [string]$ForceColumn)
    $res = [pscustomobject]@{ Ok = $false; Error = ''; Column = ''; Format = 'other'; Frames = $null; GpuBusyMs = $null }
    $lines = $null
    try { $lines = [IO.File]::ReadAllLines($Path) } catch { $res.Error = 'cannot read the file: ' + $_.Exception.Message; return $res }
    $h = -1
    for ($i = 0; $i -lt $lines.Length; $i++) { if ($lines[$i].Trim().Length -gt 0) { $h = $i; break } }
    if ($h -lt 0) { $res.Error = 'the file is empty'; return $res }

    $names = @($lines[$h].Split(',') | ForEach-Object { $_.Trim().Trim('"') })
    $idx = @{}      # PowerShell hashtables ignore case, which is what we want here
    for ($i = 0; $i -lt $names.Count; $i++) { if ($names[$i] -and -not $idx.ContainsKey($names[$i])) { $idx[$names[$i]] = $i } }

    $ci = -1
    if ($ForceColumn) {
        if ($idx.ContainsKey($ForceColumn)) { $ci = $idx[$ForceColumn] }
        else { $res.Error = "column '$ForceColumn' is not in the file"; return $res }
    } else {
        foreach ($c in $script:FrameColumns) { if ($idx.ContainsKey($c)) { $ci = $idx[$c]; break } }
    }
    if ($ci -lt 0) {
        $first = $lines[$h]; if ($first.Length -gt 70) { $first = $first.Substring(0, 70) + '...' }
        $res.Error = 'no frame-time column (looked for ' + ($script:FrameColumns -join ', ') + "); first line: $first"
        return $res
    }
    $res.Column = $names[$ci]
    if ($names -ccontains 'msBetweenPresents') { $res.Format = 'PresentMon 1.x' }
    elseif ($idx.ContainsKey('PresentRuntime')) { $res.Format = 'PresentMon 2.x' }

    $ai = -1
    foreach ($c in 'Application', 'ProcessName') { if ($idx.ContainsKey($c)) { $ai = $idx[$c]; break } }
    $si = -1
    if ($idx.ContainsKey('SwapChainAddress')) { $si = $idx['SwapChainAddress'] }
    $gi = -1
    foreach ($c in $script:GpuColumns) { if ($idx.ContainsKey($c)) { $gi = $idx[$c]; break } }

    $want = $ProcessName.ToLowerInvariant()
    $inv = [Globalization.CultureInfo]::InvariantCulture
    $style = [Globalization.NumberStyles]::Float
    $apps = @{}; $chains = @{}; $gpuSum = @{}; $gpuN = @{}
    $rows = 0; $bad = 0; $v = 0.0; $g = 0.0
    for ($i = $h + 1; $i -lt $lines.Length; $i++) {
        $line = $lines[$i]
        if ($line.Length -eq 0) { continue }
        $f = $line.Split(',')
        if ($ai -ge 0) {
            if ($f.Length -le $ai) { continue }
            $app = $f[$ai].Trim().Trim('"').ToLowerInvariant()
            if ($apps.ContainsKey($app)) { $apps[$app] = $apps[$app] + 1 } else { $apps[$app] = 1 }
            if ($app -ne $want) { continue }
        }
        $rows++
        if ($f.Length -le $ci) { $bad++; continue }
        if (-not [double]::TryParse($f[$ci].Trim().Trim('"'), $style, $inv, [ref]$v)) { $bad++; continue }
        if ($v -le 0 -or [double]::IsNaN($v) -or [double]::IsInfinity($v)) { $bad++; continue }
        $chain = ''
        if ($si -ge 0 -and $f.Length -gt $si) { $chain = $f[$si] }
        if (-not $chains.ContainsKey($chain)) {
            $chains[$chain] = New-Object 'System.Collections.Generic.List[double]'
            $gpuSum[$chain] = 0.0; $gpuN[$chain] = 0
        }
        $chains[$chain].Add($v)
        if ($gi -ge 0 -and $f.Length -gt $gi -and [double]::TryParse($f[$gi].Trim().Trim('"'), $style, $inv, [ref]$g)) {
            $gpuSum[$chain] = $gpuSum[$chain] + $g; $gpuN[$chain] = $gpuN[$chain] + 1
        }
    }

    if ($ai -ge 0 -and $rows -eq 0) {
        $seen = @($apps.Keys | Sort-Object | ForEach-Object { '{0} ({1})' -f $_, $apps[$_] })
        if ($seen.Count -eq 0) { $res.Error = 'the file has a header but no readable rows' }
        else { $res.Error = "no frames from $ProcessName; the file has: " + ($seen -join ', ') }
        return $res
    }
    if ($chains.Count -eq 0) { $res.Error = "no readable frame times in column '$($res.Column)' ($bad of $rows rows unreadable)"; return $res }
    # A game presents through one swap chain; if the file has more, the busiest one is the game view.
    $best = $null
    foreach ($k in $chains.Keys) { if ($null -eq $best -or $chains[$k].Count -gt $chains[$best].Count) { $best = $k } }
    $frames = $chains[$best].ToArray()
    if ($frames.Length -lt 100) { $res.Error = "only $($frames.Length) usable frames"; return $res }
    if ($bad -gt 0.05 * $rows) { $res.Error = "$bad of $rows rows have no readable frame time"; return $res }
    if ($gpuN[$best] -gt 0) { $res.GpuBusyMs = $gpuSum[$best] / $gpuN[$best] }
    $res.Frames = $frames
    $res.Ok = $true
    return $res
}

# ---- statistics -----------------------------------------------------------------------------
function Get-Percentile {
    param([double[]]$Sorted, [double]$P)
    $n = $Sorted.Length
    if ($n -eq 1) { return $Sorted[0] }
    $pos = ($P / 100.0) * ($n - 1)
    $lo = [int][Math]::Floor($pos)
    $hi = [Math]::Min($lo + 1, $n - 1)
    return $Sorted[$lo] + ($pos - $lo) * ($Sorted[$hi] - $Sorted[$lo])
}
function Get-LowFps {
    param([double[]]$Sorted, [double]$Fraction)
    $n = $Sorted.Length
    $k = [int][Math]::Ceiling([Math]::Round($n * $Fraction, 6))
    if ($k -lt 1) { $k = 1 }
    $s = 0.0
    for ($i = $n - $k; $i -lt $n; $i++) { $s += $Sorted[$i] }
    return 1000.0 / ($s / $k)
}
function Get-FrameStats {
    param([double[]]$Frames)
    $sorted = [double[]]$Frames.Clone()
    [Array]::Sort($sorted)
    $sum = 0.0
    foreach ($x in $sorted) { $sum += $x }
    $avg = $sum / $sorted.Length
    return [pscustomobject]@{
        Frames   = $sorted.Length
        Seconds  = $sum / 1000.0
        AvgMs    = $avg
        MedianMs = Get-Percentile $sorted 50
        P95Ms    = Get-Percentile $sorted 95
        P99Ms    = Get-Percentile $sorted 99
        AvgFps   = 1000.0 / $avg
        Low1Fps  = Get-LowFps $sorted 0.01
        Low01Fps = Get-LowFps $sorted 0.001
    }
}
function Get-Mean { param([double[]]$X) $s = 0.0; foreach ($v in $X) { $s += $v }; return $s / $X.Length }
function Get-Variance {
    param([double[]]$X)
    if ($X.Length -lt 2) { return 0.0 }
    $m = Get-Mean $X; $s = 0.0
    foreach ($v in $X) { $s += ($v - $m) * ($v - $m) }
    return $s / ($X.Length - 1)
}
# B minus A, and whether that is more than the run-to-run noise.
function Test-Difference {
    param([double[]]$A, [double[]]$B)
    $ma = Get-Mean $A; $mb = Get-Mean $B
    $qa = (Get-Variance $A) / $A.Length; $qb = (Get-Variance $B) / $B.Length
    $df = $A.Length + $B.Length - 2
    $den = 0.0
    if ($A.Length -gt 1) { $den += $qa * $qa / ($A.Length - 1) }
    if ($B.Length -gt 1) { $den += $qb * $qb / ($B.Length - 1) }
    if ($den -gt 0) { $df = [Math]::Floor(($qa + $qb) * ($qa + $qb) / $den) }
    if ($df -lt 1) { $df = 1 }
    $t = 1.96
    if ($df -le 30) { $t = $script:T95[[int]$df] }
    $noise = $t * [Math]::Sqrt($qa + $qb)
    $minA = ($A | Measure-Object -Minimum).Minimum; $maxA = ($A | Measure-Object -Maximum).Maximum
    $minB = ($B | Measure-Object -Minimum).Minimum; $maxB = ($B | Measure-Object -Maximum).Maximum
    $overlap = -not (($maxB -lt $minA) -or ($minB -gt $maxA))
    $diff = $mb - $ma
    $pct = 0.0
    if ($ma -ne 0) { $pct = 100.0 * $diff / $ma }
    return [pscustomobject]@{
        MeanA = $ma; MeanB = $mb; Diff = $diff; Pct = $pct; Noise = $noise; Overlap = $overlap
        Measurable = (([Math]::Abs($diff) -gt $noise) -and (-not $overlap))
    }
}

# ---- reading one run folder -----------------------------------------------------------------
function Get-Prop {
    param($Obj, [string]$Path)
    $cur = $Obj
    foreach ($p in $Path.Split('.')) {
        if ($null -eq $cur) { return $null }
        $m = $cur.PSObject.Properties[$p]
        if ($null -eq $m) { return $null }
        $cur = $m.Value
    }
    return $cur
}
function Find-CaptureFile {
    param([string]$Dir, $Json)
    $named = Get-Prop $Json 'capture.file'
    if ($named) { $p = Join-Path $Dir $named; if (Test-Path -LiteralPath $p) { return $p } }
    $p = Join-Path $Dir 'capture.csv'
    if (Test-Path -LiteralPath $p) { return $p }
    $all = @(Get-ChildItem -LiteralPath $Dir -Filter '*.csv' -File)
    if ($all.Count -eq 1) { return $all[0].FullName }
    return $null
}
function Read-Run {
    param([IO.DirectoryInfo]$Dir)
    $run = [pscustomobject]@{
        Id = $Dir.Name; Label = ''; Scene = '(not recorded)'; Machine = '(not recorded)'; HasJson = $false
        SettingsSha = $null; FpsMax = $null; GameInfoSha = $null; Build = $null; PakSig = $null; PowerLine = $null; PowerPlan = $null; Session = $null
        CaptureFile = $null; CaptureSha = ''; Usable = $false; Reason = ''; Column = ''; Format = ''; Stats = $null; GpuPct = $null
    }
    $json = $null
    $jp = Join-Path $Dir.FullName 'run.json'
    if (Test-Path -LiteralPath $jp) {
        try { $json = Get-Content -LiteralPath $jp -Raw | ConvertFrom-Json } catch { $run.Reason = 'run.json cannot be read'; return $run }
        $run.HasJson = $true
        $run.Label = [string](Get-Prop $json 'label')
        $s = Get-Prop $json 'scene'; if ($s) { $run.Scene = [string]$s }
        $m = Get-Prop $json 'machine.name'; if ($m) { $run.Machine = [string]$m }
        $run.SettingsSha = Get-Prop $json 'settings.video_sha256'
        $run.FpsMax = Get-Prop $json 'settings.fps_max'
        $run.GameInfoSha = Get-Prop $json 'game.gameinfo_sha256'
        $run.Build = Get-Prop $json 'game.build_id'
        $run.Session = Get-Prop $json 'game.process_started'
        $run.PowerLine = Get-Prop $json 'power.line'
        $run.PowerPlan = Get-Prop $json 'power.plan'
        $paks = Get-Prop $json 'paks'
        $run.PakSig = (@($paks | Where-Object { $_ } | ForEach-Object { '{0}:{1}' -f $_.name, $_.sha256 } | Sort-Object) -join ' ')
    } else {
        # No run.json: take the label from the folder name ("stock_1", "20261203_141500_mod").
        $n = $Dir.Name.ToLowerInvariant()
        if ($n -match '^\d{8}_\d{6}_(.+)$') { $n = $Matches[1] }
        $n = $n -replace '[_\- ]+\d+$', ''
        if ($n -match '((?:stock|mod)(?:_[a-z0-9]+)*)$') { $run.Label = $Matches[1] }
    }
    if (-not $run.Label) { $run.Reason = 'no run.json, and the folder name does not end in stock or mod'; return $run }

    $cap = Find-CaptureFile $Dir.FullName $json
    if (-not $cap) { $run.Reason = 'no capture file (expected capture.csv, or exactly one .csv)'; return $run }
    $run.CaptureFile = $cap
    $run.CaptureSha = Get-Sha256 $cap
    $c = Read-Capture -Path $cap -ProcessName $script:Process -ForceColumn $script:Column
    $run.Column = $c.Column; $run.Format = $c.Format
    if (-not $c.Ok) { $run.Reason = $c.Error; return $run }
    $run.Stats = Get-FrameStats $c.Frames
    if ($null -ne $c.GpuBusyMs) { $run.GpuPct = 100.0 * $c.GpuBusyMs / $run.Stats.AvgMs }
    if ($run.Stats.Seconds -lt $script:MinSeconds) {
        $run.Reason = ('capture is only {0:F1} s long (minimum {1})' -f $run.Stats.Seconds, $script:MinSeconds)
        return $run
    }
    $run.Usable = $true
    return $run
}

# ---- single-run check (used by Start-Benchmark.ps1) -----------------------------------------
if ($CheckRun) {
    if (-not (Test-Path -LiteralPath $CheckRun)) { Write-Output "CAPTURE UNUSABLE: not found: $CheckRun"; exit 1 }
    $item = Get-Item -LiteralPath $CheckRun
    $file = $item.FullName
    if ($item.PSIsContainer) {
        $file = Find-CaptureFile $item.FullName $null
        if (-not $file) { Write-Output 'CAPTURE UNUSABLE: no capture file (expected capture.csv, or exactly one .csv)'; exit 1 }
    }
    $c = Read-Capture -Path $file -ProcessName $Process -ForceColumn $Column
    if (-not $c.Ok) { Write-Output ('CAPTURE UNUSABLE: ' + $c.Error); exit 1 }
    $s = Get-FrameStats $c.Frames
    $line = 'CAPTURE OK: {0} frames, {1:F1} s, avg {2:F2} ms ({3:F1} FPS), median {4:F2} ms, p95 {5:F2} ms, p99 {6:F2} ms, 1% low {7:F1} FPS, 0.1% low {8:F1} FPS, column {9} ({10})' -f `
        $s.Frames, $s.Seconds, $s.AvgMs, $s.AvgFps, $s.MedianMs, $s.P95Ms, $s.P99Ms, $s.Low1Fps, $s.Low01Fps, $c.Column, $c.Format
    Write-Output $line
    if ($s.Seconds -lt $MinSeconds) { Write-Output ('CAPTURE TOO SHORT: {0:F1} s, Compare-Bench wants at least {1} s' -f $s.Seconds, $MinSeconds); exit 1 }
    exit 0
}

# ---- load every run -------------------------------------------------------------------------
if (-not $RunsDir) { $RunsDir = Join-Path (Get-ProjectRoot) 'bench\runs' }
if (-not $ReportsDir) { $ReportsDir = Join-Path (Get-ProjectRoot) 'bench\reports' }
$Exclude = @($Exclude | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })

$out = New-Object 'System.Collections.Generic.List[string]'
function Say { param([string]$Text = '') $script:out.Add($Text); Write-Output $Text }

if (-not (Test-Path -LiteralPath $RunsDir)) { Write-Output "No runs folder: $RunsDir"; exit 2 }
$runs = @()
$leftOut = @()
foreach ($d in @(Get-ChildItem -LiteralPath $RunsDir -Directory | Where-Object { $_.Name -notlike '_*' } | Sort-Object Name)) {
    if ($Exclude -contains $d.Name) { $leftOut += [pscustomobject]@{ Id = $d.Name; Reason = 'left out with -Exclude' }; continue }
    $r = Read-Run $d
    if ($Scene -and $r.Scene -ne $Scene) { continue }
    if (-not $r.Label) { $leftOut += [pscustomobject]@{ Id = $r.Id; Reason = $r.Reason }; continue }
    $runs += $r
}

Say ('Stock versus mod: baseline "{0}", candidate "{1}". Frame times in milliseconds, lower is better; FPS higher is better.' -f $Baseline, $Candidate)
Say ('Runs folder: {0}' -f $RunsDir)
Say ('1% low / 0.1% low = average of the slowest 1% / 0.1% of frames, written as FPS.')
if ($runs.Count -eq 0) { Say 'No runs found.' }

$verdicts = 0; $blocked = 0
$groups = @($runs | Group-Object { $_.Machine + ' | scene ' + $_.Scene } | Sort-Object Name)
foreach ($grp in $groups) {
    $tag = '{0}/{1}' -f $grp.Group[0].Scene, $grp.Group[0].Machine
    Say ''
    Say ('=== Machine {0} ===' -f $grp.Name)

    # every run, one line each
    Say ('{0,-34} {1,-10} {2,7} {3,6} {4,8} {5,8} {6,8} {7,8} {8,8} {9,8} {10,9}' -f 'run', 'label', 'frames', 'secs', 'avg ms', 'median', 'p95 ms', 'p99 ms', 'avg FPS', '1% low', '0.1% low')
    foreach ($r in @($grp.Group | Sort-Object Label, Id)) {
        if ($r.Usable) {
            $s = $r.Stats
            Say ('{0,-34} {1,-10} {2,7} {3,6:F1} {4,8:F2} {5,8:F2} {6,8:F2} {7,8:F2} {8,8:F1} {9,8:F1} {10,9:F1}' -f $r.Id, $r.Label, $s.Frames, $s.Seconds, $s.AvgMs, $s.MedianMs, $s.P95Ms, $s.P99Ms, $s.AvgFps, $s.Low1Fps, $s.Low01Fps)
        } else {
            Say ('{0,-34} {1,-10} UNUSABLE: {2}' -f $r.Id, $r.Label, $r.Reason)
        }
    }

    # per label
    $labels = @($grp.Group | ForEach-Object { $_.Label } | Sort-Object -Unique)
    $order = @(@($Baseline, $Candidate) | Where-Object { $labels -contains $_ }) + @($labels | Where-Object { $_ -ne $Baseline -and $_ -ne $Candidate })
    $byLabel = @{}
    Say ''
    Say ('{0,-10} {1,4} {2,8} {3,8} {4,8} {5,8} {6,8} {7,8} {8,9}  {9,-34} {10}' -f 'label', 'runs', 'avg ms', 'median', 'p95 ms', 'p99 ms', 'avg FPS', '1% low', '0.1% low', 'run-to-run spread of avg ms', 'GPU busy')
    foreach ($lab in $order) {
        $u = @($grp.Group | Where-Object { $_.Label -eq $lab -and $_.Usable })
        $byLabel[$lab] = $u
        if ($u.Count -eq 0) { Say ('{0,-10} {1,4} no usable runs' -f $lab, 0); continue }
        $avg = [double[]]@($u | ForEach-Object { $_.Stats.AvgMs })
        $mean = Get-Mean $avg
        $spread = 'one run, no spread'
        if ($u.Count -gt 1) {
            $sd = [Math]::Sqrt((Get-Variance $avg))
            $spread = '{0:F2}..{1:F2}, sd {2:F2} ({3:F1}%)' -f ($avg | Measure-Object -Minimum).Minimum, ($avg | Measure-Object -Maximum).Maximum, $sd, (100.0 * $sd / $mean)
        }
        $gpu = 'n/a'
        $gp = @($u | Where-Object { $null -ne $_.GpuPct } | ForEach-Object { $_.GpuPct })
        if ($gp.Count -gt 0) { $gpu = '{0:F0}%' -f (Get-Mean ([double[]]$gp)) }
        Say ('{0,-10} {1,4} {2,8:F2} {3,8:F2} {4,8:F2} {5,8:F2} {6,8:F1} {7,8:F1} {8,9:F1}  {9,-34} {10}' -f $lab, $u.Count, $mean,
            (Get-Mean ([double[]]@($u | ForEach-Object { $_.Stats.MedianMs }))), (Get-Mean ([double[]]@($u | ForEach-Object { $_.Stats.P95Ms }))),
            (Get-Mean ([double[]]@($u | ForEach-Object { $_.Stats.P99Ms }))), (Get-Mean ([double[]]@($u | ForEach-Object { $_.Stats.AvgFps }))),
            (Get-Mean ([double[]]@($u | ForEach-Object { $_.Stats.Low1Fps }))), (Get-Mean ([double[]]@($u | ForEach-Object { $_.Stats.Low01Fps }))), $spread, $gpu)
    }

    # stock versus mod
    $haveA = @($grp.Group | Where-Object { $_.Label -eq $Baseline }).Count
    $haveB = @($grp.Group | Where-Object { $_.Label -eq $Candidate }).Count
    Say ''
    if ($haveA -eq 0 -or $haveB -eq 0) {
        Say ('No comparison here: this scene has {0} "{1}" run(s) and {2} "{3}" run(s).' -f $haveA, $Baseline, $haveB, $Candidate)
        continue
    }
    $a = @($byLabel[$Baseline]); $b = @($byLabel[$Candidate])
    $both = @($a) + @($b)
    $why = $null
    if ($a.Count -lt $MinRuns -or $b.Count -lt $MinRuns) {
        $why = 'NOT ENOUGH RUNS: a verdict needs at least {0} usable runs per label; have {1}={2}, {3}={4}.' -f $MinRuns, $Baseline, $a.Count, $Candidate, $b.Count
    }
    if (-not $why) {
        $cols = @($both | ForEach-Object { $_.Column.ToLowerInvariant() } | Sort-Object -Unique)
        if ($cols.Count -gt 1) { $why = 'NOT COMPARABLE: the runs use different frame-time columns (' + ($cols -join ', ') + '). Capture all runs with the same tool, or pass -Column.' }
    }
    if (-not $why -and -not $AllowSettingsChange) {
        $sh = @($both | Where-Object { $_.SettingsSha } | ForEach-Object { $_.SettingsSha } | Sort-Object -Unique)
        if ($sh.Count -gt 1) { $why = 'NOT COMPARABLE: the game video settings changed between runs (' + $sh.Count + ' different video.txt hashes). Measure again with identical settings.' }
        $fm = @($both | Where-Object { $_.FpsMax } | ForEach-Object { [string]$_.FpsMax } | Sort-Object -Unique)
        if (-not $why -and $fm.Count -gt 1) { $why = 'NOT COMPARABLE: the frame-rate limit (fps_max) changed between runs (' + ($fm -join ', ') + '). Measure again with one limit.' }
        $gi = @($both | Where-Object { $_.GameInfoSha } | ForEach-Object { $_.GameInfoSha } | Sort-Object -Unique)
        if (-not $why -and $gi.Count -gt 1) { $why = 'NOT COMPARABLE: gameinfo.gi (search paths, convars) changed between runs. Leave it alone between stock and mod; only the paks may differ.' }
    }
    if (-not $why) {
        $bl = @($both | Where-Object { $_.Build } | ForEach-Object { $_.Build } | Sort-Object -Unique)
        if ($bl.Count -gt 1) { $why = 'NOT COMPARABLE: the game was updated between runs (builds ' + ($bl -join ', ') + '). Measure both labels again on one build.' }
    }
    if (-not $why) {
        foreach ($pair in @(@($Baseline, $a), @($Candidate, $b))) {
            $sig = @($pair[1] | Where-Object { $_.HasJson } | ForEach-Object { $_.PakSig } | Sort-Object -Unique)
            if ($sig.Count -gt 1) { $why = 'NOT COMPARABLE: the "' + $pair[0] + '" runs were made with different sets of paks installed.' }
        }
    }
    if ($why) {
        Say ('VERDICT {0}: {1}' -f $tag, $why)
        $blocked++
        continue
    }

    Say ('{0} versus {1} ({1} minus {0}). "noise" is the smallest difference the run-to-run spread lets us trust.' -f $Baseline, $Candidate)
    Say ('{0,-20} {1,9} {2,9} {3,20} {4,9}' -f 'metric', $Baseline, $Candidate, 'difference', 'noise')
    $metrics = @(
        @('average frame time', 'ms', 'AvgMs', $true),
        @('p99 frame time', 'ms', 'P99Ms', $true),
        @('1% low FPS', 'FPS', 'Low1Fps', $false)
    )
    $lines = @()
    foreach ($m in $metrics) {
        $prop = $m[2]
        $t = Test-Difference ([double[]]@($a | ForEach-Object { $_.Stats.$prop })) ([double[]]@($b | ForEach-Object { $_.Stats.$prop }))
        $d = '{0:+0.00;-0.00;0.00} {1} ({2:+0.0;-0.0;0.0}%)' -f $t.Diff, $m[1], $t.Pct
        Say ('{0,-20} {1,9:F2} {2,9:F2} {3,20} {4,9:F2}' -f $m[0], $t.MeanA, $t.MeanB, $d, $t.Noise)
        if ($t.Measurable) {
            $word = 'SLOWER'
            if (($t.Diff -lt 0) -eq $m[3]) { $word = 'FASTER' }
            $lines += ('VERDICT {0} {1}: {2} is {3} by {4:F2} {5} ({6:F1}%), more than the run-to-run noise ({7:F2} {5}).' -f $tag, $m[0], $Candidate, $word, [Math]::Abs($t.Diff), $m[1], [Math]::Abs($t.Pct), $t.Noise)
        } elseif ($t.Overlap) {
            $lines += ('VERDICT {0} {1}: no measurable difference ({2}; the {3} and {4} runs overlap).' -f $tag, $m[0], $d, $Baseline, $Candidate)
        } else {
            $lines += ('VERDICT {0} {1}: no measurable difference ({2}; within the run-to-run noise of {3:F2} {4}).' -f $tag, $m[0], $d, $t.Noise, $m[1])
        }
    }
    foreach ($l in $lines) { Say $l }
    $verdicts++

    # things that weaken the result without blocking it
    foreach ($pair in @(@($Baseline, $a), @($Candidate, $b))) {
        $sess = @($pair[1] | Where-Object { $_.Session } | ForEach-Object { $_.Session } | Sort-Object -Unique)
        if ($sess.Count -eq 1) { Say ('NOTE: all "{0}" runs come from one game session; restart-to-restart variation is not covered. See docs\BENCH.md (stock, mod, stock, mod).' -f $pair[0]) }
    }
    foreach ($pair in @(@($Baseline, $a), @($Candidate, $b))) {
        $cap = 0.0
        $capText = @($pair[1] | Where-Object { $_.FpsMax } | ForEach-Object { [string]$_.FpsMax } | Select-Object -First 1)
        if ($capText.Count -eq 1 -and [double]::TryParse($capText[0], [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$cap) -and $cap -gt 0) {
            $fps = Get-Mean ([double[]]@($pair[1] | ForEach-Object { $_.Stats.AvgFps }))
            if ($fps -ge 0.97 * $cap) { Say ('NOTE: the "{0}" runs average {1:F0} FPS, which is the frame-rate limit (fps_max {2}). At the limit a difference cannot show; this scene is too light for this machine.' -f $pair[0], $fps, $capText[0]) }
        }
    }
    $noJson = @($both | Where-Object { -not $_.HasJson })
    if ($noJson.Count -gt 0) { Say ('NOTE: {0} run(s) have no run.json, so identical settings, paks and game build are not proven for them.' -f $noJson.Count) }
    if ($AllowSettingsChange) { Say 'NOTE: -AllowSettingsChange was given; the video settings were not required to be identical.' }
    if (@($both | Where-Object { $_.PowerLine -eq 'Offline' }).Count -gt 0) { Say 'NOTE: at least one run was made on battery power.' }
    if (@($both | Where-Object { $_.PowerLine } | ForEach-Object { $_.PowerLine } | Sort-Object -Unique).Count -gt 1) { Say 'NOTE: the runs differ in mains/battery state.' }
    if (@($both | Where-Object { $_.PowerPlan } | ForEach-Object { $_.PowerPlan } | Sort-Object -Unique).Count -gt 1) { Say 'NOTE: the runs were made under different Windows power plans.' }
    $secs = [double[]]@($both | ForEach-Object { $_.Stats.Seconds })
    if ((($secs | Measure-Object -Maximum).Maximum) -gt 1.15 * (($secs | Measure-Object -Minimum).Minimum)) { Say 'NOTE: the captures differ in length by more than 15%.' }
}

if ($leftOut.Count -gt 0) {
    Say ''
    foreach ($l in $leftOut) { Say ('Left out: {0} ({1})' -f $l.Id, $l.Reason) }
}
if ($verdicts -eq 0 -and $blocked -eq 0) {
    Say ''
    Say ('VERDICT: NOTHING TO COMPARE: no scene has runs for both "{0}" and "{1}".' -f $Baseline, $Candidate)
}

# ---- report ---------------------------------------------------------------------------------
if (-not $NoReport) {
    New-Item -ItemType Directory -Force -Path $ReportsDir | Out-Null
    $base = '{0}_{1}_vs_{2}' -f (Get-Date -Format 'yyyyMMdd_HHmmss'), $Baseline, $Candidate
    $id = $base; $k = 1
    while (Test-Path -LiteralPath (Join-Path $ReportsDir "$id.md")) { $k++; $id = "${base}_$k" }
    $md = New-Object 'System.Collections.Generic.List[string]'
    $md.Add("# Benchmark comparison $id")
    $md.Add('')
    $md.Add(('Made by `scripts\Compare-Bench.ps1` on {0}. Baseline `{1}`, candidate `{2}`.' -f (Get-Date -Format 'yyyy-MM-dd HH:mm'), $Baseline, $Candidate))
    $md.Add('These are measured frame times. Triangle counts are kept elsewhere and are not evidence of speed.')
    $md.Add('')
    $md.Add('## Result')
    $md.Add('')
    $md.Add('```text')
    foreach ($l in $out) { $md.Add($l) }
    $md.Add('```')
    $md.Add('')
    $md.Add('## Runs read')
    $md.Add('')
    $md.Add('| Run | Label | Scene | Machine | Used | Frame-time column | Capture SHA-256 |')
    $md.Add('|---|---|---|---|---|---|---|')
    foreach ($r in $runs) {
        $used = 'yes'
        if (-not $r.Usable) { $used = 'no: ' + $r.Reason }
        $md.Add(('| {0} | {1} | {2} | {3} | {4} | {5} | {6} |' -f $r.Id, $r.Label, $r.Scene, $r.Machine, $used, $r.Column, $r.CaptureSha))
    }
    foreach ($l in $leftOut) { $md.Add(('| {0} |  |  |  | no: {1} |  |  |' -f $l.Id, $l.Reason)) }
    $md.Add('')
    $md.Add('## How the numbers are made')
    $md.Add('')
    $md.Add('- One frame time per presented frame of `' + $Process + '`, taken from the capture file as it is. Nothing is smoothed or trimmed.')
    $md.Add('- 1% low and 0.1% low: the average of the slowest 1% / 0.1% of frames in a run, written as FPS.')
    $md.Add('- Per label, each number is the mean over the usable runs. Spread: lowest..highest and standard deviation of the per-run average.')
    $md.Add("- A difference is reported only with at least $MinRuns usable runs per label, when the runs of the two labels do not overlap")
    $md.Add('  and the difference of the means exceeds the noise (95% two-sided Welch test on the per-run values).')
    $path = Join-Path $ReportsDir "$id.md"
    [IO.File]::WriteAllLines($path, $md, (New-Object Text.UTF8Encoding($false)))
    Write-Output ''
    Write-Output "Report: $path"
}

if ($blocked -gt 0 -or $verdicts -eq 0) { exit 2 }
exit 0
