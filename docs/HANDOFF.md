# Handoff

Last updated: 2026-12-01 (game build 27044539). Update this file at the end of every session.

## Sessions 2026-12-01 and 2026-12-03: overhaul in progress. Read this section first.

The owner asked for a five-part overhaul (safety, art-direction workflow, validation against stock, benchmark,
build/update housekeeping). Only part 1 was reached. Nothing was installed, promoted or approved by this session;
the game's addons folder and `out\release` are byte-identical to how they were found.

**Done and verified**
- Git repository created (local only). Commit `5575391` is the project exactly as found. Everything below is
  uncommitted working-tree change on top of it.
- `scripts\vpk_check.py` (new): the strict pak check. Exactly three file types; file length must equal the header;
  every payload byte read and CRC-checked; the three VPK checksums; each entry must be a compiled resource; a
  model's materials and a material's textures must exist in the pak or the stock game; with several paks, same
  path with different bytes is a conflict. `vpk_list.py` is now only a lister that ends by running this check.
  The 269-byte Warden pak (header + directory, no payload) that used to PASS now fails with "payload missing".
- `scripts\tests\test_vpk_check.py`: 27 cases, all pass. The five release paks all pass the strict check; the
  only cross-pak overlap is the identical shared material in paks 06/07/40/41 (harmless duplicate).
