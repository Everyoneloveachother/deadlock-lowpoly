# Deadlock performance mod with a RuneScape look (private, single user)

## Context

This is a **performance mod first**. The RuneScape look is what the game ends up looking like once every asset has been cut to a strict cost budget; it is never a reason to add cost. Targets are this desktop (7800X3D, RX 7900 XT, 1440p/240 Hz) and a weak work laptop, where polygon counts, draw calls, texture memory, shadows and particles all cost real frame time. The mod is built here and carried to the laptop by you, for your own use only.

Decisions already made:
- Tools are checked, and any tools we need are built and proven, **before** asset work starts.
- Most of the work is done by Opus sessions; the plan is shaped for that (see "Who does what").
- Config: safe settings plus unlocked convars in `gameinfo.gi`'s `ConVars` block.
- Toolchain: official tools; unofficial CSDK 13 allowed, downloaded and run by you.
- Heroes: Haze is the pilot you judge before any rollout.
- The five other-author mods (Seven, Drifter, Doorman, Venator "Priest", Apollo) are reference only: recreated at the Victor/Vindicta budget, visuals only, no sounds.

What was found:
- All eight downloads are asset-only (no scripts, executables or game-data files). Apollo's VPK is inside a RAR and not yet listed. Defender has not scanned them.
- Deadlock is stock: no `addons` folder or search path, no autoexec, no launch options.
- Matchmaking is refused if these `gameinfo.gi` sections change: Engine2, MaterialSystem2, NetworkSystem, Particles, RenderSystem, SceneSystem, WorldRenderer (`citadel_main_english.txt` line 1694). `SearchPaths` and `ConVars` are not listed. 124 rendering convars are separately locked.
- Only Victor, Vindicta and Ivy exist in the style you like; the roster is 44. Those three paks predate the October camera-attachment change and likely need a rebuild.
- Map geometry, collision and baked lighting cannot be replaced; custom map files block matchmaking.
- Missing: Source 2 Viewer, CS2 Workshop Tools, a Source 2 VPK packer, system Python. Present: Blender 5.2 (its Python runs our scripts), git, ~128 GB free.

Fixed limits: hero size, silhouette, hitboxes and outlines stay stock; nothing that blocks vision or telegraphs an ability (smoke, walls, area markers, projectiles, tracers) is removed or thinned.

## Performance budgets (the rule every asset is built to)

| Asset | Budget | Why it helps |
|---|---|---|
| Hero | ≤ 2,500 triangles, 1 material, textures ≤ 64 px, no cloth | Fewer draws per pass, near-zero texture memory |
| Trooper / crowd entity | ≤ 600 triangles, 1 material, shared palette | Appears in numbers; biggest model saving on the laptop |
| Other dynamic models | ≤ 25% of stock triangles, 1 material | Same |
| World textures | 512 px cap via convar, higher mip bias | Texture memory; no asset work |
| Shadows / SSAO / area lights | Lowest or off | Fewer shadow passes (CPU and GPU) |
| Particles | Decorative secondary emitters reduced only | CPU in fights; gated on measurement |

Skeletons are unchanged (the game requires it), and no LOD meshes are authored: at these sizes they save nothing and the game forces the top hero LOD by default.

## Who does what

The hard, judgement-heavy part is building and proving the tools. Once they exist, the rest is running scripts against checklists. So:

| Work | Model |
|---|---|
| Phase 1: tool check, tool building, pipeline proof | This model (Fable) |
| Phase 5 pilot tuning (Haze) and per-hero overrides that fail review | Fable |
| Phases 0, 2, 3, 4, 6–9: setup, benchmarks, config, batch builds, packaging, post-patch upkeep | Opus |

To make Opus sessions reliable, Phase 1 also produces:
- `C:\DeadlockModding\CLAUDE.md`: the fixed limits above, the guarded `gameinfo.gi` sections, "never write outside this folder and the game's `addons\`", "never put files in `maps\`", "never run CSDK binaries", "downloads need approval".
- `docs\RUNBOOK.md`: one section per phase with the exact commands, the expected output, and the pass/fail check.
- `docs\HANDOFF.md`: current state, what passed, what is next. Updated at the end of every session.
- A stop rule: if a script fails twice or a check fails, stop, record it in `HANDOFF.md`, and leave the pipeline unchanged. Pipeline fixes go back to Fable.
- Every script takes parameters, prints a clear PASS/FAIL line, and supports `-WhatIf` when it writes into the game folder.

## Project home

`C:\DeadlockModding` (separate from your other modding projects). The session moves there at the start.

```
config\  tools\  downloads\  cache\ (≤15 GB)  work\  content\  stage\
out\  bench\  backups\  scripts\  docs\  laptop\
```

