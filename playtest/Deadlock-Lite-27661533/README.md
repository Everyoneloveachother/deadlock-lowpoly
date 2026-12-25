# Deadlock Lite for Windows

**[Download all 44 heroes and four lane troopers](https://github.com/Everyoneloveachother/deadlock-lowpoly/raw/refs/heads/master/playtest/Deadlock-Lite-27661533/Deadlock-Lite-27661533.zip)** · Steam build **27661533**

Includes the new Vindicta and rifle, Nurse Harrow and Doorman fixes, and Amber and Sapphire melee and ranged troopers. The 21 neutral camps, two medic models, McGinnis turret, Silver wolf and newer Victor and Ivy studies are still in development. The pack uses the earlier playable Victor and Ivy.

## Install

1. Close Deadlock. If you have an older pack, remove it with its own installer first.
2. Download the linked ZIP and choose **Extract All** into a new folder outside the game. Keep this folder for removal.
3. Double-click **Install.cmd**. Wait for **Installed** before opening Deadlock through Steam. Try a private session first.

The installer finds Steam, checks your build and verifies all 18 packages. If needed, it backs up the game configuration and enables addon loading. No Blender or Python installation is required. If setup stops, read the last message. A different game build requires a matching pack. Keep any other mods safe and resolve conflicts before retrying. Do not copy the ZIP into the game.

## Remove

Close Deadlock and double-click **Remove.cmd** in the same extracted folder. It moves only recorded, matching packages into the parked folder. It restores addon loading to off only if this copy enabled it, the addon folder is empty and the configuration is unchanged. Removal also works after a game update.

## Testing

All 48 models passed the required file checks for build 27661533. The audit recorded 151 warnings and 144 checks outside its coverage. Some materials and silhouettes differ from stock. Vindicta was sampled in private gameplay on 27660441. The four lane troopers were checked in a replay on 27627554. These files have not had a full gameplay pass on 27661533. This is a playtest.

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

[Package manifest](release.json) · ZIP SHA-256 `D64D35691E4C132C2791E5AA587675C65FAD5FE61F17C3148C2318FF1428CB36`
