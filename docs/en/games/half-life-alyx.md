# Half-Life: Alyx on Linux

[← Games](../../../README.md) · [Deutsch](../../de/games/half-life-alyx.md) · [**Download and installation**](#shared-setup)

This page documents a Linux fix for Half-Life: Alyx (AnkerGames game 265).
AnkerGames can use the findings and tested fix as a reference for its own
implementation. The scripts in this repository let players start Alyx
from **Play**.

| What you want to do | Section |
| --- | --- |
| Understand the failure and the fix | [Findings and proposal for AnkerGames](#findings-and-proposal-for-ankergames) |
| Play with a VR headset | [Steam fix for VR](#steam-fix-for-vr) |
| Play with a mouse and keyboard | [Steam fix with HLA-NoVR](#steam-fix-with-hla-novr) |

## Findings and proposal for AnkerGames

### Where startup fails

With Anker Launcher 0.1.35, this Alyx build stopped on the Valve logo.
Native Steam was running on Linux and signed in. The failure occurred
through **Play** and when starting the game directly under Proton.

```text
CNetworkSystem::InitSteamNetworking(): Need Steam Networking sockets
available to connect locally. Is Steam running?
```

![Steam Networking Sockets error on the Valve logo](../../../assets/half-life-alyx-steam-dialog.png)

The build ships a Windows Steam client DLL and a ColdClientLoader for
AppID `546560`. In the test, Wine’s Steam bridge forwarded the request to
the native Steam client. `ConnectToGlobalUser` failed for `546560` on the
test account, which did not have Alyx. The game log then showed
`SteamAPI_Init` failing, and the engine received no
`ISteamNetworkingSockets` interface. Placing the Windows client DLL in
the prefix still produced the same error.
[Startup log](../../../evidence/12-half-life-alyx-steam.txt)

### How the startup fix works

The fix script checks the checksum of a pinned `gbe_fork` build and sets
up its local Steam API for this Alyx installation. It replaces
`game/bin/win64/steam_api64.dll`, moves the bundled Windows client DLLs
aside, and sets AppID `546560`. It keeps backups of the original files
as `*.anker-linux.orig`. Afterward, the engine reported
`Network System Initialized` and reached the main menu.
[Fix script](../../../scripts/fix-half-life-alyx.sh)

AnkerGames could implement this as a Linux launch path specific to game 265.
The launcher can provide the appropriate Steam API at launch and account
for the expected file replacements during verification. After a repair or
update, it should check the installation again. AnkerGames can use its own
mode selector in **Play**. The wrapper passes
`-novr -vsync +vr_enable_fake_vr 1` when the player chooses NoVR.
[Launcher wrapper](../../../scripts/half-life-alyx-starter.sh)

### Why NoVR showed duplicate subtitles

Alyx’s flat subtitle HUD and VR panel were both visible on the monitor.
HLA-NoVR set `cc_spectator_only 1` during map initialization. With that
value, changing the panel height still left both copies visible. The Linux
starter patches the installed mod’s Lua script. When a map initializes in
NoVR, `cc_spectator_only 0` and `cc_vr_vertical_offset -1000` together move
the VR panel offscreen. The flat subtitles remain visible. The change runs
inside the mod’s existing `-novr` branch.
[Subtitle fix](../../../scripts/half-life-alyx-novr-subtitles.py) ·
[Screenshot after the fix](../../../evidence/12-half-life-alyx-subtitles-fixed.jpg)

### Why a quickload stopped all pickups

HLA-NoVR binds F9 to `vr_enable_fake_vr 0;vr_enable_fake_vr 0;load quick`.
The binding switches fake VR off before the load and nothing switches it on
again. Without fake VR the flat camera keeps the
pitch it had when the key was pressed (63 degrees down in the test), the fixed
reticle is not drawn and the use trace produces no prompt, so nothing can be
picked up. Moving the mouse only changed the yaw.

The starter changes the F9 binding in `novr.lua` to
`vr_enable_fake_vr 1;load quick`. Fake VR is already active when the
engine reads the save. Enabling it later during player activation in v3
could move the camera outside the saved room. The starter removes that
older patch when upgrading.
[Patch script](../../../scripts/half-life-alyx-novr-subtitles.py) ·
[Before the fix](../../../assets/half-life-alyx-novr-quickload-before.jpg) ·
[After the fix](../../../assets/half-life-alyx-novr-quickload-after.jpg)

### Why NoVR warned about VR save files

The warning comes from the mod. It looks for `prop_hmd_avatar` and shows
`VR_SAVE_NOT_SUPPORTED`. That test cannot work with the way NoVR is started:
with `-novr +vr_enable_fake_vr 1` the engine creates the HMD avatar, both VR
hands and `point_hmd_anchor` on every map, and the next save stores them
(checked on a fresh NoVR map). Every save NoVR wrote therefore contains the
class, and the warning returned on each load of a NoVR save.

The patch shows the warning only when the avatar is present and the save has
no `novr_precachemodels` entity. The mod spawns that entity on every map, so
every save it wrote contains it; a save from VR does not. The tested
NoVR save no longer triggered the warning. A control test reproduced the
warning with the marker check removed.

### Telling VR starts and NoVR starts apart

The starter passes `-novr` for NoVR. All three patches run inside the mod’s
existing `-novr` guard. A dry run confirmed that the VR launch has no NoVR
arguments. Loading a NoVR save with a headset was not tested.

The starter records the first quicksave or autosave it finds in
`~/.cache/ankergames-linux/starter.log`. It checks `quick.sav` first and
`autosave.sav` second. An example from the corrected run:

```text
mode=novr lang=german fix=1 novr=1 save=novr:quick.sav
```

`novr` means the file contains the NoVR marker. `vr` means it contains a VR
avatar without the NoVR marker. The starter logs `unknown` when neither is
present and `none` when there is no matching file.

## Shared setup

You need an AnkerGames installation of Alyx, `python3`, `curl`, and
`kdialog` or `zenity` for the dialogs. The Steam fix
needs `7z` or `bsdtar`. To install NoVR, you need `bsdtar` from libarchive.

1. Download [`alyx-linux-fix.zip`](https://github.com/benjarogit/ankergames-linux-wrapperfix.ofme/releases/download/alyx-linux-v4/alyx-linux-fix.zip) and extract it.
   The ZIP contains only the five setup scripts. Open the extracted folder
   containing `scripts/`.
2. Close AnkerGames completely so the launcher does not overwrite its
   configuration when it exits.
3. Open a terminal in the extracted folder. The fix script downloads the
   required Steam API automatically. Replace the example path with the
   `game` directory of your Alyx installation. This directory must contain
   `bin/win64/hlvr.exe`.

   ```sh
   sh scripts/fix-half-life-alyx.sh "/path/to/Half-Life Alyx/game" &&
     sh scripts/prepare-half-life-alyx-launcher.sh --starter
   ```

4. Open AnkerGames and press **Play** for Alyx. If AnkerGames reports modified
   files, choose **Keep my files**. Repairing the files restores the original
   Steam DLLs.
   The arrow next to **Play** also lists the `hlvr.exe` executable under
   **Launch into**.

   ![Alyx in the AnkerGames launcher with Play and the Launch into menu open](../../../assets/half-life-alyx-launch-into.png)

5. Choose the game language in the first dialog.

   ![Alyx starter language selection with German as the current language](../../../assets/half-life-alyx-starter-language.png)

6. Choose the start mode in the second dialog.

   The screenshot shows an earlier version of the dialog. With the mod
   installed, the current starter also shows **Update HLA-NoVR**.

   ![Alyx starter dialog with Start in VR and Start without VR](../../../assets/half-life-alyx-starter-dialog.png)

## Steam fix for VR

1. Choose **Start in VR (needs a headset)**. The starter uses the regular VR
   launch options.
2. Check that the game gets past the Valve logo and reaches the main menu.
   You need a configured VR headset to play.

## Steam fix with HLA-NoVR

1. Choose **Install HLA-NoVR first** and confirm the download if the starter
   prompts you. The starter resolves the current commit of the official
   Steam Deck/Linux branch, `steam_deck`, and downloads that exact build.
2. When the mode selection returns, choose **Start without VR (HLA-NoVR)**.
   On subsequent launches you can choose this mode directly.
3. Check for **NOVR Version** in the main menu. Start a new game when
   switching from VR. You can continue an existing NoVR save. The patches for
   duplicate subtitles and for the quickload are applied automatically when
   starting NoVR.

![Alyx main menu after starting NoVR through AnkerGames](../../../assets/half-life-alyx-novr-menu-launcher.jpg)

<details>
<summary>Missing start dialog, failed mod download, or returning Steam error</summary>

- Under **Manage → General → Start with**, check that `hlvr.exe` is selected.
  If Gamescope is enabled for Alyx, turn it off for the start dialog.
- **Update HLA-NoVR** downloads the current build, just like a fresh install.
  If that option is missing, reinstall the starter from the current ZIP with
  `sh scripts/prepare-half-life-alyx-launcher.sh --starter`.
- To install a specific archive you have already downloaded, pass it as the
  second argument to
  `sh scripts/install-half-life-alyx-novr.sh "/path/to/game" "/path/to/mod.zip"`.
  This installs the revision contained in that archive.
- If the Steam error returns after a repair or reinstall, close AnkerGames
  and repeat the shared setup. Choose **Keep my files** at the next prompt.

</details>

<details>
<summary>NoVR opens in a small window or shows black borders</summary>

Alyx stores its last display mode in `game/hlvr/cfg/video.txt`. If it was
started in a window earlier, it can open in a window again the next time
you press **Play**.

1. Exit Alyx.
2. In AnkerGames, open **Manage → General → Launch arguments** for Alyx.
   Remove `-windowed` if present and add `-fullscreen`. If Alyx still uses
   the old window resolution, include the desired resolution. For a
   1920 × 1080 display, use `-fullscreen -w 1920 -h 1080`.
3. Start Alyx again through **Play → Start without VR (HLA-NoVR)**. The
   starter passes these display options to Alyx.

</details>

<details>
<summary>E does not pick up objects in Russell’s lab</summary>

In the tested case this started with **F9**. A quickload switches fake VR
off, and in that state the reticle and the pickup prompt disappear and the
camera keeps the pitch it had when the key was pressed. The current starter
updates the F9 binding on launch
([why a quickload stopped all pickups](#why-a-quickload-stopped-all-pickups)).
Start NoVR once through **Play** so the patched script is installed.

1. Check that the reticle is drawn in the middle of the screen. If it is
   missing, check that you have the current starter. You can reinstall it
   from the current ZIP with `sh scripts/prepare-half-life-alyx-launcher.sh --starter`
   and start NoVR again.
2. Move close to a loose object, aim directly at it and press **E**. The
   prompt `[E] Pick Up/Drop Object` must appear before the key does anything.
3. With the console available, `bind e` shows the binding. If **E** has
   another binding, `bind e "+useextra"` restores the NoVR binding.

The **VR save not supported** warning alone does not establish how the
save was created. The patch suppresses this false warning when the save
contains the NoVR marker.
[Version file](https://github.com/HLANoVR/HLA-NoVR/blob/steam_deck/game/hlvr/scripts/vscripts/version.lua) ·
[NoVR quickload binding](https://github.com/HLANoVR/HLA-NoVR/blob/0d29fc0486f89b3da6fdbb2517c0a50638320e90/game/hlvr/scripts/vscripts/novr.lua#L1233)

</details>

## Tested

| Check | Observation |
| --- | --- |
| Start with the Steam fix alone | Steam networking initialized and the main menu opened. Headset gameplay was not tested. |
| NoVR launch through AnkerGames | **Play** opened the NoVR main menu. The mod was installed from a local archive during testing. The download from the dialog was not tested. |
| NoVR map load | `a1_intro_world` and `a3_hotel_lobby_basement` loaded using launch arguments. |
| NoVR subtitles | The installed wrapper was invoked with `umu-run` and the AnkerGames prefix. On the loaded map, “Halte weiter Stellung.” appeared once in the flat HUD. |
| VR start after the patches | Wrapper dry run passed `hlvr.exe` without NoVR flags and did not run the patch script. Headset gameplay was not tested. |
| NoVR quickload on a NoVR save | `quick.sav` in `a1_intro_world_2` was loaded with F9. `vr_enable_fake_vr` was 0, the view stayed at 63 degrees down, no reticle and no pickup prompt. After `vr_enable_fake_vr 1`, the view was level, the reticle was drawn and `[E] Pick Up/Drop Object` appeared on the cup. The pickup itself was not triggered by this test. |
| VR save warning | The installed patch was exercised on a fresh `a1_intro_world` and on a NoVR save: no warning entity. With the `novr_precachemodels` condition removed for the test, the warning appeared again, so a save without the NoVR stamp still warns. |
| Save written by NoVR | `save novr_fresh_test` on a fresh NoVR map stored `prop_hmd_avatar`, `hl_prop_vr_hand` and `point_hmd_anchor`, which is why the old check marked NoVR saves as VR. |

<details>
<summary>Screenshots of the loaded map, the subtitle fix and the quickload fix</summary>

![First map a1_intro_world loaded in NoVR mode](../../../assets/half-life-alyx-novr-gameplay.jpg)

![Duplicate subtitles before the fix](../../../evidence/12-half-life-alyx-subtitles-double.jpg)

![One visible subtitle line after the fix](../../../evidence/12-half-life-alyx-subtitles-fixed.jpg)

![After F9: no reticle, no pickup prompt, camera on the floor](../../../assets/half-life-alyx-novr-quickload-before.jpg)

![Same save with fake VR restored: reticle and pickup prompt on the cup](../../../assets/half-life-alyx-novr-quickload-after.jpg)

</details>

[Full test log](../../../evidence/12-half-life-alyx-steam.txt)
