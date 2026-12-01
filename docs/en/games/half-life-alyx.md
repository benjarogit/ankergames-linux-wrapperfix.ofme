# Half-Life: Alyx (265)

[← Games](../../../README.md) · [How it works](../how-it-works.md) · **Deutsch:** [Half-Life: Alyx](../../de/games/half-life-alyx.md)

| | |
|---|---|
| Store AppID | 546560 |
| Fix type | local Steam API (Goldberg `gbe_fork`) |
| Marker | `ColdClientLoader.ini`, bundled `steamclient64.dll` |
| On 0.1.35 | Steam dialog on the Valve logo, no menu |
| Result with fix | `[Networking] Network System Initialized` |
| Play button | asks the language, then VR or NoVR |

Half-Life: Alyx needs a Steam fix so the game starts at all. On top of that you
can install the HLA-NoVR mod to play without a headset. Both are set up once;
after that **Play** starts the game the way you want.

| Track | What you get | Needs a headset |
| --- | --- | --- |
| **A — standard** | Steam fix, VR build | yes |
| **B — NoVR** | Steam fix + HLA-NoVR mod | no |

Track B includes track A, so do A first if you are unsure.

## Quick start

Close AnkerGames, then run these two commands from this repository:

```sh
./scripts/fix-half-life-alyx.sh "/mnt/daten/Games/AnkerGames/Games/Half-Life  Alyx-265/Half-Life Alyx/game"
./scripts/prepare-half-life-alyx-launcher.sh --starter
```

Start AnkerGames and press **Play**. The dialog asks the language first, then
**Start in VR** or **Start without VR (HLA-NoVR)**. While the mod is missing,
the second dialog offers **Install HLA-NoVR first** instead.

That is the whole setup — the two tracks below only explain what it does.

## What you need

| | |
| --- | --- |
| AnkerGames | 0.1.35 with game 265 installed; the launcher must be closed while you run the scripts |
| Dialogs | `kdialog` (KDE, Cinnamon) or `zenity` (GNOME); without either, Play starts the saved mode |
| Downloads | `curl` for the emulator and the mod, `bsdtar` or `7z` for the emulator archive |
| Configuration | `python3` — `prepare-…` edits `preferences.json` with it |

You do not download anything else by hand: the scripts fetch the pinned
emulator build (SHA256 checked) and the mod if you ask for it.

Everything is a script in `scripts/`; you never edit game files by hand.

| Script | What it does |
| --- | --- |
| `fix-half-life-alyx.sh` | installs the local Steam API stub (track A), optional `--language` |
| `prepare-half-life-alyx-launcher.sh` | installs the Play dialog and the other scripts into `~/.local/share/ankergames-linux/` |
| `half-life-alyx-starter.sh` | the dialog itself; `prepare-…` copies it there |
| `install-half-life-alyx-novr.sh` | installs or removes HLA-NoVR (track B) |
| `half-life-alyx-play.sh` | starts the game without the launcher |
| `install-half-life-alyx-novr.ps1` | the same mod install for Windows (untested) |
| `half-life-alyx-starter.ps1` | the same two questions as a Windows window (untested) |

> **AnkerGames will say the game files were changed.** That is expected: the fix
> replaces `steam_api64.dll` and moves Valve's two Steam client DLLs aside. The
> prompt appears at the next Play and is labelled in English — choose
> **Keep my files** (the option that keeps your files), never repair or verify.
> A repair restores Valve's DLLs and the Steam error comes back. The launcher
> remembers the choice per game in `launch-choices.json`
> (`kept_files` → `steam_api64.dll`, `steamclient64.dll`, `steamclient.dll`)
> and skips the prompt on later starts.

## The two questions on Play

AnkerGames 0.1.35 has one launch-arguments field per game, and VR and NoVR need
different arguments. The setup therefore installs a small **start dialog** as
the launcher's *Wrapper command*. **Play** asks twice:

![Language list of the start dialog](../../../assets/half-life-alyx-starter-language.png)

1. **Language** — the languages this build ships, with the current one marked.
2. **What to start.**

![Start dialog: VR, NoVR and Do not start](../../../assets/half-life-alyx-starter-dialog.png)

