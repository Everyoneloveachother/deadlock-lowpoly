# Deadlock Lite

## Windows playtest · Deadlock 27669078

**[Download all 73 models (.zip)](https://github.com/Everyoneloveachother/deadlock-lowpoly/raw/refs/heads/master/playtest/Deadlock-Lite-27669078/Deadlock-Lite-27669078.zip)** · [Installation, removal and full roster](playtest/Deadlock-Lite-27669078/)

This pack includes 44 heroes, six lane troopers, 21 neutral camp models, McGinnis’s turret and Silver’s wolf form. Both teams now have medics. Victor and Ivy join the revised Vindicta and rifle. The new models were tested in solo Midtown or a local replay. See the [test notes](playtest/Deadlock-Lite-27669078/#testing) for coverage and known limitations.

Close Deadlock and remove any older pack using its own installer. Extract the new ZIP to a fresh folder outside the game. Double-click **Install.cmd** and keep the folder for **Remove.cmd**. Setup verifies your Steam build and the 19 packages.

## Archived playtests for 27661533

These require the previous game build. For the latest pack, use the download above.

### Windows playtest with neutral camps · Deadlock 27661533

**[Download 44 heroes, 4 lane troopers and 21 neutral camp models (.zip)](https://github.com/Everyoneloveachother/deadlock-lowpoly/raw/refs/heads/master/playtest/Deadlock-Lite-27661533-Camps/Deadlock-Lite-27661533-Camps.zip)** · [Install, remove and see the roster](playtest/Deadlock-Lite-27661533-Camps/)

Close Deadlock, extract the ZIP and double-click **Install.cmd**. Keep that folder for **Remove.cmd**. Remove older packs first. The installer checks the Steam build before changing anything.

This combined pack includes the revised Vindicta and rifle. All 69 models passed the required file checks. This earlier build predates the private camp tests.

### Heroes and troopers only

### Windows playtest · Deadlock 27661533

**[Download 44 heroes and 4 lane troopers (.zip)](https://github.com/Everyoneloveachother/deadlock-lowpoly/raw/refs/heads/master/playtest/Deadlock-Lite-27661533/Deadlock-Lite-27661533.zip)** · [Install, remove and see the roster](playtest/Deadlock-Lite-27661533/)

Close Deadlock, extract the ZIP and double-click **Install.cmd**. Keep that folder for **Remove.cmd**. Remove older packs first. The installer checks the Steam build before changing anything.

This pack includes the revised Vindicta and rifle. All 48 included models passed file checks. Gameplay testing on this build is incomplete.

## Earlier builds and artwork

## Playtest for Deadlock 27627554

**[Download all 44 heroes and 4 lane troopers (.zip)](https://github.com/Everyoneloveachother/deadlock-lowpoly/raw/refs/heads/master/playtest/Deadlock-Lite-27627554/Deadlock-Lite-27627554.zip)** · [Install, remove and check the roster](playtest/Deadlock-Lite-27627554/)

This Windows pack includes the updated Nurse Harrow and Doorman, plus ranged and melee troopers for both teams. Extract the ZIP and use its included installer. The older setup commands below apply only to the five-character pack.

## Previous playtest

**[Game playtest · 1 of 38 heroes](playtest/Batched/)** · Mo & Krill. Built for Deadlock 27545739. In-game testing is pending.

## Batched · 38 heroes

**[Download all 38 Batched models (.zip)](https://github.com/Everyoneloveachother/deadlock-lowpoly/raw/refs/heads/master/models/Batched/Deadlock-Lite-Batched.zip)** · [Choose a hero](models/Batched/)

These rigged, low-poly GLB models open in Blender. Keep them outside the game’s add-ons folder. Playable characters require separate, verified VPKs. [Batched playtest builds](playtest/Batched/) are available separately.

## Four individual designs

**[Download all four 3D models (.zip)](https://github.com/Everyoneloveachother/deadlock-lowpoly/raw/refs/heads/master/models/Deadlock-Lite-models.zip)** · [View the gallery and download individual models](models/)

The model pack includes **Haze V13, Amber Ranged V3, Amber Melee V1 and Sapphire Melee V6**. Open the GLB files in a 3D viewer or Blender. The models are separate from the game add-ons below.

## Earlier five-character game pack

The existing pack includes **Victor, Vindicta, Ivy, Haze and Warden**. It uses an older Haze and contains no troopers. Compatibility checks for these packages found issues on Deadlock build 27334807. The 3D model update leaves the game packages unchanged.

**[Download the character pack (.zip)](https://github.com/Everyoneloveachother/deadlock-lowpoly/archive/refs/heads/master.zip)** · [Choose characters](#choose-characters) · [Update](#update) · [Remove](#remove-characters)

## Install all five

1. **Close Deadlock.** Click the download link above.
2. Open **Downloads**. Right-click **deadlock-lowpoly-master.zip** and choose **Extract All**, then **Extract**.
3. Open the extracted folder. If you see another **deadlock-lowpoly-master** folder inside, open it too. You should see **scripts** and **out** together.
4. Press **Ctrl + L** to highlight the folder address at the top. Type `powershell.exe` and press **Enter**. A window will open.

> Already using mods, or only want certain characters? [Check the file list first](#choose-characters). Setup can replace files with the same names.

**Enable add-ons.** Copy the line below. In the new window, press **Ctrl + V**, then **Enter**. This backs up the game configuration before changing it.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Patch-GameInfo.ps1
```

Wait for **PASS**. If you see **FAIL** or an error, stop and see [Troubleshooting](#troubleshooting).

**Install the characters.** Paste this second line into the same window and press **Enter**.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Install-Mods.ps1 -Source .\out\release
```

**You're done when the last line says PASS** and the installed and up-to-date counts add up to **5**. Close the window, start Deadlock through Steam and select one of the five characters. Keep the extracted folder for removal.

## Choose characters

Follow steps 1–4 and **Enable add-ons** above. Use this line **instead of** the all-five install line. It installs **Warden**. For a different character, replace just `pak41` with the code from the table. Run it once per character and wait for **PASS** each time.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Install-Mods.ps1 -Source .\out\release -Include pak41
```

| Character | Code | File in the game |
| --- | --- | --- |
| Victor | `pak06` | `pak06_dir.vpk` |
| Vindicta | `pak07` | `pak07_dir.vpk` |
| Ivy | `pak08` | `pak08_dir.vpk` |
| Haze | `pak40` | `pak40_dir.vpk` |
| Warden | `pak41` | `pak41_dir.vpk` |

**Already have mods?** In your Steam Library, right-click **Deadlock** and choose **Manage → Browse local files**. Open **game → citadel → addons**. If a different mod uses a name in the table, skip that character until you resolve the conflict. Enabling add-ons can load other mods in this folder too. If **addons** is missing, setup will create it.

## Update

Close Deadlock. Download the latest ZIP, extract it into a new folder and repeat the install steps for the characters you use. **No change needed** and **already up to date** are normal.

## Remove characters

1. Close Deadlock. Use the Steam instructions above to open **game → citadel → addons**.
2. Move only the files you installed from the table to a new folder on your Desktop. Leave other mods in place.
3. If you still use any add-ons, you're done. If you've removed the last one and enabled add-ons with this guide, repeat step 4 in the **extracted ZIP folder** and run the line below.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\Patch-GameInfo.ps1 -Disable
```

Wait for **PASS**, then restart Deadlock.

## Troubleshooting

| Problem | What to do |
| --- | --- |
| Can't find the script or folder | Make sure you extracted the ZIP. Repeat steps 3 and 4 from the folder containing **scripts** and **out**. |
| A file doesn't match `release.json` | Download a fresh ZIP and extract everything together into a new folder. |
| The message says **unmanaged** or **conflict** | Another tool may be managing the same files. Check that mod's instructions before changing anything. |
| The original models return after a game update | Close the game and repeat the install steps. If the models still look wrong, remove the pack until a compatible update is available. |
| Windows can't find `Get-FileHash` | Stop and open Windows PowerShell directly as shown in step 4. If the error persists, report it below. |
| Any other error | Stop and [report the problem](https://github.com/Everyoneloveachother/deadlock-lowpoly/issues). Include the exact message, hiding any personal folder names. |
