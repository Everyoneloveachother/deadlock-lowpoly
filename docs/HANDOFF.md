# Handoff

Last updated: 2026-12-14 (game build 27334807). Update this file at the end of every session.

## Warden v10 (2026-12-14) - promoted, installed, committed and pushed; approval none; the owner's look in the game is owed

Owner on v9 in the game: "The back of Warden's arm is way too tucked into the shoulder. Like you like flattened
his arm ... make it fill out the shoulder pad so that it's not so like skinny in the back or like from the side,
so that the shoulder pad kind of protrudes the same amount like all the way around instead of currently like the
arm is only like half the width of the shoulder pad in the back." Then: "this doesn't need to be a major step.
Just on like the dark part of his arm in the back where it connects to the shoulder pad, it needs to be like
pulled out a little bit so that the circumference of his arm at the top is a bit bigger. Probably kind of how it
was to begin with." Nothing was said against the detached arm itself, the neck or the hair.

- Candidate: `builds\warden\20261214_070435_v10` (pak sha 6443AC7E9D76, 2,484 triangles). On the owner's words
  "Yes, install v10" (a go-ahead to install, not an approval) it was promoted on 2026-12-14: `out\release\pak41_dir.vpk`
  is v10, v9's pak is in `releases\archive`. Installed 2026-12-14 07:21 (`Get-ModState.ps1`: pak41 6443AC7E9D76,
  installed = release, approved none). Committed and pushed (b6d7901).
  The first install attempt failed ("could not replace ... Cannot create a file when that file already exists").
  It was not the game: two `Source2Viewer-CLI.exe` exports of another session (into `work\deadlock-lite`, reading
  the game folder) had the addons paks open. Such a run holds every pak in addons until it ends: wait for it
  (do not stop another session's program), then run the install again.
  The owner's look at v10 in the game is still owed. Picture for the owner: `<build>\sheet\warden_v9_vs_v10_arm.png`.
- Cause: the `split` rule gathered every vertex of the cut to the apex inside the shoulder, so the arm's side
  towards the body was one flat face slanting 18 cm in. At rest the cap hid it; in the gun idle and the run the
  arm turns in and that face is what shows under the cap's back.
- Fix: new `"keep"` option of `split` in `hero_parts.py` (the arm keeps its own copy of chosen cut vertices,
  sealed to the apex inside the trunk). Warden keeps the three cut vertices on the back
  (`[0.304, 0.185, 1.99]`, `[0.304, 0.185, 1.998]`, `[0.336, 0.178, 2.14]`), 8% in, with the weights of the
  shoulder cap's own corner above them (half `scapula_0_L`, half `arm_upper_L_TWIST`). `Make-Hero.ps1 -Probe`
  now prints the cut's vertices.
- Tried and dropped (test builds deleted): the kept edge all on the arm bone (fills the cap, but swings out
  below it as a flat dark panel in the armpit when running); only the top vertex kept (clean, hardly wider);
  the lower two shifted 3.5 cm out towards the arm (a dark groove beside the body at rest).
- Still built with `-Base 5CFEE65D197E`. Uncommitted and mine: `config\heroes\warden.json` (the `keep` and
  `keep_note` lines), the `keep` hunks of `shape_split` in `scripts\hero_parts.py`, this section, the `keep`
  bullet in `CLAUDE.md` / `AGENTS.md`. Everything else uncommitted in the tree is the Wraith session's.
  Committed and pushed with the pak (the rest of the tree stays the Wraith session's).
- Checked on the final build: sheet; `mesh_holes.py ... body 3` (as v9: arms 192 triangles each, no open edge;
  the 2-vertex "loop" at the nape); 10 poses x 4 sides with rim light (`<build>\motion\m_v10_motion*.png`, now
  with `out_of_combat_run_n` 3 and 10, where the arms swing back); shoulder close-ups of the left arm in 9 poses
  and of the right arm in 4, v9 beside v10 (`work\diag\warden_dec15\`, scripts `work\diag\shouldershots*.sh`):
  no fin, no hole, the arm fills the cap's back in every pose. `anim_drift.py` over the same six poses,
  v9 -> v10: shoulders and upper arms unchanged (over 30 deg 56, over 60 deg 24, stretched 15); the six new
  faces are counted under "head and neck": over 30 deg 109 -> 116, over 60 deg 34 -> 35; total 414 -> 421.
  Parts that re-settled: `cross_strap_back` (6 vertices, up to 1 cm), `coat_vent` (3 vertices, 4 mm); looked at.
- Not checked: the game itself.
- Waiting on the owner: install v10? Their look at it. Still open: rebuild Haze to close her four small
  holes? Was "pretty good" an approval of Haze? Start Wraith in this session?

## Warden v9 (2026-12-14) - in the release, installed, pushed; approval none (not yet seen in the game)

Owner on v8 in the game: "Warden's neck within the collar isn't quite big enough. It like gets really skinny
inside the collar." / "little gap between the hair patch on the back of his head and his helmet" / "The seam on
the back of his arm still looks really bad. Like there's like 3 parts of it that are like big ridges. But maybe
we could have the arm like a little bit more detached from his body ... Just try that one on the arm. We might
want to revert it, but the neck and the collar part we do need to do." Then, on the candidate: "Yes, install v9"
(a go-ahead to install, not an approval of the hero).

- Release and addons: `pak41_dir.vpk` = build `builds\warden\20261213_223511_v9` (sha DA18D9CD9B9D, 2,472
  triangles); `Get-ModState.ps1` shows installed = release. v8 (C5D2E8AB64D7) is in `releases\archive`.
  The first install failed because Deadlock was running and had pak41 open; it went through once the owner
  had closed the game ("It's closed, install"). `Copy-Atomic` in `DeadlockCommon.psm1` now removes its
  `.incoming` file when the replace fails (it left one in addons; removed by hand). `tests\Test-Safety.ps1`
  passes after the change. Never stop the game yourself.
- Fallback with the arms welded as in v8, neck and hair fixed: `builds\warden\20261213_223502_v9-arms-as-v8`.
- Neck: shape rules `neck base fills collar` (new `move` option `"radial"`) and `neck base with collar`.
- Hair: paint rule `hair up into helmet`.
- Arm (the experiment): shape rule `arm off the body`, new kind `split` in `hero_parts.py` (arm becomes its own
  closed piece with its root tucked inside the trunk, trunk gets a lid, trunk around the hole follows the spine
  only). TO REVERT: put `"off": true` on that rule and rebuild.
- Build Warden with `-Base 5CFEE65D197E` (new Make-Hero option): another session (Wraith) has uncommitted edits
  in `hero_parts.py`, `lowpoly_hero.py`, `lowpoly_loft.py`; without the pin Warden's body would be regenerated.
  Those edits and `config\heroes\wraith.json`, `docs\WRAITH_HANDOFF.md`, `scripts\tests\Test-BaseStable.ps1`,
  `base_*.py`, `probe_weights.py` are that session's: do not commit or revert them from here. The Warden commit
  holds only this session's hunks of `hero_parts.py` and of this file.
- Checked: sheet; 8 poses x 4 sides with rim light (`<build>\motion\m_v9_motion*.png`); arm close-ups v8
  against v9 (`<build>\sheet\warden_v8_vs_v9_arm.png`); collar and neck close-ups of the final build in idle,
  run, `hero_pose` and `ui_hero_select` (skin reaches the collar rim all round); `mesh_holes.py ... body 3` (new
  third argument: trunk and both arms, no open loop; the one 2-vertex "loop" at the nape is a covered overlap);
  `anim_drift.py` over six poses, v8 -> v9: shoulders and upper arms edges folded over 30 deg 135 -> 56, over
  60 deg 65 -> 24, stretched over 1.5x 92 -> 15, worst drift 8.8 cm -> 3.7 cm; head and neck over 30 deg
  163 -> 109; every other region unchanged.
- Known leftover in v9: small dents on the back beside the armhole in `hero_pose:0`.
- GitHub: `gh repo view` reported the repository PUBLIC on 2026-12-14 (it was created private; no session
  recorded changing it). Asked "Is the public repository intended, so that I can push Warden v9 to it", the
  owner answered "push v9". Pushed on 2026-12-14 together with a merge of the README install guide commit
  (93ebb80). Check the visibility before every push and never change it yourself.
- Waiting on the owner: their look at v9 in the game (neck, hair patch, detached arms). Rebuild Haze to close her four small holes?
  Was "pretty good" an approval of Haze? Start Wraith in this session?

## Source control (since 2026-12-13)

The project is on GitHub as a **private** repository: `Everyoneloveachother/deadlock-lowpoly`, branch `master`
(remote `origin`). Only what `.gitignore` lets through goes up: scripts, recipes, docs, ledger. Paks, builds,
caches, downloads and `tools\` stay local. GitHub CLI 2.107.0 (owner-approved download, checksum and GitHub
signature checked) is in `tools\gh\bin\gh.exe`, signed in as the owner. Push with
`git -c "credential.helper=!'C:/DeadlockModding/tools/gh/bin/gh.exe' auth git-credential" push`
if a plain `git push` asks for a login. Keep the repository private.
`out\release` (the promoted paks and `release.json`) is tracked, so the laptop gets everything from GitHub:
**after every promotion, commit and push `out\release`** (the owner asked for this, 2026-12-13).

## Warden v8 installed (2026-12-13 evening), built from the owner's in-game look at v7. Read this first.

The owner played with Haze v7 and Warden v7 installed and sent six screenshots (copies and close-ups in
`work\diag\warden_ingame_dec13\`). In the owner's words:

- "Haze is pretty good". Not recorded as an approval (the ledger still says `none` for pak40); ask before
  running `Set-Approval.ps1`.
- Warden: "back like in his armpit and like behind his arm, where his arm connects his back ... There's like a
  bunch of like peaks and valleys. Like it's not like a smooth connection there for some reason, like along the
  seam." / "some weirdness with like the badge on the side of his arm" / "It's like a hole in his chest, and
  background like his armpit. It's messed up."
- "Is there an easy way to like move the camera around and look at him?" (answer below).
- Next hero: Wraith in black (see `docs\WRAITH_HANDOFF.md`, written by another session the same evening).
  Then: "don't start the Wraith at all yet until you're done the Warden. Just do the Warden and then stop, and
  then tell me when you're ready to start the Wraith." **Wraith is not started; wait for the owner's go.**

**Build `builds\warden\20261213_204406_v8`** (pak sha C5D2E8AB64D7, 2,472 of 2,500 triangles, all build checks
PASS). The owner saw the v7-against-v8 picture and answered "Yes, install v8": promoted with `Promote-Build.ps1`
(replaces v7, 431F2F2D7264, now in `releases\archive`) and installed with `Install-Mods.ps1 -Include pak41`;
`Get-ModState.ps1` shows pak41 installed (= release). That is a go-ahead to install, **not an approval**: the
ledger says `none`. Not seen in-game yet; matchmaking not re-tested. Pictures: `<build>\sheet\warden_v7_vs_v8_fixes.png` (v7 above, v8 below: hero select
pose, back of the shoulder in the idle stance, chest from above), `<build>\sheet\warden_*.png` (stock | v7 | v8
at rest), `<build>\motion\` (six game poses, hard light).

What was wrong in v7 and what v8 does (all in `config\heroes\warden.json` unless said otherwise):

1. **Hole in the chest**: two triangles were missing on his right chest under the collar, since v5. The `mirror`
   rule lost them where faces crossing the middle were not laid out alike on both sides. The game draws one side
   of a face, so one saw through; every sheet had missed it because Blender showed the back of the far side.
   `hero_parts.py`: `mirror` now closes gaps of up to 6 edges and prints each (`_close_loops`). It closed this
   one and a second, hidden one under the chin. New check: `scripts\tests\mesh_holes.py <check glb>`.
2. **Peaks and valleys where the arm meets the back**: the ring where the arm tube is welded to the trunk is a
   string of slivers whose arm share jumped 0.11, 0.48, 0.30, 0.11, 0.36 from vertex to vertex, so it folded as
   soon as the arm came forward. New shape rule `shoulder join even` (`smooth` 3, `merge` 0.012 over the whole
   ring, both sides). The v7 one-corner patch `back of armpit` (skin) is gone; the paint rule of that name stays.
   Folds at the back of the armpit, v7 -> v8: 164 -> 10 and 101 -> 26 degrees at the worst two edges.
3. **Badge on the arm in pieces** (hero select pose; whole in the gun poses): the badge is a stiff patch, and the
   sleeve under it twisted, top ring with the shoulder, bottom ring with the arm, and came through it. Rules
   `sleeve under badge top` / `low` give both rings stock's own weights at the badge's middle, so sleeve and
   badge move as one piece; the twist now happens under the shoulder cap and between the lower ring and the
   elbow. No triangles added. Cost, measured: a little more folding in the bottom of the armpit and just under
   the lower ring in the hero select pose (edges over 60 degrees in the shoulder region: 80 -> 101 over eleven
   poses, most of them hidden under the cap or between arm and body). Tried and dropped: painting the badge into
   the sleeve mesh (exact, but about 100 triangles an arm; the budget has 28).
4. **Front cross strap in teeth** (visible in the owner's idle screenshots): its lift was 0.006 and the chest
   came through it in the idle stance. Now 0.009, and the cord 0.013 so it still lies on top where they cross.

Checked on v8: `mesh_holes.py` (no open loop on the skin; one 2 cm crack at the back of the neck inside the
collar is left), `anim_glb.py --light rim.sl` in idle, run, crouch run, hero_pose, reload, melee from four sides,
close-ups of both shoulders from behind in four poses against v7, the badge in hero_pose, idle and run.
Not run: `anim_drift.py` on the final build (its numbers above are from the test build with the same body
rules, before the strap change). `Test-Safety.ps1` not rerun (none of its scripts changed).

Left as it is, not raised by the owner: seen from behind in the hero select pose the right cuff stands out from
the twisted forearm as a crescent; the shoulder cap of a raised arm stands up as a slab (reload pose).
The paint rule `coat scraps` touches nothing (prints a warning); harmless.

**Haze v7 has four small holes of the same kind** (`mesh_holes.py` on `builds\haze\20261212_013847_v7`): gaps of
three edges at about (-0.013, 0.058, 2.052), (-0.024, -0.071, 1.956) (4 cm, front of the neck), (-0.015, 0.079,
2.003) and (-0.07, 0.177, 1.813) (8 cm, her back at the waist). A rebuild with the present `hero_parts.py`
should close them (her recipe has a `mirror` rule). Not rebuilt: the owner said Warden only. Ask.

Tools added or changed this session: `scripts\hero_parts.py` (mirror closes small gaps; paint rules honour
`"off"`), `scripts\tests\anim_glb.py` (views `hi_back`, `hi_rback`, `hi_fq`, `hi_rfq`, `hi_side`, `hi_rside`),
new `scripts\tests\mesh_holes.py` and `scripts\tests\pose_closeup.py` (one join or badge in a pose, back faces
hidden, camera carried by a bone). Stock Warden with thirteen clips for build 27334807, including `hero_pose`
(the hero select pose) and `ui_hero_select`: `cache\27334807\stock\glb_anim\models\heroes_staging\warden\warden.glb`.
Do not measure on additive clips (`shoot_*`, `aim_idle`).

**Moving the camera around the hero in the game** (told to the owner; found as strings in the game's own
`client.dll`, build 27334807, **not tried by anyone here**): in the console (Settings, "Dev command console",
then F7), in the Sandbox or Hideout: `citadel_camera_inspect_mode 1` ("allow orbiting the camera around the
player"; `0` turns it off), `citadel_camera_free_roam 2` ("moving the camera around with WASD"; `0` off),
`citadel_hud_visible 0` hides the HUD for screenshots. Console commands change nothing in the game's files.

## Installed 2026-12-13 (earlier): Haze v7 and Warden v7. The owner's in-game look is in the section above.

The owner asked: "Can we install the latest Haze and Warden?" That is a go-ahead to install, **not an approval**:
the ledger approval for pak40 and pak41 is `none`.

- `Promote-Build.ps1`: `out\release\pak40_dir.vpk` = Haze build `20261212_013847_v7` (EB6ADE2A9C05), replacing
  v5 (2D3344979892, now in `releases\archive`). `out\release\pak41_dir.vpk` = Warden build `20261212_000011_v7`
  (431F2F2D7264), replacing v6 (3366CD7124C8, in `releases\archive`).
- `Install-Mods.ps1 -Include pak40`, then `-Include pak41`: both installed, strict check passed, no conflicts.
  `Get-ModState.ps1`: both installed (= release), search path present, game build 27334807.
- `-Include "pak40,pak41"` through `powershell.exe -File` selects nothing (it arrives as one string): run the
  install once per pak.
- Not done: neither hero seen in-game; matchmaking not re-tested; nothing committed.
  (`out\release\release.json` was rewritten by the promotion and lists both new paks.)

## Haze v7 candidate (2026-12-12, later): v6 plus the marks the owner wants kept.

The owner on the v6 pictures (not seen in-game): "No, I like the orange badge and the white dots. I just want them
to sit properly and move with the model so they don't clip and look funny." So removing the marks was wrong; the
rest of v6 was not commented on. Not an approval of anything.

**Candidate for the owner's eyes: `builds\haze\20261212_013847_v7`** (pak sha EB6ADE2A9C05, 1,726 of 2,500
triangles, all build checks PASS). Not promoted, not installed (v5 is still in the game), not approved, not seen
in-game, nothing committed. `builds\haze\20261212_010154_v6` is superseded (same body, no marks).
`<build>\sheet\haze_*.png`: stock | v5 | v7 at rest; `motion_*.png`: v5 | v7 in game poses, hard light.

v7 = the v6 body (everything in the next section) plus four named `mark` parts in `config\heroes\haze.json`,
positions and colours measured from the installed v5 model:
- `knives_front`: the white diamonds under the chest, one a side. Moved 3 cm down so they lie on the belt and no
  longer straddle the chest edge. `wrap`, so every corner lies on the skin.
- `knives_back`: the white dots on the lower back, one a side.
- `hip_badge`: the orange badge on each hip.
- `chest_pin`: the small gold pin, her left side only, as on stock and v5. It is the one thing that is not
  mirrored (5 vertices, 4 faces); everything else passes the symmetry check.

All four use the default `"follow"` weights: each corner takes the blended weights of the body triangle under it,
and the body's weights are now smooth, so a mark moves exactly with the skin it lies on. In v5 each mark hung on
its nearest vertex's bone and tore or sank in (half a back dot, a torn hip badge in the run pose).
Trap met on the way: a mark goes to the surface nearest its guide point. Guides held 15 cm out landed on the
backpack and a forearm; `wrap` rays from the back dots met the forearm. Keep guides within a centimetre or two of
the skin, and do not `wrap` beside a hanging arm.

Which mark the owner means by "the orange badge" is my reading (the hip badges; the orange arm patch was never
removed). The chest pin came back too.

## Haze: the owner's in-game verdict on v5 (2026-12-12) and the v6 candidate.

Installed and judged in-game: Haze v5 (pak40, 2D3344979892). The owner's messages, in order:

1. "And there's some similar issues on Haze. Again, like on the back of her neck and like the back of her arms or
   upper like armpits, upper like her back of her shoulders. And like on her chest, there's a bunch of like
   paneling between the sheets. Like it's not like one big smooth sheet of her upper torso. Like you just see the
   seams. You see a lot of seams. I think that's what I mean. Yeah, just look for big visual bugs and distortions
   on her."
2. "Yeah, there's actually a lot of weird distortions around like her arms and her biceps and her neck, even the
   front of her neck. And you see these like weird white squares on her in the latest screenshot. Look at the
   latest screenshot. There's a lot of messed up things with her."
3. "And her butt too is like weirdly sharp. It should be a little bit more round."
4. "Again, see the latest screenshots. There's like a weird there's a piece missing in her stomach that needs it
   needs to be pulled down her stomach to fill that, and the same on her back, the same spot there's missing."
5. "And make sure haze is symmetric, cause i thuink shes supposed to be"

None of this is an approval. Copies of the screenshots: `work\diag\haze_ingame_dec12\`.

**Candidate at that point (superseded by v7 above): `builds\haze\20261212_010154_v6`** (pak sha 4EC221712BC2, 1,682 of 2,500
triangles, all build checks PASS). Not promoted, not installed (v5 is still in the game), not approved, not seen
in-game, nothing committed. `<build>\sheet\haze_*.png` are stock | v5 | v6 at rest; `motion_*.png` are v5 | v6 in
the game's own poses under a hard light.

Haze is now a recipe hero: `config\heroes\haze.json`, built with
`Make-Hero.ps1 -Hero haze -Label <word>`. The old generator command line in "Commands that produced the current
paks" made v5 and is superseded for anything new. The plain body is cached in
`cache\heroes\haze\base_9DD12C92DB87` (1,678 triangles).

What was wrong in v5 and what v6 does:

| Owner saw | Cause | v6 |
|---|---|---|
| White squares, an orange diamond at the hip, shards at the collar | The generator's floating marks (`--decals`) on torso and arms; each hangs on its nearest vertex and tears off in motion | Generated with `--decals head=8`: marks on the head only. The knife handles and chest pin are gone with them |
| A piece missing under the chest | One torso ring (z 1.69) sat 10 cm inside its neighbours: the slot where the stock top overhangs the knife belt | Two vertices a side moved out to the surface (`fill under chest a/b`) |
| Chest in panels, seams; distorted arms, armpits, back of shoulders, neck | Not the lighting normals (they are smooth). **Bone weights**: the generator copies each vertex's weights from the nearest stock layer (belt, strap, shirt, pack), so neighbours on one ring sat on `spine_1`, `pelvis` and `spine_0` and sheared when she bent | `trunk by height` hands the spine weights out by height from stock's own per-height average; `even the joins` spreads arm and leg shares over armpits and hips; `neck stitch as one` gives each cluster of slivers at the collar one set of weights |
| Bottom "weirdly sharp" | One ring at the widest point, the next 12 cm away | Three more torso rings (`--max-rings torso=15`) and four small moves; the outline now turns 13, 20, 20 degrees per ring instead of one corner |
| Not symmetric | Generated halves differ | `left = right` (last shape rule). Checked on the compiled glb: every vertex has its mirror, 0 weight differences, 0 colour differences |

Also fixed on the way: the two middle vertices between the legs were skinned to one leg; after mirroring each half
would have hung on its own leg (`crotch middle`).

Measured (11 poses, `scripts\tests\anim_drift.py`; edges that fold more than 60 degrees away from their rest angle):

| Region | v5 | v6 |
|---|---|---|
| Shoulders and upper arms | 88 | 64 |
| Chest and upper back | 34 | 31 |
| Stomach and waist | 24 | 5 |
| Head and neck | 4 | 2 |

Still weak, said plainly:
- Shoulders and armpits are better, not clean: 64 edges still fold hard there. The arm tube meets the trunk in a
  ring of long thin faces; weights alone do not fix that, the topology would have to change (generator work).
- The back "same spot": the back ring at that height was not pinched in the mesh. What showed in-game was the
  shearing at the belt line, which the by-height weights remove. If the owner still sees a gap there in v6, it is
  the hump below the backpack (our skin follows the stock kit there, 6 cm outside the stock body).
- The waist now drifts up to 5 cm from where stock's outer layer goes in a deep bend (v5: 0). That is the price
  of one smooth trunk instead of layers copied from belt and shirt. It is inside the stock outline at rest.
- The dark panel on the chest is her neckerchief as a centred rectangle. Stock's hangs slightly to one side; ours
  is centred because of the symmetry request.

Tooling added this session (all uncommitted):
- `hero_parts.py`, shape rule kind `skin`: `"column"` (weights by height), `"smooth"` with `"keep"`, `"rigid"`,
  `"merge"` (clusters share weights). Mirror rule: `"eps"` for middle vertices a millimetre off centre.
- `scripts\tests\anim_drift.py`: drift from the stock surface and the crease count per region, per pose.
  **Low drift is not proof of a good skin** (v5 drifts least and looks worst); the crease count is the one that
  matches what the owner sees. Do not feed it additive clips (`shoot_*`).
- `scripts\tests\anim_glb.py --light rim.sl`: a hard light that shows folds the way the game does. The default
  studio light hides them.
- Stock Haze with 13 animation clips: `cache\27334807\stock\glb_anim\models\heroes_staging\haze\haze.glb`.
  Installed v5 as glb: `cache\release_glb\2D3344979892\`.

Not done: v6 not seen in-game; the owner's still-open question on Warden v7 (promote and install?);
`Test-Safety.ps1` not rerun (its scripts are untouched); the other generator heroes have not had this motion check.

## Owner's verdict on Warden v6 in-game (2026-12-11 night), and the v7 candidate.

Installed and judged in-game: v6 (pak41, 3366CD7124C8). In the owner's words: "So, like, the way the back of his
arms attach in game when he's like moving and stuff, it kind of stretches out weird. I noticed some of the same
sort of stuff with a bunch of their parts, like when their heads move and stuff. I think it's just kind of hard to
get the pieces stitched together so when they move it looks good. But also like the badge on his arm and like his
sash and stuff, I don't know, it comes out like all wrinkled and crinkly and weird in game. If you see my
screenshots I took. Try and have another pass to just like fix up some accuracy on him, just like little tidy up
things. And the way his legs move like above the knee is like really weird. Maybe not like above the knee, but
like the part where his legs connect to his torso, like in that area, is messed up. It looks weird. See the
screenshots again." Not an approval.

The owner's screenshots are Steam's (`<Steam>\userdata\<id>\760\remote\1422450\screenshots`); copies and crops are in
`work\diag\warden_ingame_dec11\`. One of them (22:41) shows the matchmaking search screen, so the queue starts
with the re-applied search path.

**The lesson: rest-pose sheets cannot show any of this.** Every problem was in the bone weights, not the shape.
`scripts\tests\anim_glb.py` now puts a candidate into the stock model's own animations (run, crouch, idle) and
renders it; its header has the one-off export command. Stock Warden with eleven animations is in
`cache\27328434\stock\glb_anim\`. Use it before showing any hero.

**Candidate for the owner's eyes: `builds\warden\20261212_000011_v7`** (pak sha 431F2F2D7264, 2,468 triangles,
all build checks PASS). Not promoted, not installed (v6 is still what is in the game), not approved, nothing
committed. `<build>\sheet\motion_*.png` are v6 | v7 in the game's poses; `review_*.png` are stock | v6 | v7 at
rest (identical shape, as intended).

What was wrong and what v7 does:
1. Parts picked up the weights of the nearest body *vertex*, so two neighbouring vertices of a strip or badge could
   sit on different bones and the part crumpled in motion (cord, straps, chevrons). `hero_parts.py`: `"follow"`
   now blends the three corners of the body triangle under each vertex. New `"skin_at"` gives a stiff patch one
   set of weights from one spot (`"at"` or a point): used for the arm badge and its stripes, the buttons, the
   buckle and the pouches. New `"bone": "stock:<object>"` takes the weights from the stock model's own skin: used
   for the shoulder caps.
2. The coat: stock's is cloth-simulated; the generator dropped the cloth bones, which left three hem vertices
   per side on the thigh and the rest on the pelvis, so the hem tore into flaps when he ran. New shape rule kind
   `"skin"` (set or blend the weights of the body vertices in a box). Sixteen rules: the middle strip at front and
   back follows both thighs equally (so the painted wedges lying on it stay flat), each side follows its own
   thigh (hem 0.65-0.70, next ring 0.45-0.50, ring under the belt 0.20), the back less than the front.
3. Back of the arms: the sleeve faces at the back of the armpit hang on one corner vertex that was mostly on the
   shoulder blade, so they stretched into a dark fin beside the cap when the arms came forward. That corner is
   now half arm, and the faces that move with the back are painted coat colour. **Better, not gone**: a small
   coat-coloured fold remains (see `motion_idle_arm_backs.png`). Tried and rejected: corner fully on the arm
   (swings out as a dark wing), corner moved inward (dark blades), painting the two long web faces navy (navy
   blades down the sleeve; they reach far down the arm).
4. Still weak: from the front in a deep crouch the coat's middle strip sits between the thighs in folds. From
   behind (the game camera) it is clean.

Not done: the owner's remark about other heroes' heads in motion (generator heroes; needs the same motion check
on Haze); `Test-FbxRoute.ps1` not rerun (export path untouched); v7 not seen in-game.

## Earlier the same evening: Warden v6 promoted and installed, the owner's in-game look followed (above)

- The owner answered "Yes, install v6" to "Promote and install Warden v6 so you can see it in-game?". That is a
  go-ahead to install, **not an approval**: ledger approval for pak41 is `none`.
- `Promote-Build.ps1`: `out\release\pak41_dir.vpk` is now build `20261211_150028_v6` (3366CD7124C8); the old v2
  pak (A1B2307777DD) is in `releases\archive`. `Install-Mods.ps1 -Include pak41`: installed, strict check passed.
- **A game update had reset `gameinfo.gi`** (file dated Dec 10 13:13, no search-path block), so no pak was loading
  since then. Re-applied with `Patch-GameInfo.ps1` (search paths only, no convars); backup of the reset file:
  `backups\gameinfo\27330758_B104F2D5.gi`. `Get-ModState.ps1` now reports the search path present.
- Game build is 27330758 (steam.inf changed Dec 11 17:38; `pak01_dir.vpk` is unchanged since Dec 10 22:12, the
  file v6 was built against). The five stock hero models we replace (frank, hornet, ivy, haze, warden) have the
  same CRC in the current stock index as in every earlier index, so all five installed paks still match stock.
- Not done: no in-game look by anyone yet; matchmaking queue-and-cancel not re-tested after re-patching; nothing
  committed. Roll back with `Uninstall-Mods.ps1` and `Patch-GameInfo.ps1 -Disable`.

## Owner's verdict on Warden v4 (2026-12-11), in the owner's words. Read this first.

Judged: `builds\warden\20261207_191940_v4`. Not an approval; a list of changes. Same session as 2026-12-07 is
the one writer.

- Shoulder caps: "The shoulder pads look better. The bottoms on the outside could be tucked in just the tiniest
  bit so that they touch the side of the top of the arm, like the side where the bicep is. So I think they almost
  look a little too big and bulky. It's like they're too kind of tall almost."
- Chest, traps, upper back: "still this seam and transition, especially around like his upper kind of traps and
  shoulder area, his chest to shoulder transition, still kind of has like deep divots on either side of his chest
  and like up at the top too, and on the back there's like deep creases between his shoulder and his upper back.
  They could be smoothed a bit like the original, just like kind of an accuracy pass around his upper shoulders
  and traps area."
- Below the belt: "in the region like below the brown belt to like where the legs start. I think we gotta also do
  an accuracy pass there. Like, I don't know if I want to fully add the missing like triangle wedge that would be
  between his legs there, or just paint it a little bit, like put a kind of darker triangle there between his legs
  and like crotch area to kind of simulate the original, or if you could just make that more accurate."
- Gun: "the gun, like just the one piece that is the gun still looks pretty abhorrent, the gun itself. You could
  make the gun like fairly accurate and then roll it back from there."
- Neck: "keep the shapes we have, but morph them to be like closer to the original silhouette ... he doesn't have
  a neck. The original has a neck, so I think we need to like kind of tighten up, push down, shrink his whole like
  kind of upper chest strap and shoulders area, and like squish it just a little bit, move it the tiniest little
  bit down as well, so that we can fit in that little neck collar, the collar of his jacket for his neck, because
  that's missing from our one, and that makes his head look kind of very squished in. I guess that kind of does
  contribute to the RuneScape look, but I think you can give him just a teensy bit of a neck, of like the cylinder
  neck showing, and it won't ruin the cartoon look, but it will still make it more accurate."
- Small things: "Also needs a bunch of accuracy stuff fixed, like the badge on the side of his arms. Just little
  bug clippings and stuff that I see all over him, like his mustache clips through the hat. There's some clipping
  on the sash. Lots of little tiny accuracy fixes to be made."

## Owner's verdict on Warden v5 (2026-12-11, later the same day), and the v6 candidate

Judged: `builds\warden\20261211_144121_v5`. In the owner's words: "Sorry, pull the shoulder pads down again a
little bit like they were. Not sure why I told you to tuck them up, but they were good before. Other than that,
pretty much everything else looks great. Just his legs, like his quads, don't quite contact his torso. So like
those quads like extend up into the torso so you don't see that gap." Not recorded as an approval: it names two
changes, and nothing has been seen in-game.

**Candidate for the owner's eyes: `builds\warden\20261211_150028_v6`** (pak sha 3366CD7124C8, 2,468 triangles of
2,500, 3 draw calls, all build checks PASS). Not promoted, not installed, not approved, nothing committed.
`<build>\sheet\review_<view>.png` are stock | v5 as judged | v6 (front, threeq, back, side, torso, torso_back,
legs, legs_back, legs_low, shoulder). Posed renders: `work\diag\warden_dec11\v6_pose_*.png`, no holes or spikes.

What v6 changes against v5 (parts changed: `base`, `shoulder_cap`, nothing else):
1. Shoulder caps: the bottom rim is back at its v4 height (z 2.060, was 2.090 in v5) and most of the way back
   out (x 0.565; v4 0.572, v5 0.548); the widest ring is at x 0.588 (v4 0.598, v5 0.580). The lower top and the
   stock front/back depth from v5 stay, because the neck and the filled joins depend on them. My reading of
   "like they were": the lower edge, not the whole v4 cap. Ask if the owner meant more.
2. Thighs: the body's thigh narrowed to a stump 1 to 10 cm under the coat hem, which showed as a gap. Rules
   "thigh neck up" and "thigh top up" move the thigh's full-width ring to z 0.995, above the coat floor (0.973),
   so the thigh runs straight into the coat. The wide ring is now hidden, so the visible thigh tapers a little
   more evenly than in v5.

## Session 2026-12-11: Warden v5 candidate, built from the v4 verdict

**Candidate for the owner's eyes: `builds\warden\20261211_144121_v5`** (pak sha 94AD1634A573, 2,468 triangles of
2,500, 2,144 vertices, 3 draw calls, 131 bones, all build checks PASS). Not promoted, not installed, not approved,
not seen in-game, nothing committed. Sheets in `<build>\sheet\`: `warden_<view>.png` are stock | installed v2 |
v5; `review_<view>.png` are stock | v4 as judged | v5 (views front, threeq, back, side, head_front, torso,
torso_back, neck, neck_side, hips, gun_view, arm); `shade_<view>.png` are the same three in plain grey.
Posed renders: `work\diag\warden_dec11\v5_pose_*.png`. Next action: the owner's verdict on v5, in their words.

The generator was not touched and the cached body was not regenerated for these changes. Everything is in
`config\heroes\warden.json` and `scripts\hero_parts.py`.

What v5 does, point by point:
1. Neck: the body's neck ring and the loop under the jaw were shrunk and moved down to z 2.31 (rules "neck ring
   down", "jaw corner down", "under chin back", "under chin centre"), the top of the torso was lowered 3 cm
   ("torso top down", "tunic top front down"), and the collar is now a narrow stand collar (radius about 0.15 to
   0.20, was a wide low ring) tilted up at the back. About 6 cm of skin neck shows between jaw and collar.
   Paint rules "neck skin" and "collar shelf" colour the new neck and the shelf under the collar.
   First attempt left the jaw-corner vertices behind: they made a fin through the collar. Fixed by the two jaw rules.
2. Shoulder caps: lower (top 2.262, was about 2.30), 5 cm shallower front and back to match stock, bottom rim
   raised to 2.09 and tucked in to x 0.548 so it meets the outside of the arm. Rules "arm top slimmer / back /
   front" pull the arm top in under the rim.
3. Chest to shoulder and upper back: the 4 to 7 cm dip at the front armpit seam and the 8 to 10 cm groove at the
   back seam in the body are filled (rules "front armpit upper/lower", "back armpit upper/lower", "torso top
   corner"). Where cap and torso meet there is now a clear step instead of two nearly level surfaces.
4. Below the belt: painted, not cut. `coat_split` (front, apex at z 1.54, 30 cm wide at the hem) and `coat_vent`
   (back, from z 1.45) are darker wedges draped on the coat. A real cut was not made: it would show culled back
   faces and the thighs through the gap. This choice is the owner's to confirm.
5. Gun: 16 parts of the new kind `prism` on the gun's own bones, measured from the stock gun in a gun frame
   (recipe `"frames"`): receiver, cover, drum, D-handle with two struts, ribbed bellows, side lever, two plates,
   four pistons, core, stepped muzzle. 268 triangles (was one 76-triangle shape). The recipe lists
   `"parts_only": ["gun"]`; the generator section still names the gun so the body cache key did not change.
6. Small fixes: moustache and nose moved down so neither reaches the brim; arm badge is the stock three navy
   bands outlined in tan, folded round the sleeve (was two flat chevrons standing 4 cm off the arm at the edges);
   back strap lifted and moved clear of the cap (it had holes); the two big chest discs and the middle button
   moved to their stock places.

Parts changed against v4: base, collar, shoulder_cap, nose, moustache, both cross straps, cord, chin_strap,
button_top_l/r, button_mid_l; added badge + 3 stripes, coat_split, coat_vent, 16 gun parts; removed
chevron_upper/lower and the generated gun. Helmet, cuffs, pouches, buckle, low buttons, keys, club, handcuffs,
cage are unchanged.

New in `scripts\hero_parts.py` (all optional, older recipes build as before):
- Kind `prism`: a bar or cylinder between two points, with a stepped profile (`"sections"`), per-band colours
  and optional caps; `"frame"` names a local coordinate frame from the recipe's `"frames"` section.
- `"parts_only": [mesh]`: that mesh is built from parts alone, its generated version is ignored.
- `strip`: `"width_end"` (a wedge) and `"drape": n` (n strips side by side, each lying on the surface).
- `mark`: `"outline"` and `"hub"` (own shape), `"columns"` (a band as quads), `"wrap"` (fold round a limb; use it
  with columns, a fan outline lets the limb show through), `"on_plane"` (lie on another mark).
- shape `move`: `"scale"` about a point.
`scripts\compare_sheet.py`: `--view name=dx,dy,dz:cx,cy,cz:size[:cut]` adds cameras; column mode `grey`.

Checks: build checks PASS; a rerun with no change reports 0 changed parts; posed renders (bent joints, T pose,
arms overhead, arms forward) show no holes or spikes. With the arms straight out the caps stand up like small
fins, as they did in v4. Not run: `tests\Test-Safety.ps1` (none of its scripts changed), in-game.

Things to know:
- The game updated to build 27328434. `Make-Hero.ps1` re-fetched stock into `cache\27328434\` and regenerated
  the Warden body; it is identical to the old one (same vertices, same bones, stock `warden.vmdl` sha1 unchanged).
  **The installed paks have not been re-checked against this build.**
- Never edit the recipe's `"generator"` section unless a regeneration is wanted: it is part of the cache key,
  notes included.
- A body change far away can re-settle parts that take their place or weights from the nearest body surface
  (moving one vertex under the chin changed `cord` by millimetres and one cap vertex's weights). Not a bug in
  the rule; the nearest-surface search breaks ties differently.
- Patch scripts must keep line endings (open with `newline=""`); a text-mode rewrite turned three files to CRLF
  once and was undone.
- Intermediate test builds `builds\warden\20261211_14*_v5a` to `_v5i`, `20261211_145914_v6a` and `work\candidates\warden\*_det` are
  leftovers of this session, safe to delete.
- Paint rule "coat scraps" touches nothing and logs a warning each run.
- `C:\work` (seven stray PNGs from 2026-12-07) is still there for the owner to delete.

## Session 2026-12-07: Warden v4 candidate.

The owner typed "resume" in the older session ("Deadlock RuneScape graphics mod") on 2026-12-07. No other session
had written since 2026-12-03 22:00 (last commit `e5f16ff`), so that session is the one writer from 2026-12-07 on:
recipe, `hero_parts.py`, this file. The generator (`lowpoly_hero.py`, `lowpoly_loft.py`) was **not** edited.
Nothing was promoted, installed or approved. `tests\Test-Safety.ps1`: PASS, 0 failures. Nothing is committed.

**Candidate for the owner's eyes: `builds\warden\20261207_191940_v4`** (pak sha 9BEDDB678B5D, 2,209 triangles of
2,500, 3 draw calls, all checks PASS). Sheets in `<build>\sheet\`: `warden_<view>.png` are stock | installed v2 |
v4; `review_<view>.png` are stock | the candidate the owner judged on 2026-12-03 (`20261203_215955_gun`) | v4.
The owner has **not** seen it yet. Next action: show it, record the verdict in the owner's words.

What v4 does about the owner's five open changes (all in `config\heroes\warden.json`, section "shape" and the
part `shoulder_cap`):
1. Back of the knees: the cause was one trouser ring whose two back vertices sat 12 cm too far forward (the
   generator found no surface there). Rule "back of knee" puts them on the stock outline. Seen fixed in
   `warden_gun.png`.
2. Front chest seam: it was a slot 28 cm deep and 1 cm high under the tunic edge, lit as a hard dark line. Rules
   "chest seam front" / "chest seam side" fill it to a 2 cm step. The belly shape above it is unchanged.
3. Back seam: one ring dipped 4.4 cm; rule "back seam" leaves 1 cm.
4. Shoulders: new part `shoulder_cap` (kind `rings`, mirrored), five rings laid on the stock outline: slope from
   the collar to a tip at 0.598 m (stock 0.573, the old body 0.554), then back in to a sharp lower rim at 0.572
   that overhangs the sleeve. Two rules ("under shoulder cap", "web behind shoulder") lower the body vertices
   that would poke through it. It takes its weights from the body under it ("follow").
5. Symmetry: rule "left = right" (kind `mirror`) keeps the half at +X and rebuilds the other half as its mirror
   image, colours, lighting and bone weights included. Arms, legs and torso are now exact mirror images.

Parts changed against the judged candidate, and why (anything else would be a bug):
- `base`, `shoulder_cap`: intended.
- `chevron_upper`, `chevron_lower`: two fixes, see below.
- `buckle`, `button_low_l`, `button_low_r`, `button_top_r`, `chin_strap`, `cord`, `cross_strap_front`,
  `cross_strap_back`: they lie on the body and follow its surface; in the review sheets they look the same.
  `button_low_l` was nudged (z 1.85 -> 1.862, lift 0.013 -> 0.022) because it sat on the old seam edge and
  ended up under the strap.
- Unchanged byte for byte: helmet, helmet badge and button, nose, moustache, collar, cuffs, pouches, keys, club,
  handcuffs, cage, gun, `button_top_l`, `button_mid_l`, `buckle_inner`.

New in `scripts\hero_parts.py`:
- Recipe section `"shape"`, applied to the base before `"paint"`. Kinds: `move` (vertices in a box: `"by"` and/or
  `"set"`, `"mirror": true` for both sides) and `mirror`. Moved vertices and their neighbours get fresh smooth
  lighting normals, computed the way the generator does. Write shape boxes for the +X side with `"mirror": true`
  and keep the `mirror` rule last.
- Part kind `rings`: level eight-sided rings that need not share a centre (`"x": [from, to]`, `"y": [from, to]`,
  `"z"`), flat underside, low lid.
- **Bug fixed**: `mirrored()` only swapped bone names that end in `_L`/`_R`, so a mirrored part that follows
  the body kept names like `arm_upper_L_TWIST1`. In the judged candidate the right-arm chevrons were half
  skinned to the left arm (14 vertex weights) and would have drifted when the arms moved apart. Now
  `swap_side()` swaps the side token anywhere in the name; checked in the compiled model: right arm uses only
  `_R` bones.
- Mark option `"steady": true` (used by the chevrons only): a mark whose nearest spot on the body is an edge
  took the normal of whichever face the search met first, so it could turn when an unrelated part of the body
  changed. With `steady` it uses the direction to its guide point. It is opt-in because turning it on for all
  marks moved three buttons and the helmet badge, which the owner had liked as they were.

Checked on v4: comparison sheets (all views), grey shade renders front/back/side, and the compiled model posed
(bent joints, T pose, arms over the head, arms forward): no holes, spikes or parts left behind. In a T pose and
with arms up the caps bunch up into a small pad at the shoulder; they do not stand up like boards.
Not checked: in-game. Known and left alone: a few navy slivers of the body at the front of the armpit under the
cap rim (they were there before); the back cross strap still stops at the shoulder blade; paint rules
"coat scraps" and "neck scraps" now touch nothing and log a WARNING each run (their scraps were on the half that
is now mirrored; remove the rules if the mirror stays).

Mistake to know about: a Blender render script was given a relative output path and Blender resolved it against
the drive root, so seven PNGs were written to `C:\work\diag\warden_dec07\` (outside the project, against hard
rule 1). They were copied to `work\diag\warden_dec07\`; the removal of `C:\work` was blocked by the app and is
left to the owner. Always give Blender absolute output paths.

Still open from before, untouched: rehost warning "body group choices left with no mesh: on"; audit helper files
(`scripts\model_audit.py`, `scripts\tests\test_model_audit.py`) unreviewed and untracked; benchmark measurement;
After-Update script and RUNBOOK; laptop setup.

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