| Choice | What starts |
| --- | --- |
| **Start in VR** | the VR build, no NoVR arguments (headset needed) |
| **Start without VR (HLA-NoVR)** | the mod, with `-novr -vsync +vr_enable_fake_vr 1` |
| **Install HLA-NoVR first** | shown instead of NoVR while the mod is missing |
| **Apply the Steam fix** | shown only if `steam_api64.dll` is still Valve's |
| **Do not start** | closes the dialog |

The language list writes `steam_settings/configs.user.ini` and
`supported_languages.txt` before the game starts. The mode is remembered in
`~/.config/ankergames-linux/half-life-alyx-mode` and is the **first** entry
next time, so pressing Enter twice keeps your last choice instead of switching
to VR. With the mod installed and no remembered choice, "Start without VR" is
first; without the mod, "Start in VR" is.

Only `hlvr.exe` gets the dialog. Other programs from **Launch into**
(`hlvrcfg.exe`, `resourcecompiler.exe`, …) are passed through unchanged, and
the launcher's GameMode and MangoHud switches still apply. Without `kdialog` or
`zenity`, Play starts the saved mode with the language from the last run.

The dialog lives in `~/.local/share/ankergames-linux/` together with the fix and
mod scripts and the launcher's icon, so it keeps working if you move or delete
this checkout.

**If you close the dialog without starting**, AnkerGames reports *Half-Life:
Alyx didn't start* with `hlvr.exe closed while it was starting, before its
window opened`. That is the launcher's interpretation of the wrapper ending
without a game window — nothing is broken and no file is missing. Choose
**Close** on that dialog (or **Dismiss** on the game page) and press Play again.
A wrapper cannot tell 0.1.35 "the user cancelled"; that is one of the
suggestions in our AnkerGames feature request.

## Track A · standard start (Steam fix only)

### 1 · Apply the fix

Close AnkerGames, then run:

```sh
./scripts/fix-half-life-alyx.sh "/mnt/daten/Games/AnkerGames/Games/Half-Life  Alyx-265/Half-Life Alyx/game"
```

The script downloads the emulator (pinned version, checksum verified) and
changes five entries in `game/bin/win64/`:

| File | Action |
| --- | --- |
| `steam_api64.dll` | replaced by `gbe_fork` `release-2026_09_27` |
| `steamclient64.dll` | moved to `steamclient64.dll.anker-linux.orig` |
| `steamclient.dll` | moved to `steamclient.dll.anker-linux.orig` |
| `steam_appid.txt` | written as `546560` |
| `steam_settings/steam_appid.txt` | created with `546560` |

All originals stay in the folder; `--restore` puts them back. The script
touches nothing else, and no download is needed after the first run (cache:
`~/.cache/ankergames-linux`). Offline or manual download: fetch
`emu-win-release-vs22.7z` from
[gbe_fork release-2026_09_27](https://github.com/Detanup01/gbe_fork/releases/tag/release-2026_09_27)
(SHA256 `300186c3…e11c85`), unpack it and copy
`release/regular/x64/steam_api64.dll` (SHA256 `70d9826a…445ea9`) over
`game/bin/win64/steam_api64.dll`.

### 2 · Install the start dialog

Still with AnkerGames closed:

```sh
./scripts/prepare-half-life-alyx-launcher.sh --starter
```

The script copies the starter, the fix script and the mod installer to
`~/.local/share/ankergames-linux/`, takes the launcher's icon from the installed
AppImage, sets `game_launch.265.wrapper` in
`~/.config/net.ankergames.launcher/preferences.json`, and clears the launch
arguments field so the dialog alone decides. Environment variables, GameMode,
MangoHud and Gamescope settings stay as they are.

Check the same fields in **Manage → General**:

| Field | Value |
| --- | --- |
| Start with | `hlvr.exe` — change it if the launcher picked `hlvrcfg.exe` |
| Launch arguments | empty (the dialog adds the NoVR flags) |
| Environment variables | none required |
| Wrapper command | `~/.local/share/ankergames-linux/half-life-alyx-starter.sh` |

**When AnkerGames says files were modified, choose _Keep my files_.** A repair
would restore the original DLLs and the Steam dialog comes back. The launcher
stores that choice per game in `launch-choices.json` and skips the suggestion at
launch.

### 3 · Play

Press **Play** and choose **Start in VR**. This is the VR build and needs a
headset. The fix-only launch was tested: the game starts, the local server
reaches `ss_active` and the main menu opens — without a headset it cannot go
further, and playing in a headset was not tested. `game/hlvr/console.log` shows
the Steam handshake (add `-condebug` to the launch arguments for one run, then
remove it again):

```
[Networking] Got ISteamNetworkingSockets user interfaces from steam client
[Networking] Network System Initialized
name[ 0 ] changing from 'unnamed' to 'gse orca'
[Server] CNetworkGameServerBase::SetServerState (ss_dead -> ss_waitingforgamesessionmanifest)
```

## Track B · start with the NoVR mod

Track A must be done first. The mod is
[HLA-NoVR](https://github.com/HLANoVR/HLA-NoVR) — download
`HLA-NoVR-steam_deck.zip` from its
[releases](https://github.com/HLANoVR/HLA-NoVR/releases) if you prefer to keep
the archive yourself.

### 1 · Install the mod

Easiest: press **Play**, pick the language, and choose **Install HLA-NoVR
first**. The starter downloads the archive into `~/.cache/ankergames-linux`
(about 130 MB), installs it, and shows the menu again — the NoVR entry is there
now, pick it in the same session.

By hand, with the archive already downloaded:

```sh
./scripts/install-half-life-alyx-novr.sh \
  "/mnt/daten/Games/AnkerGames/Games/Half-Life  Alyx-265/Half-Life Alyx/game" \
  ~/Downloads/HLA-NoVR-steam_deck.zip
