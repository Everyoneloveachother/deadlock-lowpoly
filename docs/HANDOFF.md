# Handoff

Last updated: 2026-11-30 (game build 27044539). Update this file at the end of every session.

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
