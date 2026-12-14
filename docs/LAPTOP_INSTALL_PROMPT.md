You are on my laptop. Your only job: put the hero models from my private GitHub repository into Deadlock on
this laptop. Nothing else.

## Get the files

- The repository is `https://github.com/Everyoneloveachother/deadlock-lowpoly` (private). The project folder on
  this laptop is `C:\DeadlockModding`.
- Run `git --version`.
  - If git is installed and `C:\DeadlockModding` does not exist, run
    `git clone https://github.com/Everyoneloveachother/deadlock-lowpoly.git C:\DeadlockModding`.
    A GitHub sign-in window may open; tell me, and I sign in myself. Never type or ask for my password or a token.
  - If `C:\DeadlockModding` already exists and is a clone of this repository, run `git pull` in it.
    If it exists but is not, stop and ask me.
  - If git is not installed, do not install it. Ask me to download the repository myself (Code > Download ZIP on
    GitHub, while signed in) and to unpack it so that `C:\DeadlockModding\scripts` exists. Wait for me.
- Check that `C:\DeadlockModding\scripts\Install-Mods.ps1` and `C:\DeadlockModding\out\release\release.json`
  exist. If not, stop and tell me.
- Download nothing else and install no software.

## Install (only these steps)

Run every script with `powershell.exe -NoProfile -ExecutionPolicy Bypass -File <script> <arguments>`, from
`C:\DeadlockModding\scripts`.

1. Deadlock must be closed. If a Deadlock process is running, ask me to close the game and wait.
2. `Patch-GameInfo.ps1 -WhatIf`. Show me what it would do, then run `Patch-GameInfo.ps1`.
   This adds the addons search path to the game's `gameinfo.gi`; without it the game ignores the models. It backs
   the file up first. Do not pass `-ConVarsFile` or any other option: no graphics settings are changed.
3. `Install-Mods.ps1 -Source ..\out\release -WhatIf`. It must say the paks match `release.json` and end with a
   dry-run PASS. Then run `Install-Mods.ps1 -Source ..\out\release`.
4. Check the result yourself: list the `.vpk` files in
   `<Steam library>\steamapps\common\Deadlock\game\citadel\addons` and compare each one's SHA-256
   (`Get-FileHash`) with `C:\DeadlockModding\out\release\release.json`. Do not run `Get-ModState.ps1`: it needs
   Python, which this laptop does not have.

## Rules

- If any step prints FAIL or an error, stop and show me the output. Do not work around it, retry with other
  options, or edit any script.
- Do not change game, Steam or Windows settings, `video.txt`, launch options or convars. Do not run benchmarks,
  PresentMon, Python or Blender. Do not touch `pak01_*.vpk` or the game's `maps` folder.
- Write only inside `C:\DeadlockModding` and the game's `addons` folder; `gameinfo.gi` changes only through
  `Patch-GameInfo.ps1`.
- Do not commit or push anything to GitHub.
- `C:\DeadlockModding\CLAUDE.md` describes the whole project (building heroes on the desktop). Its hard rules
  apply here too, but none of its building work does: you only install.

## When done, tell me

- Which paks are installed (pak06 Victor, pak07 Vindicta, pak08 Ivy, pak40 Haze, pak41 Warden) and that their
  hashes match `release.json`.
- To start Deadlock, queue for a match and cancel once, to check that matchmaking still starts.
- How to undo it all, from `C:\DeadlockModding\scripts`: `Uninstall-Mods.ps1`, then `Patch-GameInfo.ps1 -Disable`.

To update later (after new heroes were pushed from the desktop), give me the same prompt: `git pull` or a fresh
ZIP, then steps 1-4 again. Step 2 then reports that nothing needs changing, and step 3 replaces only the paks that
changed.