```

That adds `novr/`, `novr_viewmodels/`, `hlvr_addons/novr/`, `hlvr/scripts/`,
`hlvr/cfg/skill_manifest.cfg` and two search paths in `hlvr/gameinfo.gi`.
`--restore` removes the added files and puts the two patched files back.

### 2 · Play

Press **Play** and choose **Start without VR (HLA-NoVR)**. AnkerGames starts
`hlvr.exe -novr -vsync +vr_enable_fake_vr 1`; the main menu shows
`NOVR Version: <date>` in the top left corner.

![NoVR main menu after pressing Play in AnkerGames](../../../assets/half-life-alyx-novr-menu-launcher.jpg)

Save games from the VR version are not compatible with the mod; start a new
game. Controls, FOV and bindings are edited in
`game/hlvr/scripts/bindings.lua` as described in the mod's FAQ.

Verified here with Anker Launcher 0.1.35: **Start without VR** starts exactly
`hlvr.exe -novr -vsync +vr_enable_fake_vr 1` (read from the process command
line), and the launcher reports `the game is on screen`. It also recognises the
Goldberg build and writes `steam_settings/achievements.json` plus the icons, so
the achievements tab stays populated.

## Windows

The game files are the same; only the fix is Linux-specific, because Proton has
no Windows Steam client to talk to. For trying the mod on Windows:

1. Download `HLA-NoVR-steam_deck.zip` from the
   [mod releases](https://github.com/HLANoVR/HLA-NoVR/releases).
2. Unpack it and copy its `game` folder over your installation, merging the
   folders when Explorer asks.
3. **Manage → General → Launch arguments**: `-novr -vsync +vr_enable_fake_vr 1`.

Or, in PowerShell (removes itself with `-Uninstall`):

```powershell
.\scripts\install-half-life-alyx-novr.ps1 -GameDir "C:\Games\AnkerGames\...\game" `
    -Source "$env:USERPROFILE\Downloads\HLA-NoVR-steam_deck.zip"
```

`half-life-alyx-starter.ps1` asks the same two questions as a small Windows
window — language first (only when `bin\win64\steam_settings` exists, i.e. the
build uses the local Steam emulator), then VR / NoVR / install — and starts
`hlvr.exe` with the matching arguments. Keep it next to the installer script:

```powershell
.\scripts\half-life-alyx-starter.ps1 -GameDir "C:\Games\AnkerGames\...\game"
```

**Not tested:** everything here was written and verified on Linux. The
PowerShell installer follows the Linux script file by file, and the starter
window reuses its questions, but neither ever ran on Windows — `pwsh` is not
installed on the machine this was written on. Whether AnkerGames for Windows
accepts a wrapper command at all was not checked either; start the script from a
shortcut if it does not. If the Windows build uses Steam's own client, the
language comes from Steam and the language window is skipped.

