# Prompt for a session on the laptop (paste everything below the line)

---

You are setting up my weak laptop to measure my private Deadlock low-poly mod against the stock game. The
mod is built on my desktop; this laptop only installs it and measures. You build nothing here.

## What is already decided

- I approve one download: `PresentMon-2.6.0-x64.exe`, 980,320 bytes, from
  `https://github.com/GameTechDev/PresentMon/releases/download/v2.6.0/PresentMon-2.6.0-x64.exe`
  (Intel's GameTechDev repository). Its SHA-256 must be
  `b2a706bc6ad475749e3b7e3409263aa1e6906d45bdcf993f6dbc0f660188f1af`. If the size or hash differs, delete it,
  stop and tell me. Ask me before any other download.
- The project folder is `C:\DeadlockModding`. I put it there myself from the private GitHub repository
  `Everyoneloveachother/deadlock-lowpoly` (Code > Download ZIP while signed in, unpacked so that
  `C:\DeadlockModding\scripts` exists; or a git clone). It includes the release paks in `out\release`.
  If `C:\DeadlockModding\scripts\Start-Benchmark.ps1` is missing, stop and ask me.
- Read `C:\DeadlockModding\CLAUDE.md` (hard rules) and `C:\DeadlockModding\docs\BENCH.md` (the measuring
  procedure) first. Where this prompt and those files disagree, the hard rules in `CLAUDE.md` win.

## Rules

- Write only inside `C:\DeadlockModding` and the game's `game\citadel\addons\` folder. `gameinfo.gi` is
  changed only by running `scripts\Patch-GameInfo.ps1`, never by hand or by any other means.
- Never touch the game's `maps\` folder or any `pak01_*.vpk`.
- Do not edit the scripts. If one fails, show me its exact output and stop; fixes are made on the desktop.
- This laptop has no Python, Blender or Counter-Strike 2 tools and needs none. Do not install them.
  `Get-ModState.ps1`, `Build-Hero.ps1`, `Make-Hero.ps1` and `Promote-Build.ps1` do not work here; do not run them.
- Windows PowerShell 5.1: no `&&`, no ternary. Run scripts as
  `powershell.exe -NoProfile -ExecutionPolicy Bypass -File <script>`.
- Do not start, stop or play the game yourself. I do the playing; you tell me what to do and run the scripts.
- Do not sign in anywhere, change game or Windows settings, or change Steam settings.

## Setup, in this order

1. Check that Deadlock is installed (Steam app 1422450) and that I have started it once and reached the main
   menu, so its settings files exist. If not, tell me and wait.
2. Run `scripts\Start-Benchmark.ps1 -StateOnly` and show me its output: machine, graphics, power, game build,
   settings, paks. Tell me if it warns about battery, vertical sync or a missing settings file.
3. Download PresentMon as approved above into `C:\DeadlockModding\tools\presentmon\` and check size and hash.
   Do not run it by itself; `Start-Benchmark.ps1` runs it.
4. Run `scripts\tests\Test-Bench.ps1`. It must end with `ALL PASS`. If not, show me the failing lines and stop.
5. With the game closed, run `scripts\Patch-GameInfo.ps1 -WhatIf`, show me what it would do, then run it
   without `-WhatIf`. This adds the addons search path. It must be done **before** the stock measurements and
   not touched again afterwards, because stock and mod runs must differ only in the paks.
6. Run `scripts\Install-Mods.ps1 -Source ..\out\release -WhatIf` from `C:\DeadlockModding\scripts`. It must say
   the paks match `release.json` and end with a dry-run PASS. Do not install yet: the stock session comes first.
7. PresentMon needs an administrator PowerShell. Check whether your shell is elevated. If it is not, give me
   the exact commands to paste into an administrator PowerShell window for every capture.

## Then measure, following `docs\BENCH.md`

- First the 15-minute dry run of section 4: I walk through the three scenes in Play > Sandbox, and we fill in
  the scene card in `docs\BENCH.md` (my player hero, the real hero names from `dump_hero_names`, whether the ten
  dummies stand in view, the `getpos` line for the crowd view). Several console lines in that file are marked
  unverified; correct the file with what really works here.
- Then one capture, to see that the real PresentMon output is read: it must end with `CAPTURE OK` and `PASS`.
  This is the first time the scripts meet the real tool. If the capture is reported unusable, show me the
  message and the first two lines of `capture.csv`, and stop.
- Then the stock session, the mod session and `Compare-Bench.ps1`, exactly as section 4 says: three captures
  per scene and label. Laptop plugged in, same power plan, hands off during each capture.
- If a control fails (the `base` scene shows a difference with only hero paks installed), say so plainly; do
  not explain it away.

## When you are done, tell me

- What was set up and what each check printed (PASS or FAIL lines as they are).
- Anything in `docs\BENCH.md` that turned out wrong and how you corrected it.
- The verdict lines of `Compare-Bench.ps1` and the path of the report in `bench\reports\`.
- What to copy back to the desktop: `C:\DeadlockModding\bench\runs`, `C:\DeadlockModding\bench\reports` and the
  corrected `docs\BENCH.md`.
- What was not done or not verified.
