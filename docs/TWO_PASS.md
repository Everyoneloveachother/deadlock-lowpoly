# Deadlock Lite art direction

Keep the character recognisable in silhouette, then give the model the handmade charm of an early RuneScape character. Preserve the proportions that make each hero distinct. A tall, narrow hero stays tall and narrow. A soft, round head can matter more than the whole costume.

Use this method for each new hero, including every member of a batch. A focused revision starts from the chosen edition and changes only the requested feature.

## Before modelling

1. Look at the current stock character from the front, side and rear, at gameplay distance and in a characteristic pose. Identify the active equipment and special forms. Save the stock build, model path, pose and camera.
2. Compare the original low-poly Victor, Vindicta and Ivy with their stock versions when those references are available. Look for what the artist left out. Use the Batched collection for more examples of the same decisions. Respect each hero's own anatomy.
3. Write a short brief. Which shapes identify the hero in shadow? Which marks still matter at gameplay size? What can merge into a larger colour or shape? Which joints, props or costume panels need to move separately?

## Pass 1 · Build a recognisable V1

Block out the head, rib cage, pelvis, limbs and feet at stock scale. Match the stance, head height, shoulder width, taper of the hips, hand positions and reach. Keep negative spaces such as the gap between a weapon and a coat. Check the rear view early. Players see the back of their hero while moving.

Add the few shapes that carry identity, then the equipment and colours that explain the action. Establish the grip, muzzle, stance and attachment points before refining a weapon. Keep moving pieces independent. A V1 should already identify the hero without a nameplate.

Save an editable V1, its model and a posed render. Compare with stock at the same scale. Correct proportion drift before simplifying.

## Pass 2 · Give V2 its character

Keep V1 intact. Make deliberate edits to each region. A reduced triangle count alone tells you nothing about whether the second pass succeeded.

| Region | What to try | What to watch for |
|---|---|---|
| Head and face | Keep the jaw, brow, ears or round cheek line that carries the expression. Try a wedge, a pair of eye shapes or a single colour mark. | A generic oversized head, tiny facial anatomy or elaborate pupils can erase the expression. |
| Hair and headwear | Group locks into a few uneven masses. Keep a distinctive fringe, bun, hat or pointed tip. | Repeating spikes, individual strands and perfect spheres often feel manufactured. |
| Torso and limbs | Use broad, unequal planes with a few soft transitions. Vary ring spacing, taper and angles around the anatomy. Balance left and right while letting the facets differ. | Even hexagonal tubes, identical bevels and random vertex noise all distract from the pose. |
| Shoulders and joints | Let a sleeve end, cuff or tucked shoulder form an intentional angular seam. Give the bend enough volume. | A seam must stay covered on the inward swing. A gap to the background, a twisted wrist or a pinched armpit needs a repair. |
| Hands and feet | Start with a mitten and a broad wedge boot. Add a folded thumb, one knuckle, heel or sole when it clarifies contact. | Preserve a stable grip and a planted sole. Avoid separate fingers by default. |
| Weapons and kit | Keep the profile and working ends. Group a backpack into one large mass. Use a few planes to suggest barrels, bow limbs or a suppressor. | Check the firing direction, second hand and rear silhouette. Preserve gameplay cues and all required states. |
| Colour and shading | Use large, clear colour areas, soft shading within a mass and crisp breaks at garment edges. Retain a special gradient or bright accent where it distinguishes the hero. | Avoid black comic outlines, painted reflections on every plane and a uniformly faceted surface. Preserve the game's own visibility and status effects. |

Look for places to simplify further and places where an extra plane would help. Round a cheek while leaving a boot blunt. Let a coat have an uneven outline while the hands stay balanced. If V2 loses an identifying feature, restore that part from V1 and compare again.

### Examples from the project

- **Kelvin** keeps his huge uneven mitten, pale fur, beard and bedroll. Let those shapes carry the design. Merge small pack straps and boot seams.
- **Viscous** needs two dark eyes, a glint and a simple green dome. The dark grip and small boots give the limbs scale.
- **Paige** reads through the glasses, swept hair and books. Keep the palms and boots chunky so those features have room.
- **Rem** needs the broad cheek and ear silhouette, big eyes and Santa hat. Protect the outline from the side as well as the front.
- **Haze** stays lean. Her bow tie, chest knives and twin short suppressors deserve more care than incidental folds on the pack.
- **McGinnis and Grey Talon** benefit from a few deliberate gaps. Separate the rotary barrels or the arrow shafts just enough to read at distance.

For troopers and other small units, judge the silhouette at lane distance. Keep faction colour, head shape, weapon and damage states readable. A simple rounded hand wrapped around the shaft can be enough. For larger units, preserve the stance, attack silhouette and visible state changes.

## Review every pair

- Render stock, V1 and V2 with matching camera, scale, pose and lighting. Compare front, profile, rear and the usual gameplay angle. Look at the thumbnail before zooming in. If the silhouette only works close up, revisit the large shapes.
- Check hands against weapons, shoulders, neck, waist, hems and feet in motion. Sample ready, run, crouch and rest, then relevant attacks, reloads and ability changes. Check the source if a clip appears frozen. Record any unavailable checks.
- Use one-sided rendering and a plain grey lighting pass to expose backwards faces, missing interiors, shading seams, duplicate surfaces and stretching. Keep intentional slits and joint overlaps. Fix cross-leg stretching by giving each side room to move.
- Save the technical findings before the art review. For a changed feature, compare the selected version on the left with the revision on the right in the pose that exposed the issue. Keep a strong V2 unchanged when it already works. For remote review, put the requested renders directly in chat.
- Keep the editable sources, stock identity, both versions, checks and selected revision together. Use **Batched** as the collection label. Record each hero's actual version separately. A batch label carries no approval or installation status.

## Efficiency and release

Choose geometry for readability and motion. Aim for a substantial reduction from the equivalent stock state. Compare the same active equipment and the most demanding simultaneous combination. Record triangles, materials, texture cost and draw calls. There is no artistic triangle quota or mandatory percentage. Spend detail where it earns its place. Use measured benchmarks for performance claims.

Build scripts can impose additional constraints on deployable assets. Keep their checks intact. If a candidate fails, preserve it and the evidence, diagnose the failing feature and continue independent work. Keep visual selection, package validation, private playtesting, approval, installation and publication separate.

## Using the project on another PC

Check the file types first. A Batched GLB is a rigged model for viewing and editing. The downloadable GLBs omit stock animation clips and show one equipment configuration. They cannot be installed as Deadlock add-ons. A VPK is an installable package format. Check that it is the right hero, version and game build and that validation passed.

For a laptop installation, look for a verified VPK and matching release record for each requested hero. Check existing add-ons and preserve a rollback path. Leave the existing game setup alone if only GLBs are available.

For a laptop build, first check the local Deadlock build, free space, Blender, official Workshop Tools, Source 2 Viewer and available project sources. A public checkout may lack private recipes, state mappings and validation tools. Recover any missing inputs from the build workspace or prepare them from the matching local stock files. Fit and test one hero before expanding a new build route.

Preserve the stock rig, motion, equipment switches, hitboxes, collisions, attachment points, silhouettes, outlines and ability cues. Verify the compiled model and package against stock and test the exact candidate in private play. Report what actually loaded, what was observed and what remains unverified.

If you only have the public checkout, report which heroes have GLBs, which have verified VPKs and which are actually installed. Keep the original release and any unrelated add-ons intact.
