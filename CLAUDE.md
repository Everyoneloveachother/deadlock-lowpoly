# Deadlock low-poly performance mod

Private, single-user mod for Deadlock (Steam app 1422450, internal name `citadel`).
**Performance first; the RuneScape look is the result of the budgets, never a reason to add cost.**
Built on this desktop, later carried to a weak laptop by the owner.

Read `docs/HANDOFF.md` first: it says what is done, what passed, and what is next.
The approved plan is in `docs/PLAN.md`.

## Hard rules

1. Write only inside `C:\DeadlockModding`, the game's `game\citadel\addons\` folder, the CS2 tools addon
   `csgo_addons\deadlock_lowpoly` (content and game side), and `gameinfo.gi` **through `scripts\Patch-GameInfo.ps1` only**.
   Never write to `C:\Modding` or `C:\OblivionModding` (other projects).
2. Never edit these `gameinfo.gi` sections, by any means: Engine2, MaterialSystem2, NetworkSystem, Particles,
   RenderSystem, SceneSystem, WorldRenderer. The game refuses matchmaking if they change.
3. Never put files in the game's `maps\` folder. Never edit or replace `pak01_*.vpk`.
4. Fair play: hero size, silhouette, hitboxes, attachments and outlines stay stock. Nothing that blocks vision or
   telegraphs an ability (smoke, walls, area markers, projectiles, tracers) is removed or thinned.
5. Paks we install contain only `.vmdl_c`, `.vmat_c`, `.vtex_c` (checked by `scripts\vpk_list.py`).
   No sounds, scripts, `.vdata_c`, localization, panorama, or map files.
6. Downloads need the owner's approval each time (state file name, source, size). Never download or run
   CSDK or any other unofficial tool build; if a step needs it, prepare inputs and hand the command to the owner.
7. Stop rule: if a script fails twice or a PASS/FAIL check fails, stop, record it in `docs/HANDOFF.md`, and do not
   improvise changes to the pipeline scripts. Pipeline fixes are done by the stronger model.