- `scripts\Build-Hero.ps1` rewritten: every build is a candidate in `builds\<name>\<id>\` (stage, check glb,
  logs, pak, `manifest.json` with input and output hashes). The shared CS2 addon folders are used under a lock
  and the compiled model is copied out before the lock is released. It never writes `out\release`. `-OutDir` is
  gone; `-Label`, `-Recipe`, `-Inputs`, `-BuildRoot` are new. Support and shader files are now copied by content
  hash, not by size. `tests\Test-FbxRoute.ps1` builds as `victor_calibration` in pak slot 01 (**not rerun yet**).
- `scripts\Promote-Build.ps1` (new): the only way into `out\release`; archives the replaced pak, replaces in one
  move, writes a ledger record with approval = none, writes `out\release\release.json`.
- `scripts\Install-Mods.ps1`: strict check plus conflict check against what stays in addons; no skip switch; on a
  machine without Python it requires `release.json` hashes; an overwritten pak is archived first.
- `releases\ledger.json` + `releases\archive\`: one record per pak binary with source hashes, the command that
  made it, and the owner's words. Byte-exact copies of all five installed paks and the calibration pak are in
  `releases\archive\`. `scripts\Get-ModState.ps1` prints installed / technical / approved per slot;
  `scripts\Set-Approval.ps1` records a verdict (owner's words only).
- `scripts\tests\Test-Safety.ps1`: 15 of 15 checks pass (2026-12-03), including: a failed build and an
  experimental build of Victor in slot 06 leave release, addons, ledger and archive untouched; promotion keeps
  the replaced binary; `-WhatIf` dry runs of promote and install run every check and write nothing.
- Fixed 2026-12-03: `-WhatIf` used to break `Promote-Build.ps1` and `Install-Mods.ps1`. PowerShell applies
  `-WhatIf` to read-only steps too (`Get-FileHash`, `ForEach-Object <property>` return nothing), so the dry run
  failed on its first hash and skipped the cross-pak check. Both scripts now turn `$WhatIfPreference` off at
  the top and guard only their writes with `$DryRun`; `Get-Sha256` uses .NET directly. Do not reintroduce
  `$PSCmdlet.ShouldProcess` around code that also reads.

**Who is in charge (owner's decision, 2026-12-03)**
- This session ("the lead") owns the pipeline scripts, the generator, the release, the ledger, this file, and
  Warden. Helpers are subagents of the lead: each gets its own new files and never edits shared ones. The older
  session "Deadlock RuneScape graphics mod" was stopped by the owner; do not continue work there.
- What that older session did on 2026-12-03, and what happened to it: it added a whole-prop "side outline"
  builder and flags (`--prop-profile`, `--kit`, `--kit-skip`), half-wired fields (`must_t`, `row_color`) and a
  stock-next-to-generated render (`render_compare`) to `lowpoly_hero.py` / `lowpoly_loft.py`, and generated a
  whole new Warden in `work\gen\warden_b1\`. It built, promoted and installed nothing. Its Warden is an
  untuned whole-hero regeneration (helmet without peak, band in patches, gun a blob): **not a candidate, do
  not show it as one**. Its code changes were undone (generator = commit `3798e45`); they are kept in
  `parked\old_session_2026-12-03\generator_changes.patch` with both full files. `render_compare` is worth
  reusing for the three-column comparison sheet.
- `tests\Test-FbxRoute.ps1` rerun on the restored generator with the new build folders: PASS (0.0016 m max
  position error, 16/16 colours).

**Warden restarted from scratch under the part-by-part workflow (owner's decision, 2026-12-03)**
- Owner: the old whole-hero workflow is the problem; restart Warden rather than patch him.
- New flow, one command: `scripts\Make-Hero.ps1 -Hero warden -Label <word>`. It reads the recipe
  `config\heroes\warden.json` and runs: (1) plain generated body, cached by input hash in
  `cache\heroes\warden\base_<hash>\` (generator section of the recipe + both generator scripts + stock files);
  (2) `scripts\hero_parts.py` adds paint rules and named parts and exports through the calibrated functions
  of `lowpoly_hero.py`; (3) `Build-Hero.ps1` makes a candidate; (4) `scripts\compare_sheet.py` renders
  stock | current release | candidate from identical cameras into `<build>\sheet\`. About 12 s per run.
- Part kinds in `hero_parts.py`: `lathe` (helmet, collar; outline measured from a stock object per direction
  or given), `box`, `obb` (tight box round one rigid stock piece; `slabs` = stepped row along its length,
  `clusters`), `strip` (strap or cord draped on a surface), `band` (clean hoop round a limb, measured by rays),
  `mark` (flat badge, button, buckle), `blend` (a hand-made mesh from a .blend file: not exercised yet).
  Each part has its own colours, normals and weights; nothing is welded, so a part cannot move another.
  `parts_report.json` gives a hash per part and, against the previous candidate, the list of changed parts.
- The generator only changed additively: `--save-base` and a `__main__` guard in `lowpoly_hero.py`.
  Checked: `Test-FbxRoute.ps1` PASS (0.0016 m, 16/16 colours); Haze regenerated with the generator before
  and after the change: identical report and 15 preview pictures identical pixel for pixel.
- **Candidate for the owner's eyes: `builds\warden\20261203_214321_v3`** (pak sha 6ABC23D88C1F, 2,049 triangles of
  2,500, 3 draw calls, 131 bones; stock 184,303 triangles). Sheets: `<build>\sheet\warden_<view>.png`,
  columns left to right stock, current release (v2), candidate. NOT promoted, NOT installed, no approval.
  27 parts: helmet (dome, black band, front and rear brim, badge, button), nose, moustache, chin strap,
  collar with tan trim, cross strap front and back, cord, cuffs, 5 buttons, buckle, pouches, chevrons, keys,
  club, handcuffs, lantern (own mesh), gun (own mesh, stepped row of 6 boxes).
- Known weak spots of that candidate, in my judgment (not the owner's verdict): the gun is a blocky row of
  boxes; the body is the generator's plain barrel torso with a closed coat front (stock is more athletic and
  the coat opens below the belt); pouches are flat; keys are a plain bar; no ears; eyes hidden as in stock.
  Not checked: bent-joint poses of the new parts, lighting lines in a grey shade render, anything in-game.
- Local-edit proof: the last four builds changed only `body/cuff`; the report listed the other 26 parts as
  unchanged each time.
- `rehost` prints "body group choices left with no mesh: on" when the gun or lantern mesh is missing; with all
  three meshes (body, gun, cage_hand) it does not.

**Game update 2026-12-03: build 27071638** (paks were built on 26996756 and 27044539)
- Compared the stock file index before and after: 320 files changed, 22 added, none removed. The five stock
  hero models we replace (frank, hornet, ivy, haze, warden) are byte-identical, so the installed paks still
  match their stock. The old ledger records have no `stock_crc` (seeded by hand); new builds record it.
- Not checked: the changed files' effect on anything else (shaders live in another archive; `Build-Hero.ps1`
  recopies them by hash).

**Helpers started 2026-12-03 (background subagents of the lead)**
- Audit against stock: writes only `scripts\model_audit.py`, `docs\AUDIT.md`, `work\audit\`. **Result not in
  yet.** If this still says so in a later session, those files may be half-written: check them before trusting
  them. `scripts\model_audit.py` is in the folder, unreviewed and uncommitted.
- Benchmark tooling: **in, reviewed by the lead, committed.** `scripts\Start-Benchmark.ps1` (stores one run with
  the raw capture and the exact state: paks with hashes, game build, settings hash, machine, mains/battery;
  refuses a label that does not match what is installed; read-only towards the game),
  `scripts\Compare-Bench.ps1` (per run and per label: average, median, p95, p99, 1% and 0.1% lows, run-to-run
  spread; a verdict only with 3 usable runs per label, no overlap and a difference above the noise; refuses to
  compare across changed settings, game build, `gameinfo.gi` or pak set), `scripts\tests\Test-Bench.ps1`
  (26 of 26 PASS, rerun by the lead), `docs\BENCH.md` (the owner's procedure, scenes, decision table).
  - **Nothing has been measured.** No capture tool is on the machine and the game was not started.
  - PresentMon is not downloaded. For the owner's approval: `PresentMon-2.6.0-x64.exe`, 980,320 bytes, from
    `https://github.com/GameTechDev/PresentMon/releases/download/v2.6.0/PresentMon-2.6.0-x64.exe` (Intel's
    GameTechDev repository), SHA-256 per the release page `b2a706bc...88f1af`; it goes in `tools\presentmon\`.
  - Unverified, to be settled in the owner's 15-minute dry run (`docs\BENCH.md` section 4): the console lines
    for the hero scene (`citadel_create_unit hero_<name>`), `setpos`/`getpos`, the console key, the hero names,
    the real PresentMon's options and column names (tested only against a stand-in), whether replays can be
    used. The scripts' handling of real PresentMon output is therefore unproven until the first real capture.
  - The desktop runs at `fps_max` 440 with render scale 0.75 and may sit at the limit; the laptop is where the
    result counts.
- Found by the benchmark helper and fixed by the lead: the laptop (no Python) installs only paks listed in
  `out\release\release.json`, and that file was written only by a promotion, of which there has been none since
  the new flow. `Promote-Build.ps1 -ListOnly` now runs the strict check on the paks in the release and writes
  the list without changing a pak, a ledger record or an approval. It has been run: `release.json` lists the
  five current paks. `Test-Safety.ps1` gained five checks for this and for the no-Python install path
  (simulated with the test hook `DLP_PYTHON`); 20 of 20 PASS. The real laptop has not been tried.

**Approval state as recorded in the ledger (owner's message of 2026-12-01)**
| Pak | Binary (sha256) | Installed | Technical | Approved |
|---|---|---|---|---|
| 06 Victor | C6A09B6E39C7 | yes | pak check pass | approved, seen in-game: the reference for the look |
| 07 Vindicta | 550F5D79F45F | yes | pak check pass | approved as art (the hand-made mesh is the one to keep); this binary not confirmed in-game |
| 08 Ivy | 6615F9E22DC3 | yes | pak check pass | none; never seen in-game |
| 40 Haze v5 | 2D3344979892 | yes | pak check pass | partial: overall shape and the direction of the detailed head only |
| 41 Warden v2 | A1B2307777DD | yes | pak check pass | rejected: rough WIP, the workflow test case |
"Technical" here means the pak check only. The stock-comparison audit (skeleton, hitboxes, physics) does not exist yet.

**Found, not yet acted on**
- `stage\pak06_victor` and `work\check\victor` hold the FBX calibration build of 2026-11-30 20:13, not the
  installed Victor (model 178,470 bytes there, 175,462 in the pak). They are stale leftovers of the old layout;
  so are all of `stage\`, `work\check\`, `out\scratch`, `out\test`. Do not trust them; do not delete without asking.
- Why a helmet fix is impractical today (`lowpoly_loft.py`): one run builds every part; rings are handed out
  from one shared triangle budget (`select_rings`), the palette is one k-means over all parts (`paint`), and all
  closed solids go through one boolean weld (`union_solids`), so a hat setting can move the coat. The ~20 flags
  per hero live only in this file's prose. Warden's helmet in the current WIP: band broken into patches, brim an
  even flare instead of a front peak, badge off-centre, no chin strap.
- Planned design (not started): `config\heroes\<hero>.json` recipe; the generator saves a cached base with a
  per-face part name and builds named parts as separate, unwelded solids (`md.noweld` already exists); a compose
  step replaces or adds a part from a small authored Blender file or part script and exports through the same
  calibrated `export_fbx`; a three-column sheet (stock / installed WIP / candidate, same camera) plus a per-part
  "what moved" report. First proof: Warden's helmet (`head_hat`) and chin strap, Haze as the regression check.

**Not finished**
- Part 3 (audit against stock; leads: Ivy stone-form 120 vs 69 bones, soft-body data in four heroes, NPR outline
  flag in the shared material): the helper is still working (see above).
- Part 4: the tooling exists; the measurement itself needs the owner (PresentMon approval, the dry run, then
  the stock and mod sessions on the laptop: about 50 minutes for three scenes).
- Part 5: After-Update handling as a script (compare the stock model CRCs of the five heroes after a game
  update) and a short RUNBOOK of the routine commands. CLAUDE.md describes the new build flow.

**Owner's verdict on Warden candidate `20261203_214321_v3` (2026-12-03, from the comparison sheets, not in-game)**
"Pretty damn good. Just a little bit of work on like his torso shape and the shoulders, but like everything
else is super good." Not promoted, not installed; this is a verdict on pictures, with changes asked for.
Liked as they are (do not touch): "the head looks super bomb", "his sash and everything up front, it all reads
good", "his hands and cuffs and wrists and stuff all look good".
Changes asked for, in the owner's words:
1. Back of the knees: "it's kind of like there's a patch missing there. There's like a big gap there."
2. Front of the torso: "he doesn't quite have like a breast like that. I do like the way the breast looks, but
   for that one big breast seam across the front, maybe just make it a little bit subtler."
3. Back of the torso: "the seam on his back, you could flatten that one out a bit too. It's more of a visual
   seam than like a depth one."
4. Shoulders: follow the stock shape. "he has like notches where his arms connect to his body in the one that
   you've made. But the original one, like his shoulders are kind of like angular and boxy ... try to use the
   original shoulder shape and incorporate it nicely ... that like rounded triangle shape like each shoulder
   is, and it's kind of like the frumpy fabric bit that sticks out a bit from his shoulder. Like from the
   front, have the shoulders kind of read the same profile as his left arm almost does, where it kind of juts
   out, like it's the widest, like in the middle of the shoulder, and then it cuts back in, but then there's
   the notch in it. I think maybe if you just kind of filled the notch on the left side, maybe made it a little
   bit more jutting out with like a sharper kind of bottom to it, so it sort of curves down into like an
   overhang around his shoulder, and then make the other side match."
5. Symmetry: "he's a little bit too asymmetrical from all the shaping. His arms and the torso and each leg
   should all be like super symmetrical. I think he's thrown off a little bit by the fact that he has a weapon
   in one hand."
6. Gun: "The gun looks a little silly. I kind of like the middle gun, like the polygonal one instead of the
   cube one." The middle column is the installed WIP (pak41 A1B2307777DD), whose gun came from the generator.
Lead's plan for these (nothing built yet unless a later note says so):
- Gun: let the generator make the gun again (add `gun=warden.gun` to the recipe's generator `map` and a budget,
  as in the old Warden command further down this file) and delete the `gun` obb part. Check that the body in
  the regenerated base is unchanged (parts report: only `gun` differs).
- Shoulders: a mirrored part per shoulder measured from the stock body round the upper-arm joint (a short
  `lathe` or `obb` cap that is widest mid-shoulder and ends in a sharp lower edge overhanging the arm), built
  for the left side and mirrored, so both match. It covers the notch instead of reshaping the base.
- Symmetry: the base is generated from the stock bind pose, in which the gun arm is posed differently. Look
  for a mirror option in `lowpoly_loft.py` before adding one; arms, torso and each leg must mirror about x = 0.
- Torso seams (front chest, back): find which generator ring makes each step; reduce the step in depth and keep
  the colour change. Knee gap: look at the back view at the hem of the coat (`--skirt-to 0.95`) and the leg
  tops; probably the legs start below the coat's open hem.
- One candidate with one sheet when these are done; not a variant per item.
Progress on the six changes (2026-12-03, session ran out of usage here):
- **6 gun: done in the recipe.** The generator makes the gun again (`gun=warden.gun`, budget 260, `prop=10`,
  `--prop-smooth 2`); the `gun` obb part is deleted. Intermediate build `builds\warden\20261203_215955_gun`
  (sha F77FB6837689, 2,053 triangles): the gun is the same shape as the installed WIP's, and the parts report
  says the 26 other parts are unchanged. Not shown to the owner as a candidate: items 1 to 5 are still open.
  Its rehost step printed "WARNING: body group choices left with no mesh: on" although all three meshes are
  present; not looked into.
- **1 knees: seen, not fixed.** In `sheet\warden_gun.png` and `warden_back.png` of that build there is a
  wedge-shaped cut at the back of each knee where the trouser tube ends above the wider boot top.
- **4 shoulders: seen, not fixed.** In the back view the tops of the upper arms stand up as points beside the
  torso with a notch between arm and body; stock has one broad angular cap over each shoulder there.
- 2, 3 and 5 not started.

**Audit helper (part 3): stopped before it reported** (2026-12-03, by the owner or the app). Its files
`scripts\model_audit.py` and `scripts\tests\test_model_audit.py` are in the folder, unreviewed, uncommitted and
possibly half-written; `docs\AUDIT.md` may not exist. Part 3 is therefore still open: restart it from those
files or from the brief in the "Not finished" list.

**Laptop**: the owner approved the PresentMon download and the laptop setup (2026-12-03: "we want to download
whatever's needed and do all the setup on this laptop"). `docs\LAPTOP_SETUP_PROMPT.md` is the prompt for a
separate session on the laptop; `laptop\DeadlockModding_laptop.zip` is what that machine needs (scripts, the
release with `release.json`, the docs). The laptop builds nothing: no Blender, CS2 tools or Python there.

**Next action**: carry out the owner's six Warden changes above through `config\heroes\warden.json` and
`Make-Hero.ps1`, then show one candidate. Do not promote or install it unasked.

The rest of this file is the 2026-11-30 handoff. Its commands still describe how the current paks were made,
but wherever it says a build writes `stage\`, `work\check\` or `out\release`, the section above replaces it.

**Game update 2026-11-30**: build 26996756 -> 27044539. The search-path patch survived. The stock `.vmdl` of Haze,
Victor (`frank`), Vindicta (`hornet`) and Ivy is byte-identical between the two builds, so paks 06-08 stay valid;
pak40 (Haze) was rebuilt on the new build anyway. `tests\Run-Loft.ps1` now fetches the stock `.vmdl` and the
glb-with-materials for the current build by itself. `After-Update.ps1` still does not exist.

## State of the game install

- `gameinfo.gi`: patched by `Patch-GameInfo.ps1` with the three search-path lines only (no convars yet).
  Pristine copy: `backups\26996756\gameinfo.gi` and `backups\gameinfo\26996756_071C2C36.gi`.
- `game\citadel\addons\`: `pak06` Victor, `pak07` Vindicta, `pak08` Ivy, `pak40` Haze (loft), `pak41` Warden (loft).
- `video.txt`, `machine_convars.vcfg`: untouched; backups in `backups\26996756\`.
- CS2 tools addon `deadlock_lowpoly` (content and game side) holds work files and Deadlock's `pbr` shader files.

## In-game results so far

| Pak | Hero | Result |
|---|---|---|
| 06 | Victor (mod mesh, DMX route) | **Confirmed by owner**: colours right, "exactly what I'm looking for". A faint seam on the forehead, insignificant. |
| 07 | Vindicta (mod mesh, Blender/FBX route) | Built and installed, **not yet seen in-game** |
| 08 | Ivy (mod mesh, DMX route, own material, stone-form model shipped unchanged) | Built and installed, **not yet seen in-game** |
| 40 | Haze v1 (generated, remesh method, 2,300 triangles) | **Rejected by owner**: "a little bit too polygonal", lacks "the cute charm" of the RuneScape-style characters. Replaced. |
| 40 | Haze v2 (generated, loft method, 1,196 triangles, 3 draw calls) | **Seen in-game by owner**: "the shape of her is very, very good". Asked for cleanup: deep creases where the legs attach (front and back), and "funny triangles" on the shoulder/bicep in the menu pose. |
| 40 | Haze v3 (loft, 1,208 triangles, 3 draw calls) | **Seen in-game by owner**: "still needs a fair bit of cleanup": ugly lines on the chest, on the upper back behind the backpack, and around the bicep with arms down ("the lighting sits weird"). Also asked for heads "one step up in detail", closer to the original character but still simplified and cute, without out-detailing the body; try it on Haze first. |
| 40 | Haze v4 (loft, 1,592 triangles, 3 draw calls) | Lighting cleanup and head pass. **Owner's verdict on the head: "Yeah, we'll do that for all the characters."** One correction: her head is black; the orange on her jaw and neck is a reflection painted into the stock texture, and it should fade like the real one, not sit in flat blocks. |
| 40 | Haze v5 (loft, 1,602 triangles, 3 draw calls) | Head painted as a fade (`--fade head`): black melting into the orange glow at jaw and neck. Rebuilt 2026-11-30 on build 27044539 with the current generator (adds a small collar ring at the neck). Built and installed, **not yet seen in-game**. Previews: `docs\haze_pilot_preview.png`, `_back.png`, `_head.png`, `docs\haze_pilot_head34.png` |
| 41 | Warden v1 (generated, loft, 1,782 triangles, 3 draw calls; stock 184,303 triangles, 6 draw calls) | First hero after Haze, picked by the owner ("do warden"). **Seen in-game by owner: "Almost there. We could get it a fair bit more accurate overall."** |
| 41 | Warden v2 (loft, 1,998 triangles, 3 draw calls) | Accuracy pass: cross strap and rope cord as ribbons (front and back), helmet badge as a mark, keys and handcuffs as small boxes, cuffs the right size, finer shape (more rings, tighter tolerance), chunkier gun. Built and installed 2026-11-30, **not yet seen in-game**. Previews: `docs\warden_preview_front.png`, `_back.png`, `_side.png`, `_head34.png` |

Victor's first build rendered dark because the mesh was compiled against a stand-in material and lost its vertex
colours. See "Materials decide the vertex layout" in `CLAUDE.md`.

## Tools (all written and exercised)

| Script | Job | Proof |
|---|---|---|
| `DeadlockCommon.psm1` | Paths for Deadlock, CS2 tools, Blender, S2V | used by everything |
| `Patch-GameInfo.ps1` | Search paths + optional convars block, in place | `tests\Test-PatchGameInfo.ps1`, 18 checks pass |
| `Install-Mods.ps1` / `Uninstall-Mods.ps1` | Copy paks into addons / park them | used for all four paks |
| `vpk_list.py` | Read-only pak listing and allow-list check | run on every pak |
| `glb_info.py` | Triangles, vertices, draw calls, bones, bounds, vertex colours, per-bone weight | basis of the build checks |
| `rehost_vmdl.py` | Point a stock `.vmdl` at new meshes | Victor, Vindicta, Ivy, Haze |
| `Build-Hero.ps1` | Whole recipe: decompile, shaders, materials, rehost, compile, checks, stage, pack | Victor, Vindicta, Ivy, Haze |
| `lowpoly_hero.py` (Blender) | Weight repair, generators, vertex colours, FBX export, preview and bent-joint renders | `tests\Test-FbxRoute.ps1` passes (rerun after the loft work); Vindicta and Haze built |
| `lowpoly_loft.py` | The `--method loft` generator: tubes along bone chains, flat colour quads, face decals, lobes, boxes, piping | Haze v2 built; one untuned trial on stock Vindicta (see Next) |
| `tests\Run-Loft.ps1` | One-line wrapper to run the loft generator on a cached stock hero | used for Haze and the Vindicta trial |
| `tests\render_glb.py` | Renders a compiled model's glb in plain grey with highlights, so lighting seams show | proved that the loft's normals survive resourcecompiler |
| `tests\probe_rig.py`, `tests\probe_islands.py` | Print a hero's bones, materials and separate surface pieces; render the textured stock model | used to design the loft |
| `tests\Test-FbxRoute.ps1` | Calibration: Victor through Blender must equal Victor through DMX | PASS (0.0016 m max error, 16/16 colours) |

Measured on Victor: stock 121,384 triangles / 6 draw calls / 6.19 MB model / 234 MB textures; rebuilt 1,357 triangles /
1 draw call / 175 KB / 4.6 KB.

## Commands that produced the current paks

```
# mod meshes straight from the decompiled DMX (Victor, Ivy)
Build-Hero.ps1 -Name victor -ModelPath models/heroes_wip/frank/frank -Pak 6 -Mesh "frank=<work\ref\victor\decompiled\...\frank_runescape_body.dmx>"
Build-Hero.ps1 -Name ivy -ModelPath models/heroes_wip/ivy/ivy -Pak 8 -Mesh "ivy=<...ivy_runescape_ivy.dmx>,gun=<...ivy_runescape_gun1.dmx>"
   -MaterialContent "models/heroes_wip/ivy=<work\ref\ivy\decompiled\models\heroes_wip\ivy>,materials=<work\ref\ivy\decompiled\materials>"
   -MaterialShip "models/heroes_wip/ivy=<work\ref\ivy\raw\models\heroes_wip\ivy>"
   -ExtraFile "models/particle/tengu_stone_form_model_fx.vmdl_c=<work\ref\ivy\raw\models\particle\tengu_stone_form_model_fx.vmdl_c>"

