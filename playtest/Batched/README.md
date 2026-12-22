# Deadlock Lite · Batched playtest

**1 of 38 heroes** · Deadlock build **27545739** · **In-game testing pending**

These packages passed the build and model checks. They replace the appearance of existing heroes. The [38 GLBs](../../models/Batched/) are for viewing and editing. The older five-hero pack is separate.

| Hero | Game package | Embedded clips |
| --- | --- | ---: |
| Mo & Krill | [pak44_dir.vpk](https://github.com/Everyoneloveachother/deadlock-lowpoly/raw/refs/heads/master/playtest/Batched/pak44_dir.vpk) | 201 |

[Package sizes, checksums and review notes](release.json)

## Install the playtest on Windows

1. Close Deadlock. In Steam, right-click Deadlock, then select **Properties → Updates**. Check the build ID against the number above. Stop if it differs.
2. In Steam, choose **Manage → Browse local files**. Check **game → citadel → addons**. If a listed filename is already there or you use another mod for the same hero, stop and check for conflicts. Leave other mods alone.
3. [Download the project ZIP](https://github.com/Everyoneloveachother/deadlock-lowpoly/archive/refs/heads/master.zip) and **Extract All**. Open the extracted folder containing both **scripts** and **playtest**. Press **Ctrl + L**, type `powershell.exe` and press **Enter**.
4. Paste this line. It checks the playtest files without installing them. Stop if you see an error or the file count differs from the table.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Install-Mods.ps1 -Source .\playtest\Batched -WhatIf
```

5. If the check reports a missing add-ons search path, run this line and wait for **PASS**. It backs up the game configuration and enables add-ons.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Patch-GameInfo.ps1
```

6. Install only this playtest with the following line. Wait for **PASS**.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Install-Mods.ps1 -Source .\playtest\Batched
```

## Test and remove

Start Deadlock through Steam and use a private sandbox. Check the character picker, running, crouching, shooting, abilities, hit effects and ragdolls. For Mo & Krill, check the rider during Burrow, the weapon grip and the silhouette. The resting model measures about 4% taller than stock. Collision and animation data match the original game files.

To undo the test, close Deadlock and move only the listed VPKs you added out of **game → citadel → addons**. If you enabled add-ons just for this test and have no other mods, follow the [instructions for disabling add-ons](../../#remove-characters).
