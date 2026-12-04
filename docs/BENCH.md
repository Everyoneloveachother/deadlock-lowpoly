# Measuring stock versus mod

Written 2026-12-03 for game build 27071638. The purpose: find out, with numbers, whether the mod makes the game
faster on the **weak laptop**, and where the next hour of work should go. The desktop is only for rehearsing the
procedure: it is so fast that it may sit at its frame-rate limit, where no difference can show.

Nothing here has been run against the live game yet. Lines marked **(unverified)** were taken from the community
wiki or from command names found inside this build's program files; check them in the first dry run (section 4)
and correct this page.

## 1. Tools

| Script | What it does |
|---|---|
| `scripts\Start-Benchmark.ps1` | Stores one run in `bench\runs\<date_time>_<label>\`: the raw capture, a copy of the game's `video.txt`, and `run.json` (paks with SHA-256, game build, settings hash, machine, mains/battery). Refuses a label that does not match what is installed. Never touches the game. |
| `scripts\Compare-Bench.ps1` | Reads all runs, prints the table and the verdict, writes `bench\reports\<id>.md` with the exact runs used. |
| `scripts\tests\Test-Bench.ps1` | Self-test with made-up captures. Run it once on the laptop; it must end with `ALL PASS`. |

Run them from a PowerShell window opened **as administrator** in `C:\DeadlockModding\scripts`:
`powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-Benchmark.ps1 -Label stock -Scene hero`

**Capture tool: Intel PresentMon, console application. Not downloaded; needs your approval.**
- File: `PresentMon-2.6.0-x64.exe`, 980,320 bytes (0.93 MB), released 2026-09-21.
- Source: `https://github.com/GameTechDev/PresentMon/releases/download/v2.6.0/PresentMon-2.6.0-x64.exe`
  (Intel's official repository; release page `https://github.com/GameTechDev/PresentMon/releases/tag/v2.6.0`).
- SHA-256 as published by GitHub: `b2a706bc6ad475749e3b7e3409263aa1e6906d45bdcf993f6dbc0f660188f1af`.
  `Start-Benchmark.ps1` prints whether your file matches it.
- Not the 170 MB `.msi` on the same page (that installs a service and an overlay; not needed).
- Put the exe in `tools\presentmon\` on each machine. It only listens to Windows' own frame events; it adds
  nothing to the game. It is used here in the Sandbox only, never in a match.

Any other tool works too: capture to a CSV yourself, then `Start-Benchmark.ps1 -Label mod -Scene hero -Import <file.csv>`
straight after the capture. Columns read: `msBetweenPresents` (PresentMon 1.x), `MsBetweenPresents` (2.6.0 default),
`FrameTime` (2.x with `--v2_metrics`), or `frametime_ms`; `-Column <name>` for anything else.

## 2. Keep constant (every run of one comparison)

- Laptop **plugged in**, same Windows power plan, battery saver off. Let it sit 5 minutes after boot.
- Same resolution and the same game video settings. Do not open the settings screen between runs.
  Vertical sync off. The frame-rate limit (`fps_max`) the same, and high enough that the game is not sitting on it.
- Same game build: if Steam updates Deadlock in the middle, start the comparison again.
- `gameinfo.gi` untouched between stock and mod: do **not** run `Patch-GameInfo.ps1` in between. Only the paks differ.
- Close browser, Discord, recorders, overlays, updaters. No downloads running.
- The game window in front and the mouse untouched from the first beep to the double beep. (The game slows itself
  down when it is not the front window.)
- After every game start: 2 minutes in the Sandbox doing the scene once **without** recording (warm-up; discarded
  by simply not capturing it).

The scripts prove most of this: settings hash, `fps_max`, game build, `gameinfo.gi` hash, pak hashes and
mains/battery are stored per run, and `Compare-Bench.ps1` refuses to compare runs where they differ.

## 3. The scenes

All in **Play > Sandbox** (the hero testing mode). The Sandbox runs with cheats on, so the console works:
enable "Dev command console" in the settings once, then **F7** opens it **(unverified: option name and key are
from the wiki)**. Always play the same hero, and one that is **not** modded (for example Abrams), so that your own
character is identical in stock and mod.

| Scene | What is on screen | Capture | Why |
|---|---|---|---|
| `base` | Sandbox right after entering. Do not move, do not touch the mouse. | 60 s | The floor. Also a control: hero paks must make no difference here. |
| `hero` | Same spot, same view, plus ten dummy heroes: the five modded ones, twice. | 60 s | What hero models cost, and what the mod saves. |
| `crowd` | The garden to the left of the spawn, where the two Guardians stand and troopers keep spawning and fighting. | 90 s | What a lane full of troopers costs. Today a control (no trooper pak yet); later the crowd-model comparison. |

**Scene `hero`**, exact sequence: enter the Sandbox, do not move, press F7, paste this line, press Enter, close the
console, wait 10 seconds, capture.

```
citadel_create_unit hero_frank; citadel_create_unit hero_hornet; citadel_create_unit hero_tengu; citadel_create_unit hero_haze; citadel_create_unit hero_warden; citadel_create_unit hero_frank; citadel_create_unit hero_hornet; citadel_create_unit hero_tengu; citadel_create_unit hero_haze; citadel_create_unit hero_warden
```

`citadel_create_unit <name>` "spawns an allied dummy bot in front of the player" (wiki) **(unverified in this
build)**. Names: Victor `hero_frank`, Vindicta `hero_hornet`, Ivy `hero_tengu`, Haze `hero_haze`, Warden
`hero_warden` **(unverified; type `dump_hero_names` in the console to list the real ones)**. If the console line
does not work, use the Sandbox's Testing Tools: "Hero to spawn" + "As Friendly", aimed at the same mark on the
ground each time; that is less exact and the run-to-run spread will show it. `bot_kick_all` removes the dummies.

**Scene `crowd`**, exact sequence: enter the Sandbox, press F7, paste your saved position line (below), close the
console, wait 30 seconds for the troopers to meet, capture 90 seconds.

**Scene card: fill in during the dry run, then never change it.**

| Item | Value |
|---|---|
| Player hero (not modded) | ______ |
| Hero names confirmed with `dump_hero_names` | ______ |
| Do all ten dummies stand in view at the spawn? | ______ |
| `crowd` position line (from `getpos`) | `setpos ___ ___ ___; setang ___ ___ ___` |

For the `crowd` line: walk once to a spot where both Guardians and the place where the troopers meet are on
screen, type `getpos` in the console and copy the line it prints. `setpos`, `setang` and `getpos` exist as command
names in this build **(unverified that they work in Deadlock)**. If they do not: stand at the spawn and turn left
until the garden is centred, and accept a larger spread.

**Can a recorded replay be used instead?** Not yet. Deadlock has match replays (main menu "Watch"; they are saved
as `.dem` files in `game\citadel\replays\`, a folder that does not exist on the desktop, so none was ever
downloaded), and this build contains the command names `playdemo`, `demo_gototick`, `demo_pause` and `timedemo`.
Not established: whether a replay shows the mod's models, whether a replay still plays after the next game update
(the game went from build 27044539 to 27071638 in two days), whether playback can be started at the same moment
with the same camera every time, and a replay only helps if modded heroes were picked in that match. To find out
(10 minutes, your own clicks): download one of your matches in "Watch", play it with the mod installed, look at
the heroes, then try `demo_gototick <number>` in the console. If all three work, a replay becomes scene `replay`
(same tick, same followed player, 60 s) and is the best "repeatable fight" there is. Until then the Sandbox scenes
are the procedure.

## 4. One comparison, step by step

**Dry run first (once, 15 minutes, desktop is fine):** walk through the scenes with nothing recording, fill in the
scene card, then do one `Start-Benchmark.ps1` capture and check it ends with `CAPTURE OK` and `PASS`.

1. Game closed. Look at the state: `Start-Benchmark.ps1 -StateOnly`.
2. **Stock session.** `Uninstall-Mods.ps1` (moves the paks to `parked\<date>\`; nothing is deleted). Start the game,
   Sandbox, 2 minutes warm-up. Then, three times each:
   `Start-Benchmark.ps1 -Label stock -Scene base`, `... -Scene hero`, `... -Scene crowd -Seconds 90`.
   After starting the script, switch to the game within 10 seconds and take your hands off. One beep = recording,
   two beeps = done. Re-enter the Sandbox between scenes so each starts clean. Close the game.
3. **Mod session.** `Install-Mods.ps1 -Source ..\out\release`. Start the game, Sandbox, warm-up. The same three
   scenes, three times each, with `-Label mod`. Close the game.
   On the laptop (no Python) `Install-Mods.ps1` only accepts paks listed in `out\release\release.json`. On the
   desktop, `Promote-Build.ps1 -ListOnly` writes that file for the paks in the release (done 2026-12-03 for the
   five current paks; a promotion rewrites it). Carry `out\release` to the laptop with that file in it.
4. `Compare-Bench.ps1`. It needs at least 3 usable runs per label and scene and says so otherwise.
5. If the verdict is close to the noise, or the report says all runs of a label came from one game session:
   repeat steps 2 and 3 once more (stock, mod, stock, mod) and compare again. More runs make the noise smaller.

A bad run (you moved the mouse, something popped up): leave it out with `Compare-Bench.ps1 -Exclude <run folder name>`.
Runs are never deleted; `bench\runs\` keeps every raw capture.

Time: about 25 minutes per session (start and warm-up 5, `base` 5, `hero` 5, `crowd` 7, switching paks 3), so
**about 50 minutes** for one stock-versus-mod comparison with three scenes, about 30 for the `hero` scene alone,
about 1 h 40 min for the stock-mod-stock-mod version. The laptop loads slower; allow more.

## 5. Reading the result and choosing the next hour

Use the **laptop** report. `stock` rows first (they need no mod at all):

- hero cost = `hero` average ms minus `base` average ms (ten stock heroes).
- crowd cost = `crowd` average ms minus `base` average ms.

| What the report shows | Next hour goes to |
|---|---|
| A control fails: `base` or `crowd` shows stock-versus-mod FASTER or SLOWER while only hero paks are installed | Nothing yet. The measurement is off; find out why first. |
| A NOTE says the runs sit at the frame-rate limit | Nothing decided on this machine. The scene is too light here; the laptop decides. |
| `hero`: mod FASTER by 3% or more (average or 1% low) | **Heroes.** The roster-wide run is justified. A real match shows at most 12 heroes, so expect about this much at best. |
| `hero`: no measurable difference, and hero cost is under 3% of the stock frame | Not heroes (for speed). Ten heroes are too cheap to matter here; go on with heroes only for the look. Look at the next two rows. |
| crowd cost is larger than hero cost and at least 10% of the stock frame | **Crowd models** (troopers). |
| Neither heroes nor crowd cost much; "GPU busy" is 90% or more | **Settings** first (render scale, shadows, effects: the graphics chip is the limit), then **materials**. Test one settings change with labels `stock` and `stock_<name>` and `Compare-Bench.ps1 -Baseline stock -Candidate stock_<name> -AllowSettingsChange`. |
| Neither costs much; "GPU busy" is under 75% | The processor is the limit: fewer objects and fewer **materials** per object (crowd models, world models), not pixel settings. |
| `hero`: mod SLOWER | Stop and report it. Something in the mod's material or model costs more than stock. |

The 3% and 10% lines are a starting rule, not a law. Never act on a difference smaller than twice the "noise"
column. "GPU busy" needs a PresentMon 2.x capture; the 90% / 75% reading is a rule of thumb **(unverified on
this game)**.

## 6. Geometry is not speed

Triangle counts (from the build manifests) say what was removed from a model. Frame times say what the player
gets. Keep them in two separate tables and never turn one into the other: "Haze has 85% fewer triangles" is a
geometry statement; "the hero scene is 4% faster on the laptop, report 20261210_203000_stock_vs_mod" is a
measured one. Only a `bench\reports\` file may be quoted for speed, with its machine and scene.

## 7. Without a download

Checked on the desktop; nothing found that replaces PresentMon.

- **In the game:** this build contains the names `cl_showfps`, `cl_hud_telemetry_frametime_show`,
  `engine_frametime_print_report`, `cl_frametime_summary_report_detailed`, `timedemo`, `benchmark`, `vprof`.
  **(unverified: none was run; some may be disabled in the shipped game.)** An on-screen counter is good for a
  first look, not for 1% lows or run-to-run spread, and leaves no raw file. If `timedemo` works on a replay it would
  be a true no-download benchmark; that depends on the replay questions in section 3.
- **Windows 10:** Game Bar (Win+G) shows FPS on screen, no log. `wpr.exe`, `logman.exe` and `tracerpt.exe` are
  present and can record the same Windows events PresentMon reads, but turning that recording into frame times
  needs PresentMon itself or another download, or our own decoder **(unverified, not recommended)**.
- **Graphics driver software** (AMD on the desktop; unknown on the laptop) can log to CSV, but samples a few times a
  second instead of every frame: usable for the average, not for lows **(unverified)**. Such a CSV can be imported
  if it has one frame time per row.
