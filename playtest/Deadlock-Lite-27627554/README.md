# Deadlock Lite | 44 heroes and 4 lane troopers

**Windows playtest for Steam build 27627554** · [Download the complete ZIP](https://github.com/Everyoneloveachother/deadlock-lowpoly/raw/refs/heads/master/playtest/Deadlock-Lite-27627554/Deadlock-Lite-27627554.zip)

Nurse Harrow's leeches now show up against her jar. The Doorman's door has gold details on reload and red details on parry. Both teams get melee and ranged troopers. Banner medics and loose debris keep the original game models. Team highlights and ability effects remain visible.

## Install

1. Close Deadlock. In Steam, check the build ID under **Properties → Updates**. Stop if it differs. Use **Manage → Browse local files** to check `game\citadel\addons`. Avoid overlapping mods or filenames. Keep other files safe. If upgrading from another pack, use that pack's removal instructions first.
2. Choose **Extract All** on the ZIP. Keep the extracted folder outside the game. Open the folder containing **scripts** and **models**. Keep it for removal. Use only the scripts in this download.
3. Press **Ctrl + L** in File Explorer, type `powershell.exe` and press **Enter**. Preview the install. Stop on any error or if the two package counts do not add up to 18.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Install-Mods.ps1 -Source .\models -WhatIf
```

4. Only if the preview warns that the add-ons search path is missing, run the next command. It backs up the configuration and enables add-ons, including any other add-ons in that folder. Wait for **PASS**.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Patch-GameInfo.ps1
```

5. Install the set and wait for **PASS**. Check for 18 installed or already up to date in total. Start Deadlock through Steam and try a private session. After a game update, check compatibility again.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Install-Mods.ps1 -Source .\models
```

The installer checks package hashes against `models/release.json`. If it detects Blender's Python it also checks package contents and conflicts. Without it, unrelated installed packages can prevent verification. Stop if a check fails.

## Remove

Close Deadlock. From the same extracted folder, preview removal. If the list matches the files you installed, run the second line. This moves matching files into `parked` and leaves unrecorded or changed files in place.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Uninstall-Mods.ps1 -WhatIf
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Uninstall-Mods.ps1
```

Only if you enabled add-ons here and no remaining mod needs them, undo the managed configuration with this command.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Patch-GameInfo.ps1 -Disable
```

## Package list

| File | Replacements |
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

## What was checked

All 48 models passed the required package and model checks against build 27627554. The audit also reports differences from stock, including materials and silhouettes. The two hero fixes were tested in private Midtown on 27620824. Those same files passed the updated stock checks. All four troopers were observed fighting and taking damage in a replay on 27627554. The tests sample gameplay and do not cover every ability or camera angle. The manifest leaves gameplay approval open. No performance benchmark is included.

[View the package manifest](release.json) · ZIP SHA-256 `7B45076B7AC04DEB70490AB1F431C25095A1D84C3975CD8B08C419C7F3D111D3`