# mod meshes through Blender (Vindicta)
blender -b --factory-startup --python scripts\lowpoly_hero.py -- --glb <work\ref\vindicta\glb\...\hornet.glb>
   --stock-vmdl <cache\...\hornet.vmdl> --out-dir work\gen\vindicta --name vindicta --map "body=hornet.body,gun=hornet.gun" --method keep --preview
Build-Hero.ps1 -Name vindicta -ModelPath models/heroes_staging/hornet_v3/hornet -Pak 7 -Mesh "body=work\gen\vindicta\vindicta_body.fbx,gun=work\gen\vindicta\vindicta_gun.fbx"

# generated heroes (loft). Run-Loft.ps1 fetches the stock .vmdl and the glb-with-materials for the current build.
# Haze (pak 40):
scripts\tests\Run-Loft.ps1 -Name haze -ModelPath models/heroes_staging/haze/haze -OutName haze_loft
   -Map "body=haze.body,haze_gun_l=haze.haze_gun_l,haze_gun_r=haze.haze_gun_r" -Budget "body=1700,haze_gun_l=120,haze_gun_r=120"
   -Extra "--piece backpack --fade head --palette-merge 0.16 --hue-merge 0.11 --merge-gradients --prop-per-bone"
Build-Hero.ps1 -Name haze -ModelPath models/heroes_staging/haze/haze -Pak 40
   -Mesh "body=work\gen\haze_loft\haze_body.fbx,haze_gun_l=work\gen\haze_loft\haze_haze_gun_l.fbx,haze_gun_r=work\gen\haze_loft\haze_haze_gun_r.fbx"
   (the installed pak 40 was built on 2026-11-30 before the last generator changes; a regeneration with the
    flags above was checked by eye and looks the same)