## Switching between VR and NoVR

With the start dialog installed this is the **Play** button: pick **Start in
VR** or **Start without VR** each time. Nothing has to be edited and the mod
stays installed.

Without the dialog, the arguments field is the switch. Both commands work with
AnkerGames closed and only change that field:

```sh
./scripts/prepare-half-life-alyx-launcher.sh --novr   # NoVR start
./scripts/prepare-half-life-alyx-launcher.sh --vr     # VR start (NoVR flags removed)
```

Why the dialog exists: the split button next to **Play** opens **Launch into**,
but that menu only picks a program from the install folder — it has no
arguments of its own:

![Launch into menu in AnkerGames](../../../assets/half-life-alyx-launch-into.png)

Adding the game twice does not work either. **Add a game that isn't on
AnkerGames…** refuses the same executable:

> That program belongs to Half-Life: Alyx, which is already in your Library.
> Choose it from that game's Launch into menu.

![Add a game refuses a second entry for the same executable](../../../assets/half-life-alyx-add-game-blocked.png)

A visible choice in the Play menu would need per-entry arguments. The launcher
already stores `launch_profiles` with `arguments`; 0.1.35 just does not show or
edit them, which is what our AnkerGames feature request suggests. Until then,
the wrapper is the switch.

## Controls and quitting in NoVR

The mod maps the keys itself (`game/hlvr/scripts/bindings.lua`). Tested in a
real session:

| Key | Result |
| --- | --- |
| `ESC` | nothing — the game has no pause on `ESC` |
| `P` | pause / resume (`PAUSED` overlay) |
| `M` | back to the main menu (saves first: `F5`) |
| `F5` / `F9` | quick save / quick load |
| `~` or `C` | console |

**`Alt+F4` does not quit.** Use **QUIT GAME** in the main menu, or close the
game from AnkerGames. Keys only reach the game while its window has focus; if
another window is in front, click into the game first.

The first map loads as expected. Verified with `+map a1_intro_world` (the
balcony at the start of the game):

![First map after loading without VR](../../../assets/half-life-alyx-novr-gameplay.jpg)

## Language

The first dialog on Play sets the language. It lists the languages this build
ships — the 28 codes of
`game/hlvr/resource/subtitles/closecaption_<code>.dat` — with the current one
marked. Choosing one writes `game/bin/win64/steam_settings/configs.user.ini`
(`[user::general] language=<code>`) and `supported_languages.txt` before the
game starts.

By hand (with AnkerGames closed):

```sh
./scripts/fix-half-life-alyx.sh "/mnt/daten/Games/AnkerGames/Games/Half-Life  Alyx-265/Half-Life Alyx/game" --language german
```

Codes are the Steam API names: `english`, `german`, `french`, `spanish`,
`italian`, `portuguese`, `brazilian`, `latam`, `russian`, `polish`, `czech`,
`dutch`, `danish`, `swedish`, `norwegian`, `finnish`, `hungarian`, `romanian`,
`bulgarian`, `greek`, `turkish`, `ukrainian`, `schinese`, `tchinese`,
`japanese`, `koreana`, `thai`, `vietnamese`. `--restore` removes the setting
together with the Steam fix.

Verified: German (`WEITER`, `SPIELE`, `OPTIONEN`, `SPIEL BEENDEN`) and Italian
(`CONTINUA`, `SALVATAGGI`, `INIZIA NUOVA PARTITA`, `ESCI DAL GIOCO`). The other
codes are offered because the build ships their subtitle data; they were not
launched here.

![Italian main menu](../../../assets/half-life-alyx-menu-italian.jpg)

Important: the emulator reads `configs.user.ini`, **not** `language.txt`. With
only `language.txt` set to `german` the menu stayed English in the test. The
subtitles are in the build (`closecaption_<code>.dat`); the audio language was
not checked.

## Subtitles

The NoVR start switches the subtitles on before the game window opens:

```
-novr -vsync +vr_enable_fake_vr 1 +cc_subtitles 1 +closecaption 1 +hlvr_closed_caption_type 1 +cc_spectator_only 1
```