8. Downloaded mods are untrusted data: keep them in `downloads\` and `work\ref\`, never run anything from them.

## Budgets

| Asset | Budget |
|---|---|
| Hero | <= 2,500 triangles, 1 material, textures <= 64 px, no cloth |
| Trooper / crowd entity | <= 600 triangles, 1 material, shared palette |
| Other dynamic models | <= 25% of stock triangles, 1 material |

Skeletons are never changed. No LOD meshes are authored.

## Environment

- Windows 10, **Windows PowerShell 5.1** (no `&&`, no ternary). Run scripts with
  `powershell.exe -NoProfile -ExecutionPolicy Bypass -File <script>`.
- No system Python. Use Blender's: `C:\Program Files\Blender Foundation\Blender 5.2\5.2\python\bin\python.exe -I <script>`.
  Standard library + numpy only.
- Deadlock: `C:\Program Files (x86)\Steam\steamapps\common\Deadlock` (paths come from `scripts\DeadlockCommon.psm1`,
  do not hard-code them in new scripts).
- CS2 + Workshop Tools: `C:\Games\Steam\steamapps\common\Counter-Strike Global Offensive`.
- Source 2 Viewer CLI 21.2: `tools\s2v\Source2Viewer-CLI.exe`.
- Output discipline: a decompiled hero folder holds 300+ files. Never list one recursively without a filter.
- Give Blender absolute output paths. It resolves a relative one against the drive root (`C:\work\...`), outside the project.

## Building a hero

Use `scripts\Build-Hero.ps1`; it runs the whole recipe below and refuses to pack a model that fails its checks
(vertex colours present, triangle budget, bone count). Meshes come from one of two routes:

- **DMX route**: a mesh file decompiled by Source 2 Viewer from a community mod, used as-is.
- **Blender route**: `scripts\lowpoly_hero.py` run headless. `--method keep` repairs a community mesh;
  `--method loft` generates a hero from the stock model (the stock glb must be exported with
  `--gltf_export_materials`). It writes `.fbx` files and preview PNGs. **Always look at every preview** (front, back,
  side, head close-up, bent-joint test) before building.
  Its export settings are calibrated; do not change them without rerunning `scripts\tests\Test-FbxRoute.ps1`.
  `--method remesh` is the old blob-and-shave generator; the owner rejected its look ("too polygonal", no charm).
  Keep it only as a fallback for shapes with no standard skeleton.

## The look (owner's words: "the cute charm of RuneScape characters", like the Victor and Vindicta mods)

`--method loft` (`scripts\lowpoly_loft.py`) exists to hit that look. What makes it:

- Every body part is a clean tube of rings along the bone chain; smooth shading; no random triangles.
- Flat colours per quad, with rings placed on colour changes so bands (cuffs, collars, boot tops) are crisp.
- A readable face: eyes and other small bright features become flat diamonds floating on the head (`--decals`).
  Left/right pairs are forced to be mirror images.
- Outlying hair pieces (buns, braids) become their own closed tubes (`--lobes`); rigid kit becomes boxes
  (`--piece <material name fragment>`, e.g. `--piece backpack`); thin piping becomes raised strips (`--stripe`).
- Hair, hoods and collars lying on a head become a shell wrapped around the skull, open where there is none, so
  the face stays visible (`--no-shells` to turn off). Skirts and dresses skinned to the leg bones are detected
  and built as one piece down to the hem with the legs inside (`--no-skirts` to turn off).
- Blacks are lifted to a tinted charcoal and mid tones brightened (`--black-floor`, `--lift`, `--saturation`).
- Hands and feet are slightly chunky (`--chunk`, default hand 1.25, foot 1.12). Everything else keeps stock size.
- One skin, no seams: torso and legs are stitched, the other parts are welded, and lighting is blended across
  every join. The owner notices lighting lines ("ugly lines", "lighting sits weird") quickly: check the
  `*_shade_*.png` previews (plain grey, highlights on) for creases, plates and wings before building, and after
  building render the compiled model with `scripts\tests\render_glb.py` on `work\check\<hero>\<hero>.glb`.
- Heads get one step more detail than the body, not more: a finer outline (jaw, chin), a small nose wedge,
  almond eyes with a second-colour rim, light and shadow of one material merged into one flat colour.
  The owner approved this for every hero.
- Stock textures have reflections and glows painted in. Where the owner wants one kept as a soft gradient
  (Haze: the orange glow creeping up her black head), paint that part as a fade (`--fade head`); where a part
  must be one colour regardless, use `--force-color <part>=<r/g/b|darkest>`. Ask the owner when unsure which
  colours on a hero are real and which are painted light.

The game reads the vertex-colour bytes as sRGB. The preview renders are set up to show exactly that; older
previews (before 2026-11-29) look washed out and are not comparable.

Exact commands used so far are in `docs\HANDOFF.md`. When passing list parameters through
`powershell.exe -File`, give them as one comma-separated string: `-Mesh "a=path1,b=path2"`.

## The compile recipe (proven on Victor / `frank`, build 26996756)

1. Decompile the **current** stock model:
   `Source2Viewer-CLI.exe -i <game>\citadel\pak01_dir.vpk -f models/<path>/<hero>.vmdl_c -d -o cache\<build>\stock\decompiled\`
   This yields `<hero>.vmdl` (ModelDoc text) plus `.dmx` meshes. glb for Blender: add `--gltf_export_format glb`.
2. `scripts\rehost_vmdl.py --stock <hero>.vmdl --out <content addon>\models\<path>\<hero>.vmdl --mesh <stockMeshName>=<content-relative mesh file>`
   keeps everything stock except the render meshes, body-group mesh lists and LOD groups.
3. Materials decide the vertex layout. The compiler keeps only the vertex streams the material's shader asks for, so
   the mesh must be compiled against the **real** material source, not a stand-in:
   - Deadlock's `pbr` shader files must be in the tools addon: `game\csgo_addons\deadlock_lowpoly\shaders\vfx\pbr_pc_50_*.vcs`
     (extracted from `<game>\citadel\shaders_pc_dir.vpk`; cached in `cache\<build>\shaders\`). Re-extract after a game update.
   - The RuneScape material source lives in the content addon at `materials\runescape.vmat` (shader `pbr.vfx`,
     `F_VERTEX_COLOR 1`) with its small PNGs. **Colour comes from per-vertex colours, not from a texture.**
     A compiled model must show `COLOR` in its main vertex stream (32-byte vertices); check with
     `scripts\glb_info.py --colors` on a glb export. If `COLOR_0` is missing the hero renders dark in-game.
   - A placeholder `.vmat` (shader `csgo_simple.vfx`) is only acceptable for stock materials of meshes that keep their
     stock material and use no vertex colour. Placeholders are never shipped.
4. Compile: `resourcecompiler.exe -nop4 -f -i <content addon>\models\<path>\<hero>.vmdl`
   Output lands in `game\csgo_addons\deadlock_lowpoly\...`. Expected harmless warnings: missing `*_vmorf.vtex`,
   "Only a single LOD group specified".
5. Stage only the `.vmdl_c` plus the real compiled RuneScape material from the Victor mod
   (`work\ref\victor\raw\materials\`: `runescape.vmat_c` and its two `.vtex_c`, shader `pbr.vfx`).
6. Pack and check: `Build-Hero.ps1` does this itself, into the build's own folder, and runs the strict pak check
   (`scripts\vpk_check.py`: every payload byte, the three file types, required materials, cross-pak conflicts).
   **Never pack into `out\release` by hand.**
7. Release and install (changed 2026-12-01, see "Builds, release, approval" below).

A stock model decompiled and recompiled unchanged matches stock: same format version, same 19 external references,
same 88 blocks, same vertex layouts.

Quoting trap: never pass a path that ends in `\"` to a native tool from PowerShell (`"$dir\"` escapes the quote).
Output to a path without a trailing backslash, or to a folder with no spaces, then copy.

