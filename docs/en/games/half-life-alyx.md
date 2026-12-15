# Half-Life: Alyx on Linux

[← Games](../../../README.md) · [Deutsch](../../de/games/half-life-alyx.md) · [**Download and installation**](#shared-setup)

This page documents a Linux fix for Half-Life: Alyx (AnkerGames game 265).
AnkerGames can use the findings and tested fix as a reference for its own
implementation. The scripts in this repository let players start Alyx
from **Play** and apply fixes for specific HLA-NoVR interactions and prompts.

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

### Pickup problems after F9

One test after F9 showed problems with the camera and reticle. The camera
changes in v3 and v4 were withdrawn. When upgrading, v5 restores the mod’s
original F9 binding. Picking up objects is a separate issue and was not
verified as fixed. [Test log](../../../evidence/12-half-life-alyx-steam.txt)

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

The starter passes `-novr` for NoVR. The subtitle and warning patches run inside the mod’s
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

### Why the Quarantine Zone window hint was missing

HLA-NoVR connects its crouch-jump tutorial during a fresh map start.
The map enables that tutorial trigger only while the green crate is in
position below the window. In v11 the starter adds a NoVR hint on the
balcony outside the window. It displays the configured jump and crouch
keys in German or English, works when loading an existing save nearby,
and does not require the crate to be moved.
[In-game screenshot](../../../evidence/12-half-life-alyx-window-hint.jpg)

## Shared setup

You need an AnkerGames installation of Alyx, `python3`, `curl`, and
`kdialog` or `zenity` for the dialogs. The Steam fix
needs `7z` or `bsdtar`. To install NoVR, you need `bsdtar` from libarchive.

1. Download [v20 with the Linux x86-64 launcher](https://github.com/benjarogit/ankergames-linux-wrapperfix.ofme/releases/download/alyx-linux-v20/alyx-linux-launcher.zip) for the key editor, or [the five setup scripts](https://github.com/benjarogit/ankergames-linux-wrapperfix.ofme/releases/download/alyx-linux-v20/alyx-linux-fix.zip) for the standard dialogs. Extract one archive and open the folder containing `scripts/`.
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

5. With the launcher package and NoVR installed, choose the language and VR or NoVR in the same window, then select **Play**. With the standard dialogs, choose the language first.

   ![Alyx starter language selection with German as the current language](../../../assets/half-life-alyx-starter-language.png)

6. If the standard dialogs appear, choose the start mode. The starter can offer a Linux fix update before
   showing the mode selection.

   This is the mode selection after HLA-NoVR has been installed.

   ![Alyx starter dialog with Start in VR and Start without VR](../../../assets/half-life-alyx-starter-dialog.png)

### Linux fix updates

Starting with v10, the starter checks the repository's published Alyx fix
releases on GitHub at most once every 24 hours when you press **Play**.
It compares the release number with the installed version. If a newer release
is available, a dialog shows both versions and asks whether to install it.
After confirmation, the starter shows that the download is running, verifies the ZIP
against the checksum from GitHub and reports the result. If you decline or
GitHub is unavailable, you can start the game with the installed version.

If you use the AnkerGames AppImage and **Play** stops before the language
dialog, install v20 manually. Use the same steps if you already use an older
version. Close AnkerGames, extract the package in [step 1](#shared-setup), and run
`sh scripts/prepare-half-life-alyx-launcher.sh --starter` once from it.
v16 keeps the AppImage's bundled libraries out of the system dialog tools,
Python and UMU.
This update check covers the Linux fix scripts. The HLA-NoVR mod is installed
through **Install HLA-NoVR first**.

## Steam fix for VR

1. Choose **Start in VR (needs a headset)**. The starter uses the regular VR
   launch options.
2. Check that the game gets past the Valve logo and reaches the main menu.
   You need a configured VR headset to play.

## Steam fix with HLA-NoVR

1. Choose **Install HLA-NoVR first** and confirm the download if the starter
   prompts you. The starter resolves the current commit of the official
   Steam Deck/Linux branch, `steam_deck`, and downloads that exact build.
   A progress window shows the download and installation phases. The starter
   reports the result and returns to the mode selection.
2. When the mode selection returns, choose **Start without VR (HLA-NoVR)**.
   On subsequent launches you can choose this mode directly.
3. Check for **NOVR Version** in the main menu. Start a new game when
   switching from VR. You can continue an existing NoVR save.

The starter applies these HLA-NoVR fixes automatically when you choose
**Start without VR (HLA-NoVR)**.

- Use one subtitle display and avoid the false VR warning for NoVR saves.
- Restore the mod's original **F9** quickload binding after older fixes.
- Provide a pickup fallback and a prompt for the Scout figure in Russell's lab.
- Correct the pistol shot origin on the tested Alyx build.
- Show the crouch-jump prompt at the chapter 2 window. With the default
  bindings, press **Space**, then hold **Ctrl** in the air as you move through.
- Restore the missing multitool when loading a save from the start of
  the Quarantine Zone. Press **1** on the main keyboard to equip it.
  Aim at a round Combine socket and use **left click** to activate it.
- Collect loose ammo and resin within reach with one press of **E**.
- Show how to free the blocked train doors in Chapter 2 when you aim
  at the metal bar holding a door shut.
- Restore the icons in the NoVR weapon selector.
- Show the next action when you aim at a nearby health station.

### NoVR in v20

Version 20 carries forward the Hotel fixes made after v18. It compacts
the desktop guide and uses smaller, lighter text for the guide, pocket items
and selected weapon. It moves pocket labels closer to the health HUD
and uses upright bold rather than italics for the affected German radio
caption in NoVR. The original German caption archive is unchanged.
The caption override does not address every possible subtitle rendering issue.

For the affected NoVR build, the starter restores the missing Combine
Suppressor entry. The enemy in the processing plant can attack again, even if
you saved directly in front of it. This change only affects the known NoVR
archive.

In the processing plant, walk up to the chain-link gate with the red handle. Aim at the mesh and press **E** once. The gate uses its normal interaction.

If the colored lines disappear on the second circuit in the processing plant, scan its port again with the multitool. Your rotations are preserved.

In the distillery, walk up to the first white sliding door with a red latch. Aim at the door panel or handle and press **E** once. Give the door a moment to slide open.

After the elevator loses power, the roll-up gate back to the freezer stays open. If an older NoVR save is blocked there, loading it reopens the gate while the first circuit is unfinished. The elevator doors and wiring puzzle are unchanged.

With both circuits complete, aim directly at the red button inside the cabin and press **E** once. Give the scene a moment to start. If Jeff stalls on the same spot, the NoVR fix resumes his original sequence without skipping the ride.

### NoVR controls and the Hotel basement

In the AnkerGames launcher, open **Key bindings** to take over an assigned key. Check the previous action and select **Take over** or **Cancel**. Taking the key leaves the previous action **Unassigned**. Changes apply when you select **Play** in NoVR mode. **F7** and **F8** remain reserved as fallback keys.

**Page Up** and **Page Down** change game volume by five percentage points. In the parking garage, the HUD shows **[E] / [J] Exit** while mounted. Your current Interact key replaces **E** if remapped. **J** appears only when available.

**F10** exits the game from the default main menu. The key editor requires the launcher package. Automatic updates only refresh the scripts.

Press **P** to pause or resume the game. If you remapped Pause in the launcher, use your chosen key. Once the credits appear, press **Interact** (**E** by default) to skip them and continue to the next scene.

**E** still interacts. **I** runs `impulse 101` for the all-weapons and
ammo loadout. **O** toggles god mode. **F8** and **F7** remain alternative
keys if they are not used in NoVR's `bindings.lua`. Keys used there are not
overwritten. The upper-right guide shows the available shortcut and the
current noclip status next to its key (default **L**). Pressing **O** or **F7**
briefly shows “God mode: On” or “Off”. Cheats are enabled for the current game
session only when one of the loadout or god-mode shortcuts is pressed.

At the Hotel elevator, aim at the picture and press **E** to clear the
picture and backing. The electrical panel still uses the original puzzle.
In the basement, pick up the Reviver heart with **E**. With the heart in a
pocket, approach the front of the power unit, aim at it, and press **X**. If
both pockets are full, aim at clear floor and free a slot with **X** before
picking up the heart. [Hotel test log](../../../evidence/17-half-life-alyx-hotel-heart-socket.txt)

In the control room higher up in the hotel, use **E** to pick up the
rapidfire weapon and its magazines from the tray to release the crates.
If the tray is already empty in your save and the passage is still blocked,
aim at the crates and press **E**. Use **E** again to push the loose crates
out of the way.

![Alyx main menu after starting NoVR through AnkerGames](../../../assets/half-life-alyx-novr-menu-launcher.jpg)

<details>
<summary>Missing start dialog, failed mod download, or returning Steam error</summary>

- Under **Manage → General → Start with**, check that `hlvr.exe` is selected.
  If Gamescope is enabled for Alyx, turn it off for the start dialog.
- To explicitly reinstall the mod, exit Alyx and run
  `HLA_STARTER_MODE=install sh scripts/half-life-alyx-starter.sh umu-run "/path/to/game/bin/win64/hlvr.exe"`.
  This fetches the current Linux build. A normal launch through **Play**
  starts the installed mod.
- To install a specific archive you have already downloaded, pass it as the
  second argument to
  `sh scripts/install-half-life-alyx-novr.sh "/path/to/game" "/path/to/mod.zip"`.
  This installs the revision contained in that archive.
- If the Steam error returns after a repair or reinstall, close AnkerGames
  and repeat the shared setup. Choose **Keep my files** at the next prompt.

</details>

<details>
<summary>NoVR opens in a small window or shows black borders</summary>

On Wayland, a saved fullscreen mode can carry over a smaller resolution
from an earlier session. For NoVR the starter requests a borderless window
at the desktop resolution reported by XWayland on single-monitor setups.
With multiple monitors or unavailable dimensions, it requests cooperative
fullscreen (`-coop_fullscreen`). Explicit display arguments take priority.

1. Exit Alyx and open **Manage → General → Launch arguments** in AnkerGames.
2. Remove old display arguments to use the automatic setting with a saved
   fullscreen mode. To choose the size yourself, enter the dimensions of
   your desktop, for example `-windowed -noborder -w 1920 -h 1080`.
3. Start Alyx through **Play → Start without VR (HLA-NoVR)**.

</details>

<details>
<summary>E does not pick up objects in Russell’s lab</summary>

If you already set up the starter, extract the current script package
and run `sh scripts/prepare-half-life-alyx-launcher.sh --starter` with
AnkerGames closed. Then launch Alyx via **Play → Start without VR
(HLA-NoVR)**.

1. Press **F9** to load your existing quicksave where Russell is waiting
   for an object.
2. A hint near the hologram table points you to the small Scout figure.
   Aim directly at it and press **E**. The figure follows your view
   while you carry it.
3. Walk up to the hologram table, aim at the middle of the map and
   press **E** again to set the figure down. Russell continues speaking
   once the figure lands there.

The fix unblocks the Chapter 1 hologram table. Picking up and placing the
Scout figure was confirmed after loading an existing NoVR quicksave with
**F9**. Russell asks for an object during the scene. The fix lets you
complete the task with the Scout figure. After the table trigger fires,
**E** returns to the regular interaction controls.

The **VR save not supported** warning alone does not establish how the
save was created. The patch suppresses this false warning when the save
contains the NoVR marker.
[Version file](https://github.com/HLANoVR/HLA-NoVR/blob/steam_deck/game/hlvr/scripts/vscripts/version.lua) ·
[NoVR quickload binding](https://github.com/HLANoVR/HLA-NoVR/blob/0d29fc0486f89b3da6fdbb2517c0a50638320e90/game/hlvr/scripts/vscripts/novr.lua#L1233)

</details>

<details>
<summary>Continue through the gate after Russell’s lab</summary>

1. Pick up the pistol and the magazine Russell throws into the courtyard.
   Walk close to the magazine, aim at it and press **E**.
2. Press **R** to reload. If the ammo counter is visible, it shows the
   rounds in the magazine.
3. Stand in front of the chain-link gate and shoot the padlock. If the
   gate is still closed, open it with **E**.

In the tested Windows game build under Proton, NoVR pistol shots started
at the map origin. **v9** corrects the shot origin at NoVR startup for
that build. After restarting, load your existing save and shoot the
intact padlock with the regular left mouse button. The starter verifies
the game build and applies the correction in the running process.

The floating glove can still appear after using the gravity gloves.
[Valve developer commentary on the padlock](https://combineoverwiki.net/wiki/Developer_commentary/Half-Life:_Alyx) ·
[Test log](../../../evidence/12-half-life-alyx-steam.txt)

</details>

<details>
<summary>Health, resin or ammo is missing from the NoVR HUD</summary>

Alyx’s monitor HUD shows health and resin at lower left and ammo at lower
right. The larger ammo number is the rounds in the magazine. The smaller
number is the reserve. `HPHV` means the wrist pockets contain a health
syringe and a health station canister.

**v16** restores the lower HUD on the verified Windows Alyx build under
Proton. Start NoVR through the Linux starter and load the existing save.
The starter checks the game build and applies the correction in memory.
The save and original game files stay intact. The patch also hides the
placeholder above the ammo counter because NoVR leaves the symbol blank.

For a smaller health and resin HUD, put a percentage from 50 to 150 in
`~/.config/ankergames-linux/half-life-alyx-hud-size`. Try `90` for a slightly
smaller display. Alyx uses a separate renderer for ammo and wrist pockets.

[Valve’s monitor HUD guide](https://help.steampowered.com/en/faqs/view/0903-351B-CFB0-FB08) ·
[Test log](../../../evidence/12-half-life-alyx-steam.txt)

</details>

<details>
<summary>Pick up ammo and resin or free a train door in Chapter 2</summary>

- Move close to a loose magazine or piece of resin, aim at it and press **E** once.
  At close range the fix sends it straight to the inventory. NoVR's
  gravity-glove interaction still applies at a distance.
- Aim at the metal bar across the train door. The hint tells you to shoot the
  bar to free the door. The hint also works after loading a save with the
  bar still in place.

</details>

<details>
<summary>Add ammo without using impulse 101</summary>

If you only need ammo, use a targeted command in the NoVR developer console:

- Pistol: `hlvr_addresources 30 0 0 0`
- Shotgun: `hlvr_addresources 0 0 6 0`

v17 fixes `impulse 101` on the tested NoVR game build. The HUD shows
the weapon you are holding and a single ammo counter. Use the commands
above if you only want to change specific resources.
[Verification log](../../../evidence/13-half-life-alyx-novr-impulse-101.txt)

</details>

<details>
<summary>Free the shotgun winch in the tunnel</summary>

At the tunnel winch beneath the suspended shotgun, aim at the jammed rod
and press **E** once the scene has enabled the winch. The rod drops free
without using ammo.

The shotgun uses its own shells. If its ammo display is `0/0`, pick up
shotgun shells with **E**. Select the shotgun with **3**, confirm the
selection with the left mouse button and press **R** to load it. **Q**
switches back to the last weapon when it has ammo.

</details>

<details>
<summary>Use a health station with an empty canister slot</summary>

The blue outline shows where a healing canister goes. If your health is
full, you can leave the station and continue.

1. Pick up a healing canister with **E**. Open the station with **E** if
   the hand pad is still folded away.
2. Aim at the round slot with the blue outline and place the canister
   there. If the canister went into a wrist pocket, aim at the slot from
   close range and press **X** to take it back out.
3. Aim at the lit hand pad and hold **E** to heal.

</details>

<details>
<summary>Alyx stalls before the main menu</summary>

If the launcher keeps waiting for the game window or Alyx stalls at the logo,
try `-sdlaudio` under **Manage → General → Launch arguments** for Alyx. On the
tested Linux system, this reached the NoVR main menu and opened an audio
stream.

</details>

In NoVR gameplay, press **C** to open the developer console and **Esc** to close it.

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

## Full pockets and bottles

When both pockets are full, the gravity glove will not pull a loose battery. The HUD hint shows your drop key. Aim at clear ground, drop one item (**X** by default), then press **E** to pick up the battery. In the distillery, collecting a bottle shows a hint confirming it is in your pocket and how to take it out.

At the water tower, aim and press **E** to open gate **4** and the second chain-link gate in the corridor. The fix does not change locks or other doors.

When the level transition from the water tower to the parking garage starts, the local NoVR fix removes the lift cable effect and its target. In testing, the existing campaign could be saved and reloaded in the parking garage.