`hlvr_closed_caption_type 1` is "Subtitles" (`0` none, `2` subtitles and closed
captions). The arguments win over the saved settings, so every start through
Play comes up with subtitles; the VR start leaves your options untouched.

HL:Alyx draws captions with two renderers: the flat HUD line
(`panorama/layout/hud.vxml_c`, `.TextSubtitle`, Arial 32 px) and a VR panel in
front of the camera (`panorama/layout/worldui_text_subtitle.vxml_c`, Arial
40-160 px, types the line out). In fake VR both can run, and the same sentence
then appears twice: once large in the flat HUD, once small and half typed out.
`cc_spectator_only 1` (option "Spectator window only") is the switch that keeps
the caption in the flat HUD. The mod sets it only after the map has loaded, so
the starter now sets it before the game starts.

If a line still appears twice, press `M` → `Options` → `Subtitles` and use
these two entries:

| Entry | Values | Effect |
| --- | --- | --- |
| Spectator window only | on / off | keeps the caption in the flat HUD |
| Text size | small / medium / large | size of the VR panel |

## Symptom

The game stops on the Valve logo with this dialog, although Steam is running
and logged in:

```
CNetworkSystem::InitSteamNetworking(): Need Steam Networking sockets
available to connect locally. Is Steam running?
```

![The Steam dialog](../../../assets/half-life-alyx-steam-dialog.png)

The same dialog appears when `hlvr.exe` is started directly, through
`steamclient_loader_x64.exe`, or after copying Valve's real
`steamclient64.dll` into the prefix.

## Why

The build ships Valve's **Windows** `steamclient64.dll` next to
`steamclient_loader_x64.exe` (ColdClientLoader, `AppId=546560`). On Windows the
loader points the game at the running Windows Steam client, and that client
serves any app ID. Under Proton there is no Windows client: Wine's Steam bridge
forwards the calls to the native Linux client, and that client only serves apps
the account owns. Measured with the native client library on the same account:

| App | Account owns it | `ConnectToGlobalUser` |
| --- | --- | --- |
| 480 Spacewar | yes | `1` |
| 1070560 Steam Linux Runtime | yes | `1` |
| 546560 Half-Life: Alyx | no | `0` |

`SteamAPI_Init` therefore fails, `ISteamNetworkingSockets()` stays `NULL`, and
the engine aborts. The game's own log says it plainly:

```
[S_API FAIL] Tried to access Steam interface SteamUtils011 before SteamAPI_Init succeeded.
```

The NoVR mod's FAQ describes the same dialog for "not a Steam version of the
game", so a working launch path comes first.

## Limits

- The emulator logs a local user (`gse orca`) and keeps its data in the game
  folder. Achievements are local: AnkerGames reads and writes
  `steam_settings/achievements.json` and the icons. Steam friends, cloud saves
  and online lobbies are not available.
- A repair of modified files (or reinstalling the game) undoes the Steam fix;
  choose **Keep my files** and re-run the script if the prompt returns.
- The start dialog needs `kdialog` or `zenity`. Without them the saved mode is
  started without asking. Every start adds one line to
  `~/.cache/ankergames-linux/starter.log` (mode, language, the exact command) —
  the first place to look when the wrong mode came up.
- Closing the dialog without starting makes AnkerGames show *Half-Life: Alyx
  didn't start* (`closed while it was starting, before its window opened`).
  That is the launcher reacting to the wrapper's exit, not a broken install.
  Close the notice and press Play again.
- Verified here: the language and mode dialogs, the fix-only launch (server
  `ss_active`, main menu), a NoVR start through Play, German and Italian menus,
  a loaded map, pause and main menu keys. Playing in a headset was not tested,
  and the world-space menu could not be clicked with synthetic input in this
  session, so selecting a menu row was left to the player.
- Fallback without the launcher:
  [`scripts/half-life-alyx-play.sh`](../../../scripts/half-life-alyx-play.sh)
  starts the game with the AnkerGames prefix and umu-run, and adds the NoVR
  options when `novr/pak01_dir.vpk` exists.
- Evidence: [`12-half-life-alyx-steam.txt`](../../../evidence/12-half-life-alyx-steam.txt).