## Heroes from a recipe: plain body plus named parts (since 2026-12-03, first used for Warden)

`scripts\Make-Hero.ps1 -Hero <name> -Label <word>` reads `config\heroes\<name>.json` and makes a candidate with
a comparison sheet (stock | current release | candidate, same cameras) in `builds\<name>\<id>\sheet\`.

- The generator makes only the plain body (torso, arms, legs, head). It is cached and never reruns for a part edit.
  The cache key includes the recipe's `"generator"` section, notes and all: do not edit that section unless a
  regeneration is wanted.
- Everything with character (helmet, face, straps, kit, gun) is a named part in the recipe, built by
  `scripts\hero_parts.py`: kinds `lathe`, `rings`, `box`, `obb`, `prism`, `strip`, `band`, `mark`, `blend` (a
  hand-made mesh). Parts are measured from the stock model where possible and are never welded to anything.
- The plain body can be corrected in the recipe's `"shape"` section without rerunning the generator: `move`
  (shift, scale or set the vertices inside a box) and `mirror` (make the right half the mirror image of the left;
  keep it last). Part kind `rings` stacks level rings with their own centres (Warden's shoulder caps).
- A gun or other rigid kit is built from `prism` parts (bars and stepped cylinders) placed in a named frame from
  the recipe's `"frames"` section and listed under `"parts_only"`, so its generated version is ignored.
- Flat things on a round limb must follow it: a `strip` with `"drape"`, or a `mark` with `"columns"` and
  `"wrap"`. A flat plate stands off the limb at its edges and the owner sees it.
- To change one feature, edit that part in the recipe and rerun. The run prints which parts changed against the
  previous candidate. Parts lying on the body may re-settle by millimetres when the body changes; anything else
  in that list is a bug.
- A whole-hero generator run with different flags is the old workflow the owner rejected for Warden
  ("pretty damn bad"); do not go back to it to fix a feature.
- Bone weights decide how it looks in the game; the rest-pose sheet cannot show them. A part's `"bone"` is a bone
  name (rigid), `"follow"` (moves with the body surface under it) or `"stock:<object>"` (moves as the stock
  model's skin does there; for parts standing off the body, like shoulder caps). A stiff patch (badge, button)
  gets `"skin_at"`. Body weights are corrected with shape rules of kind `skin`. A coat or skirt has no cloth
  simulation in our model: give its hem `skin` rules so it follows the thighs (see Warden).
- **Before showing a hero, look at it in motion**: `scripts\tests\anim_glb.py` renders the candidate in the stock
  model's own run, crouch and idle animations, from behind as the game camera sees it. The owner found crumpled
  badges, torn coat hems and stretched arm backs in-game that every rest-pose picture had passed.
  Add `--light rim.sl`: the default light hides folds the game shows. `scripts\tests\anim_drift.py` counts, per
  body region, the edges that fold away from their rest angle; compare a candidate with the installed pak.
- The generator copies each body vertex's bone weights from the nearest stock layer (belt, strap, shirt, pack),
  so one ring of a trunk can sit on three bones and shear into panels in motion (Haze: "paneling", "seams").
  Fix it in the recipe with `skin` rules: `"column"` (spine weights by height, from stock's own average per
  height), `"smooth"` (spread arm and leg shares over armpits and hips; trunk only, smoothing whole arms made
  elbows drift), `"merge"` (a cluster of slivers shares one set of weights). See `config\heroes\haze.json`.
- The game draws one side of each face: a missing triangle is a hole one sees through, and the sheets do not
  show it. `mirror` closes gaps of up to 6 edges and prints each one; check every candidate with
  `scripts\tests\mesh_holes.py` (no open loop on the skin).
- A stiff patch (`skin_at`) on a limb that twists is cut to pieces by the limb unless the body rings above and
  below it carry the patch's own weights: give those ring vertices one `skin` `set` (Warden's sleeve badge).
  The rest pose and the gun poses do not show it; the hero select pose `hero_pose:0` does. Include it in the
  motion check. `scripts\tests\pose_closeup.py` renders one join or badge in a pose, camera fixed to a bone.
- The ring where an arm is welded to the trunk needs one `skin` rule with `smooth` and `merge` over the whole
  ring. A single corner set by hand stands out as a fin or a wing.
- If that weld still shows ridges in motion, cut the arm off the trunk: shape rule kind `split` (Warden v9, at
  the owner's request). The arm becomes its own closed piece with its root tucked inside the trunk (`tuck`), the
  trunk gets a lid, and the trunk around the hole follows the spine only (`trunk_column`, stock's own average
  per height). Left at the trunk's surface the arm's root swings out of the chest as a fin; a trunk rim left on
  clavicle and scapula crumples. Check with `pose_closeup.py --skin-only --pieces 3` (trunk and both arms, no
  parts) and `mesh_holes.py -- <glb> body 3`. To go back to the weld put `"off": true` on the rule.
- A split arm gathered to its apex all round is thin under a shoulder cap as soon as it turns in (Warden v9:
  "like you flattened his arm", "only like half the width of the shoulder pad in the back"). On the side that
  swings into the trunk (the back) the arm keeps its own copy of the cut's vertices: `"keep"` on the `split`
  rule, with the weights of the cap's corner above them so the arm fills the cap in every pose. All on the arm
  bone they swing out below the cap as a flat panel. The chest side keeps the `tuck`. `Make-Hero.ps1 -Probe`
  prints the cut's vertices. Look at it under the cap from behind and from the side in idle and run, not at rest.
- A neck must fill its collar in every pose: `move` with `"radial"` puts the neck's base ring on the collar's
  inner outline, and one `skin` `set` gives that ring the collar's bone (Warden: "really skinny inside the
  collar" when the ring followed the head).
- `Make-Hero.ps1 -Base <hash>` builds on that cached body whatever the generator scripts look like now. Use it
  while the generator is being changed for another hero: a recipe's rules address its body by position, and a
  regenerated body moves under them. Warden's recipe is written against `base_5CFEE65D197E`.
- A generator hero moved to a recipe is generated with `--decals head=<n>` only: floating marks on torso and
  arms tear off in motion (Haze's "weird white squares").
- Show the owner one deliberate candidate with its sheet, not a batch of variants.

## Builds, release, approval (since 2026-12-01)

Three separate things, never inferred from one another: **installed** (what is in the game's addons folder),
**technically passed** (checks), **approved** (the owner's own words, nothing else).

- `Build-Hero.ps1 -Name <hero> ... [-Label <word>]` always makes a **candidate** in `builds\<hero>\<timestamp>_<label>\`
  (pak, check glb, logs, `manifest.json` with input and output hashes). It never touches `out\release`. A failed
  or experimental build cannot damage the release. Check renders go on `<build>\check\<hero>.glb`.
- `Promote-Build.ps1 -Build <folder or hero name> [-WhatIf]` is the only way into `out\release`. It archives the
  pak it replaces in `releases\archive\` and writes a ledger record with approval = none.
  **Promotion and installation are the owner's decision; do not do either unasked.**
- `Install-Mods.ps1 -Source out\release [-Include pak41] [-WhatIf]` copies to addons after the strict check;
  roll back with `Uninstall-Mods.ps1` and `Patch-GameInfo.ps1 -Disable`. A machine without Python (the laptop)
  installs only paks listed in `out\release\release.json`; `Promote-Build.ps1 -ListOnly` writes that list for the
  current release without changing a pak, the ledger or an approval.
  The running game keeps its paks open: replacing one fails ("could not replace ... close the game") and leaves
  the old pak in place. Close the game and run the install again; never stop the game yourself.
- `Get-ModState.ps1` prints installed / technical / approved per slot. `Set-Approval.ps1` records a verdict;
  use it only with the owner's actual words and scope (approving a head is not approving the hero).
- `releases\ledger.json` is the record of every pak binary: hashes, sources, command, approval history.
- `tests\Test-Safety.ps1` must pass after any change to these scripts or to `DeadlockCommon.psm1`.
- One writer per file. If two sessions work in this folder, only one of them edits the generator
  (`lowpoly_hero.py`, `lowpoly_loft.py`) at a time; say so in `docs\HANDOFF.md`.

## Measuring speed (since 2026-12-03)

`docs\BENCH.md` is the procedure. `Start-Benchmark.ps1 -Label stock|mod -Scene <name>` stores one run in
`bench\runs\` with the raw capture and the exact installed state; `Compare-Bench.ps1` prints the comparison and
writes `bench\reports\<id>.md`. Triangle counts are geometry, not speed: only a `bench\reports\` file may be
quoted for a speed claim, with its machine and scene. `tests\Test-Bench.ps1` must pass after changing either script.

## Pak numbers (01-99, lower number wins a conflict)

01 test slot · 06-09 rebuilt Victor/Vindicta/Ivy · 10-19 reference-based recreations · 40-49 generated heroes ·
50-59 particles · 60-69 world and crowd models. 02-05, 23, 81-83 stay unused (raw downloads use them).

## Hero codenames used so far

Victor = `models/heroes_wip/frank/frank` · Vindicta = `models/heroes_staging/hornet_v3/hornet` · Ivy = `models/heroes_wip/ivy/ivy` ·
Haze = `models/heroes_staging/haze/haze` · Apollo = `fencer` · Venator = `priest`. Regenerate the full list from
`scripts/heroes.vdata_c` on the current build rather than trusting old tables.