# Warden (pak 41): hat object merged into the body mesh, coat built as one piece down to height 0.95
scripts\tests\Run-Loft.ps1 -Name warden -ModelPath models/heroes_staging/warden/warden -OutName warden_loft
   -Map "body=warden.body+warden.hat,gun=warden.gun,cage_hand=warden.cage_hand" -Budget "body=2100,gun=260,cage_hand=40"
   -Extra "--prop-bones club|hand_cage|keys|handcuffs --skirt-to 0.95 --accent 0.3,torso=1.0,hat=0.6 --accent-share 0.25
           --color-weight 0.1 --tolerance 0.004 --fade head --palette-merge 0.06 --shade-join 0.2 --despeckle torso
           --small-marks --ribbons torso=6,arm=2 --ribbon-contrast 0.12 --prop-smooth 2
           --max-rings torso=12,head=11,arm=10,leg=9,lobe=5,hat=7,prop=10 --decals head=8,hat=2,torso=10,arm=1"
Build-Hero.ps1 -Name warden -ModelPath models/heroes_staging/warden/warden -Pak 41
   -Mesh "body=work\gen\warden_loft\warden_body.fbx,gun=work\gen\warden_loft\warden_gun.fbx,cage_hand=work\gen\warden_loft\warden_cage_hand.fbx"
