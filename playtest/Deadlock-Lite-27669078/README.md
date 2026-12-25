# Deadlock Lite for Windows

**[Download the 73-model playtest ZIP](https://github.com/Everyoneloveachother/deadlock-lowpoly/raw/refs/heads/master/playtest/Deadlock-Lite-27669078/Deadlock-Lite-27669078.zip)** · Deadlock Steam build **27669078**

Get all 44 heroes, six lane troopers, 21 neutral camp models, McGinnis’s turret and Silver’s wolf form in one install. Includes the revised Vindicta and rifle, refreshed Victor and Ivy, and both teams’ medics.

## Install

1. Close Deadlock. If you have an older pack, remove it with its own installer first.
2. Download the linked ZIP and choose **Extract All** into a new folder outside the game. Keep this folder for removal.
3. Double-click **Install.cmd**. Wait for **Installed** before opening Deadlock through Steam. Try a private session first.

The installer finds Steam, checks your build and verifies all 19 packages. If needed, it backs up the game configuration and enables addon loading. No Blender or Python installation is required. If setup stops, read the last message. A different game build requires a matching pack. Keep any other mods safe and resolve conflicts before retrying. Do not copy the ZIP into the game.

## Remove

Close Deadlock and double-click **Remove.cmd** in the same extracted folder. It moves only recorded, matching packages into the parked folder. It restores addon loading to off only if this copy enabled it, the addon folder is empty apart from an optional empty `replays` directory and the configuration is unchanged. Removal also works after a game update.

## Testing

Private Midtown and local replay checks on 27669078 covered the 27 new or revised models since the heroes and troopers pack. We saw 17 camp models at map locations and four through direct NPC spawns. We checked both medics through damage and breakup, Silver’s transformation and return, Ivy’s flight and landing, Victor’s reanimation, and turret placement, tracking, fire and expiry. The turret uses the game’s own range and height indicators. Both were checked against the stock files separately.

This is a playtest. The 19 packages passed the required file checks. The model audit also reported 257 warnings and 219 checks outside its coverage, including poses and external effects. Simplified silhouettes, shading and damage effects can differ from stock. The small mushroom’s eye can move outside its fixed hitbox. Use its colour only as a visual cue. The tests did not cover every ability, placement state or critical hit, or public matchmaking.

## Included models

| Package | Replacements |
| --- | --- |
| `pak06_dir.vpk` | Victor |
| `pak07_dir.vpk` | Vindicta |
| `pak08_dir.vpk` | Ivy |
| `pak09_dir.vpk` | Rat King |
| `pak10_dir.vpk` | Billy |
| `pak11_dir.vpk` | Rem |
| `pak40_dir.vpk` | Haze |
| `pak41_dir.vpk` | Warden |
| `pak42_dir.vpk` | Wraith |
| `pak44_dir.vpk` | Mo & Krill |
| `pak45_dir.vpk` | Seven, Baba, Paige, Lash, Graves |
| `pak46_dir.vpk` | Vyper, Solomon, Deadman Danny, Drifter, Nurse Harrow |
| `pak47_dir.vpk` | Holliday, Shiv, Violet, Infernus, Silver |
| `pak48_dir.vpk` | Kelvin, Viscous, The Doorman, Venator, Mina |
| `pak60_dir.vpk` | Amber Ranged, Amber Melee, Sapphire Ranged, Sapphire Melee |
| `pak61_dir.vpk` | Abrams, Dynamo, Apollo, Lady Geist, McGinnis |
| `pak62_dir.vpk` | Bebop, Sinclair, Calico, Yamato, Celeste |
| `pak63_dir.vpk` | Grey Talon, Paradox, Mirage, Pocket |
| `pak64_dir.vpk` | Theatre Puppeteer II, Barrel Mimic I, Large Drain Creature, Mushroom Large, Bookmoth, Rooftop Cerberus, Theatre Puppeteer I, Theatre Puppeteer III, Dock Creature, Drain Creature, Elite Lantern, Barrel Mimic II, Lantern, Mushroom Small, Park Watcher, Plant Large, Specimen, Plant Small, Street Trash, Underhand, Library Watcher, Amber Medic, Sapphire Medic, Silver Wolf, McGinnis Turret |

[Package manifest](release.json) · ZIP SHA-256 `D887FA4211749A4F220FE5AC2E70A9BCA67B618F0C7A5D1D7F130DF2866A99AF`