Pak numbers (01–99; lower wins a conflict): 01 test slot, 06–09 rebuilt Victor/Vindicta/Ivy, 10–19 reference-based recreations, 40–49 generated heroes, 50–59 particles, 60–69 world and crowd models. 02–05, 23, 81–83 stay unused (the raw downloads use them).

## Phase 0 — Safety and setup (Opus)

1. Create the folder; copy the eight archives into `downloads\`; record SHA-256 hashes.
2. Targeted Defender scan of those eight files.
3. Extract Apollo's RAR into its own empty folder and list its VPK before anything else touches it.
4. Back up `gameinfo.gi`, `video.txt`, `machine_convars.vcfg` to `backups\<buildid>\`.

## Phase 1 — Tool check and tool building (Fable) — gate for everything after

No asset work starts until every row below passes.

**External tools: obtain, then prove**

| Tool | Source | Pass check |
|---|---|---|
| Source 2 Viewer CLI (v20+) | Official ValveResourceFormat release; I ask before downloading | Lists `pak01_dir.vpk`; extracts and decompiles stock `frank`; exports a skinned glb; packs a VPK |
| CS2 Workshop Tools | You enable it in Steam (CS2 → Properties → DLC) | `resourcecompiler.exe` compiles a small texture and an unchanged decompiled hero model |
| Blender 5.2 headless | Installed | Imports the glb with skin weights; exports a format the model compiler accepts. If 5.2 fails, a portable Blender 4.5 from blender.org goes in `tools\` (I ask first) |
| Frame capture (PresentMon) | Official Intel release; I ask first | Produces a frame-time CSV from a 60 s run |
| CSDK 13 (optional) | You download and run it | Only needed if the material or particle fallbacks are used |

**Tools we build, each with a self-test**

| Script | Job | Self-test |
|---|---|---|
| `Get-DeadlockState.ps1` | Build id, `gameinfo.gi` hash, addons listing | Matches the app manifest |
| `Patch-GameInfo.ps1` | Add search paths and the `ConVars` block in place; `-Disable`, `-WhatIf`, backup | On a copy: apply twice gives the same file; disable returns the original byte-for-byte; no guarded section changes |
| `Set-VideoProfile.ps1` | Edit named keys in `video.txt` for `desktop` / `laptop` | On a copy: only the named keys change |
| `Install-Mods.ps1` / `Uninstall-Mods.ps1` | Copy from `out\` to `addons\`, or park them; find Steam on any machine | Dry run lists exactly the intended files |
| `Start-Benchmark.ps1` / `Compare-Bench.ps1` | Run a capture; compute average, 1% and 0.1% lows, 99th-percentile frame time | Correct numbers on a sample CSV |
| `Get-AssetCost` | Triangles, vertices, materials, bones, texture bytes for any model; ranked inventory | Victor mod reads ~1.5k vertices, stock Victor ~140k |
| `Export-Hero.ps1`, `lowpoly_hero.py`, `Build-Hero.ps1`, `Build-All.ps1` | Decompile, reduce to budget, compile, stage, pack | The two pipeline proofs below |
| `Test-VpkConflicts.ps1`, `Test-PakContents.ps1` | Duplicate paths across paks; only model/material/texture files allowed | Flags a deliberately bad test pak |
| `After-Update.ps1` | Re-apply the patch after a game update; flag heroes whose stock model changed | Dry run after simulating a reset file |

**Pipeline proofs (in this order)**
1. **Round trip:** decompile stock `frank`, compile it unchanged, pack to pak01, load in `map hero_testing`. It must look and behave like stock. This proves the compile path before any art.
2. **Known-good mesh:** put the downloaded Victor mesh on the current stock `frank` (stock skeleton, hitboxes, camera and aim attachments, game data kept), reusing the already-compiled `materials/runescape.vmat_c`. Loads with a correct camera. This also repairs the Victor pak.
3. If reuse of the compiled material fails: compile a superset palette texture at the same texture path with CS2 tools; last resort, CSDK-compiled materials (run by you).

Phase 1 ends by writing `CLAUDE.md`, `RUNBOOK.md` and `HANDOFF.md`.

## Phase 2 — Baseline and cost inventory (Opus)

- Scene A: `map hero_testing`, fixed camera, fixed bots, 60 s. Scene B: a late-game fight from a replay, fixed tick range. Three runs each, median, under 3% is noise.
- Ceiling tests on a local server with cheats on: particles off, particle simulation off, shadows off, ragdolls off. A later phase whose ceiling is under ~5% on 1% lows is dropped for the desktop (it may still be kept for the laptop).
- Because this desktop swallows small savings, also record the work itself: triangles, draw calls, texture memory and GPU-busy time per frame; and use amplified scenes (twelve copies of one hero, stock versus low-poly).
- `Get-AssetCost` ranks every hero, trooper and dynamic model by cost. **That ranking sets the build order in Phases 4–6.**

## Phase 3 — Config, the first and largest win (Opus)

- `Patch-GameInfo`: `Game citadel/addons`, `Mod citadel`, `Write citadel` before the first `Game citadel` line (all three; the addons line alone crashes on keybindings), plus a comment-delimited `ConVars` block. Candidates, each kept only if it reads back as set and measures as a win: `r_citadel_distancefield_shadows 0`, `r_grass_quality 0`, `sc_clutter_enable 0`, `r_texture_stream_max_resolution 512`, `r_character_decal_resolution 256`, lower `r_decals`, `sc_instanced_mesh_lod_bias` (direction tested). `r_size_cull_threshold`, fog, outline and glow convars are left alone.
- `Set-VideoProfile desktop`: shadow quality 1→0, SSAO 1→0, area lights off, motion blur off, mip bias 2→3/4; render scale 0.75 vs 1.0 tested. `cl_ragdoll_limit` 20→5; an `fps_max` the machine holds in fights.
- `laptop` profile: lowest texture and memory levels, lower render scale with upscaling; final values once you give me the laptop's CPU, GPU and RAM.
- Read-back: launch with `-dev -convars_visible_by_default`, check each convar, then you queue and cancel once to confirm matchmaking still starts. If Valve re-blocks `ConVars`, `Patch-GameInfo -Disable` removes just that block.

## Phase 4 — Crowd and dynamic models (Opus, scripted)

Troopers, guardians and other dynamic entities rebuilt to budget at original size, in cost-ranking order, sharing the hero palette material. Checked in `map dl_midtown` for size and readability.

## Phase 5 — Heroes

1. Vindicta and Ivy rebuilt on current stock models the same way as Victor (Opus).
2. **Haze pilot (Fable):** `lowpoly_hero.py` splits by part with per-part budgets, transfers skin weights (max four influences), samples stock colours per face into a small palette, flat shading, one material. Haze is thin and detailed, so it is a hard case. Per-hero overrides in `config\` (budgets, protected regions, proportions) push the result toward the chunky hand-made look. **You review Haze next to Victor and Vindicta; rollout continues only on your say-so.**
3. Reference-based recreations (Opus): Seven, Drifter, Doorman, Venator, Apollo, using each downloaded model as the design source, rebuilt to budget on the current stock skeleton. No sounds, icons, particles or map files carried over.
4. Remaining heroes (Opus) in batches of ~8 in cost-ranking order, each checked in-game: camera, aim-down-sights, abilities, death, shop and hero-select scenes. A hero that fails review goes on a list for Fable to tune.

## Phase 6 — World look (Opus)

The texture cap and mip bias from Phase 3 already give low-res world textures. Optional same-brightness skybox retexture. Nothing in `maps\`; no geometry, lighting or collision changes.

## Phase 7 — Particles (only if Phase 2 justifies it)

Needs CSDK's particle compiler, so those compile steps are run by you. A hand-reviewed whitelist of decorative secondary emitters only (sparks, embers, lingering dust), reduced, never removed. Expect breakage on patches.

## Phase 8 — Laptop package (Opus)

`laptop\` holds the built VPKs, `Patch-GameInfo.ps1`, the `laptop` profile and the install/uninstall scripts. You copy it over and run the installer there, then run the Phase 2 scenes for a before/after.

## Verification

- Tools: every Phase 1 row prints PASS; both pipeline proofs load in-game.
- Convars: read back in console; matchmaking queue-and-cancel works.
- Models: `Get-AssetCost` shows each one inside budget; loads with no console errors naming its files; size and outline match stock; in-game checklist passes.
- Paks: conflict report clean; contents limited to model, material and texture files.
- Each phase: Scenes A and B rerun; delta and work counters logged in `bench\summary.csv`.
- Rollback: `Uninstall-Mods`, `Patch-GameInfo -Disable`, restore `video.txt`; Steam "Verify integrity" as last resort.

## Risks

- The CS2-tools compile or reused material does not load in Deadlock: caught by the Phase 1 proofs before any batch work; fallback is CSDK-compiled materials.
- Valve re-guards `ConVars` or locks more convars: one command removes the block.
- A patch changes model layout: `After-Update` flags and rebuilds affected heroes.
- The automated look is not good enough: the Haze checkpoint catches it before 40 heroes are built.
- No published Valve policy on asset mods; no confirmed bans for cosmetic addons, which is not the same as permission.