```
`Build-Hero.ps1 -Name x -ModelPath <path> -ListStockMeshes` prints a hero's stock mesh names and cost.

## Waiting on the owner

- In-game check of Vindicta, Ivy (including her stone form) and **Haze v2**: shape, colours, camera, aiming,
  abilities, death, shop and hero select. The Haze verdict decides whether the generated look is good enough to roll out.
  Things only the game can show for Haze v4: whether the lighting lines on chest, upper back and bicep are gone,
  whether the new face (almond eyes with amber rims, nose wedge) is the "one step up" the owner wants for every
  hero, whether the floating face and corset polygons flicker, and reload (the magazine is its own rigid box).
- **Decided by the owner (2026-11-29)**: every hero gets the head treatment Haze has (finer outline, nose wedge,
  almond eyes with a rim, flat merged colours). It is the generator's default now; nothing extra to pass.
- Per-hero colour notes belong in the per-hero config (`Build-All.ps1`, not written yet). So far: Haze needs
  `--piece backpack --fade head`. `--force-color head=darkest` exists for a part that must be one flat colour.
- Laptop specs (CPU, GPU, RAM) for the `laptop` config profile.

## Next

1. Roster work with `--method loft` (stronger model until a few more heroes have passed the owner's eye).
   What the generator handles now, proven on an untuned run of **stock Vindicta**
   (`work\gen\vindicta_loft_trial`, previews `docs\vindicta_trial_front.png`, `_back.png`, `_head.png`;
   not built, not installed - her installed pak 07 is the hand-made mesh the owner likes):
   - **Colours**: a material's real texture is its colour; vertex colours only count where there is no real
     texture (stock meshes often carry plain white vertex colours, which made her white before).
   - **Skirts and dresses** skinned to the leg bones: detected (`skirt: hem at height ...` in the log); the torso
     outline runs down to the hem and the legs are plain tubes inside. `--no-skirts` turns it off.
   - **Hair, hoods, collars** around a head: islands of another material lying on the skull become a shell
     wrapped around it, open where there is no hair, so the face stays visible. `--no-shells` turns it off.
   - **Braids, buns**: islands mostly outside the skull's box become lobes (her braid is a chain of four).
   **Owner's reaction to those trial previews (2026-11-30): "abhorrent. I want the other one ... the other one
   was the RuneScape style."** The hand-made Vindicta (pak 07) is the standard and is never to be replaced by
   generated output. Do not show the owner untuned generator output, least of all for a hero that already has
   a hand-made mesh; tune a hero to the level of the approved Haze before showing it.
   Still rough on that run, to be tuned per hero: her face opening is a narrow strip between heavy hair, the
   bodice is a blocky mix of crimson and purple, the gun is a plain plank, and the body weld costs triangles
   (1,696 before the weld, 2,142 after; the hero budget is 2,500, so set `-Budget` with that in mind).
   Added while tuning Warden (all in `lowpoly_loft.py`, all on by default unless noted):
   - **Helmets and hats**: pieces worn on top of the skull are turned around the vertical axis as one shape
     (brim, band, dome, spike). `--no-hats` turns it off.
   - **Collars, hoods, hair caps of the same material** that wrap right round a head are shells too.
   - **Features**: small separate pieces lying on a face are kept. Thick ones (a moustache) become a little
     solid in their own stock colour; flat ones (eyeballs) become marks. `--no-features` turns it off.
   - **Loose cloth** (`$cloth_...` bones exported by Source 2 Viewer): each cloth vertex follows the body point
     its cloth is sewn to, traced along the mesh; a free ring (a cuff) goes to the bone passing closest.
   - **Coats split front and back** are not detected as skirts: give the hem height with `--skirt-to <z>`.
   - **Belt kit**: `--prop-bones <regex>` builds a bone's surface as a rigid box (baton, lantern);
     `--skip-bones <regex>` leaves it out (keys, handcuffs).
   - **Limbs are welded to the body only by a stub near the joint**; skin weights are blended across welds.
     Without this an arm resting on a coat fuses to it and drags it up when raised.
   - **One box per prop** (a whole gun moves as one); `--prop-per-bone` restores one box per moving bone.
   - **Ribbons** (`--ribbons torso=6,arm=2`, off by default): separate strap, cord and belt pieces of the stock
     model lying on a part are drawn as thin strips following them over the surface (front and back halves
     separately). They stop at creases and ledges and never go above the shoulder line.
   - **Hat features**: small pieces of another colour on a hat (a badge) become marks.
   - **Small kit** (a ring of keys, handcuffs) becomes a plain tapered box; `--prop-smooth` keeps more of a
     big prop's outline.
   - Palette: hue merge and gradient merge are now opt-in (`--hue-merge`, `--merge-gradients`; Haze needs them),
     default `--palette-merge` is 0.10. New per-hero knobs: `--accent` per part kind, `--accent-share`,
     `--shade-join`, `--despeckle`, `--small-marks`.
   - `Build-Hero.ps1` now checks the bone count against the stock `.vmdl` skeleton (the stock glb also counts
     cloth particles: Warden 283 against a 131-bone skeleton).
   Every new hero needed, and will need, a tuning session like Warden's: look at the stock render
   (`tests\probe_rig.py` writes one), the island probes, then every preview including `*_shade_*` and both pose tests.
   Not handled yet: capes, non-humanoid heroes (fall back to `--method remesh` or hand work).
   Other limits: no mouth, mitten hands, marks are diamonds or almonds only.
   - Joins: hips are stitched (`stitch_hips`); every other join (arms, neck, bun, backpack) is welded by a
     boolean union (`union_solids`) and the lighting is blended across the weld. A gun and its magazine are
     deliberately not welded (they move against each other).
   - Lighting: the loft writes its own normals (one smooth normal per body vertex, flat for rigid boxes,
     marks lit like the surface under them). Do not call `shade()` on loft output.
   - The nose wedge is only added when the stock face stands 0.005-0.03 x height in front of the generated
     head on the centre line.
2. Look at Victor's forehead seam: the DMX route merges 103 vertices the original kept split (1,430 vs 1,533);
   the Blender route keeps more (1,567). Rebuilding Victor through Blender may remove it.
3. `Build-All.ps1`: one config file per hero (model path, mesh map, budgets, overrides) so the roster is a loop.
   Then the five reference-based recreations (Seven, Drifter, Doorman, Venator, Apollo) and the remaining heroes.
4. Remaining Phase 1 tools: `Set-VideoProfile.ps1`, `Start-Benchmark.ps1` / `Compare-Bench.ps1`, `Test-VpkConflicts.ps1`,
   `Get-DeadlockState.ps1`, `After-Update.ps1`, each with a self-test; then `docs\RUNBOOK.md`.
5. Only then Phases 2-8 (Opus): baseline, config, crowd models, roster, world look, laptop package.

## Notes

- `rehost_vmdl.py` warnings "removed mesh names still referenced: weapon / vines": hits are bone or body-group
  names, not meshes. Ivy loses her `vines` mesh and two body-group choices end up empty, as in the original mod.
- Vindicta's mod skeleton had 21 hat and spike bones Valve has since removed; none of her vertices used them.
- Heroes with legacy animation nodes reference 250+ `.dmx` support files; `Build-Hero.ps1` copies them automatically.
- The compiler can build `pbr.vfx` materials with the official CS2 tools, so CSDK is only needed for particles.
- The Defender scan of `downloads\` finished in about a second, which suggests cached results from download time.
