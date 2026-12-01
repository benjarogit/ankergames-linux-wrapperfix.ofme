# Half-Life: Alyx (265)

[← Games](../../../README.md) · [How it works](../how-it-works.md) · **Deutsch:** [Half-Life: Alyx](../../de/games/half-life-alyx.md)

| | |
|---|---|
| Store AppID | 546560 |
| Fix type | local Steam API (Goldberg `gbe_fork`) |
| Marker | `ColdClientLoader.ini`, bundled `steamclient64.dll` |
| On 0.1.35 | Steam dialog on the Valve logo, no menu |
| Result with fix | `[Networking] Network System Initialized` |
| Play button | asks **VR** or **NoVR** and the language once the start dialog is installed |

Half-Life: Alyx needs a Steam fix so the game starts at all. On top of that you
can install the HLA-NoVR mod to play without a headset. Both are set up once;
after that the AnkerGames **Play** button starts the game the way you want it.

Pick the track you need:

| Track | What you get | Needs a headset |
| --- | --- | --- |
| **A — standard** | Steam fix, VR build | yes |
| **B — NoVR** | Steam fix + HLA-NoVR mod | no |

Track B includes track A, so do A first if you are unsure.

## What this repository ships

Everything is a script in `scripts/`; you do not edit game files by hand.

| Script | What it does |
| --- | --- |
| `fix-half-life-alyx.sh` | installs the local Steam API stub (track A), optional `--language` |
| `prepare-half-life-alyx-launcher.sh` | installs the Play dialog and the other scripts into `~/.local/share/ankergames-linux/` |
| `half-life-alyx-starter.sh` | the dialog itself; `prepare-…` copies it there |
| `install-half-life-alyx-novr.sh` | installs or removes HLA-NoVR (track B) |
| `half-life-alyx-play.sh` | starts the game without the launcher |

> **AnkerGames will say the game files were changed.** That is expected: the fix
> replaces `steam_api64.dll` and moves Valve's two Steam client DLLs aside.
> Choose **Keep my files** — never verify or repair the game at this point.
> A repair restores Valve's DLLs and the Steam error is back. The launcher
> remembers the choice per game in `launch-choices.json`
> (`kept_files` → `steam_api64.dll`, `steamclient64.dll`) and skips the
> suggestion on later starts.

## The Play button asks what to start

AnkerGames 0.1.35 gives every game one set of launch arguments. VR and NoVR
need different arguments, so the setup installs a small **start dialog** into
the launcher's *Wrapper command* field. **Play** then asks:

![Start dialog on Play: VR, NoVR, Language and Do not start](../../../assets/half-life-alyx-starter-dialog.png)

| Choice | What starts |
| --- | --- |
| **Start in VR** | the VR build, no NoVR arguments (headset needed) |
| **Start without VR (HLA-NoVR)** | the mod, with `-novr -vsync +vr_enable_fake_vr 1` |
| **Install HLA-NoVR first** | shown instead of NoVR while the mod is missing |
| **Apply the Steam fix** | shown only if `steam_api64.dll` is still Valve's |
| **Language: ‹current›** | opens a second list with eight languages; the entry always shows the current one |
| **Do not start** | closes the dialog |

The language list writes `steam_settings/configs.user.ini` and
`supported_languages.txt` before the game starts, then returns to the start
menu, so you can pick a language and then VR or NoVR. The language is
remembered in those files; the mode is remembered in
`~/.config/ankergames-linux/half-life-alyx-mode`.

Only `hlvr.exe` gets the dialog. Other programs from **Launch into**
(`hlvrcfg.exe`, `resourcecompiler.exe`, …) are passed through unchanged, and
the launcher's GameMode and MangoHud switches still apply. Without `kdialog` or
`zenity` installed, the remembered mode is used directly.

The dialog lives in `~/.local/share/ankergames-linux/` together with the fix and
mod scripts, so it keeps working if you move or delete this checkout.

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
`~/.local/share/ankergames-linux/`, sets `game_launch.265.wrapper` in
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
stores that choice per game in `launch-choices.json`
(`kept_files` → `steam_api64.dll`, `steamclient64.dll`) and skips the repair
suggestion at launch.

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

Track A must be done first.

### 1 · Install the mod

Easiest: press **Play** and choose **Install HLA-NoVR first**. The starter
downloads `HLA-NoVR-steam_deck.zip` into `~/.cache/ankergames-linux` (about
130 MB), installs it, and shows the menu again — the NoVR entry is there now,
so pick it in the same session. The download needs `curl`.

By hand:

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

Verified here with Anker Launcher 0.1.35: the dialog appears in front of the
launcher, **Start without VR** starts exactly
`hlvr.exe -novr -vsync +vr_enable_fake_vr 1` (read from the process command
line), and the launcher reports `the game is on screen`. It also recognises the
Goldberg build and writes `steam_settings/achievements.json` plus the icons, so
the achievements tab stays populated.

## Switching between VR and NoVR

With the start dialog installed this is the **Play** button: pick **Start in
VR** or **Start without VR** each time. Nothing has to be edited and the mod
stays installed.

If you skip the dialog, the arguments field is the switch. Both commands work
with AnkerGames closed and only change that field:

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

**`Alt+F4` does not quit.** Use **SPIEL BEENDEN** / **QUIT GAME** in the main
menu, or close the game from AnkerGames. Keys only reach the game while its
window has focus; if another window is in front, click into the game first.

The first map loads as expected. Verified with
`+map a1_intro_world` (the balcony at the start of the game):

![First map after loading without VR](../../../assets/half-life-alyx-novr-gameplay.jpg)

## Language

German UI and subtitles are part of this build. The simplest switch is the
**Language: …** entry in the Play dialog: pick a language, pick VR or NoVR, and
the next start uses it. The dialog writes the setting before the game starts.

By hand (with AnkerGames closed):

```sh
./scripts/fix-half-life-alyx.sh "/mnt/daten/Games/AnkerGames/Games/Half-Life  Alyx-265/Half-Life Alyx/game" --language german
```

Both paths write `game/bin/win64/steam_settings/configs.user.ini`
(`[user::general] language=german`) and `supported_languages.txt`. Supported
codes are `english`, `german`, `french`, `spanish`, `schinese`, `russian`,
`japanese`, `latam`. Switch back with `--language english`; `--restore` removes
the setting together with the Steam fix.

Important: the emulator reads `configs.user.ini`, **not** `language.txt`. With
only `language.txt` set to `german` the menu stayed English in the test.

![German main menu after --language german](../../../assets/half-life-alyx-menu-german.jpg)

Verified: the main menu switches to German (`WEITER`, `SPIELE`, `OPTIONEN`,
`SPIEL BEENDEN`). The subtitles are in the build
(`hlvr/resource/subtitles/closecaption_german.dat`); the audio language was not
checked.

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
  choose **Keep my files** and re-run the script if the dialog returns.
- The start dialog needs `kdialog` or `zenity` (both are common; KDE and
  Cinnamon ship kdialog, GNOME ships zenity). Without them the last used mode
  is started without asking.
- Closing the dialog without starting makes AnkerGames show *Half-Life: Alyx
  didn't start* (`closed while it was starting, before its window opened`).
  That is the launcher reacting to the wrapper's exit, not a broken install.
  Close the notice and press Play again.
- Verified here: the start dialog and its language list, the fix-only launch
  (server `ss_active`, main menu), a NoVR start through Play, the German main
  menu, a loaded map, pause and main menu keys. Playing in a headset was not
  tested, and the world-space menu could not be clicked with synthetic input in
  this session, so selecting a menu row was left to the player.
- Fallback without the launcher:
  [`scripts/half-life-alyx-play.sh`](../../../scripts/half-life-alyx-play.sh)
  starts the game with the AnkerGames prefix and umu-run, and adds the NoVR
  options when `novr/pak01_dir.vpk` exists.
- Evidence: [`12-half-life-alyx-steam.txt`](../../../evidence/12-half-life-alyx-steam.txt).
