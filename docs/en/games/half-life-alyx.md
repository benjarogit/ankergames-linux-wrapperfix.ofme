# Half-Life: Alyx on Linux

[← Games](../../../README.md) · [Deutsch](../../de/games/half-life-alyx.md)

If Half-Life: Alyx (265) stops on the Valve logo in AnkerGames with a
“Steam networking sockets” error, apply the Steam fix first. Then choose
how to play.

| How you want to play | Setup |
| --- | --- |
| With a VR headset | [Steam fix for VR](#steam-fix-for-vr) |
| With a mouse and keyboard | [Steam fix with HLA-NoVR](#steam-fix-with-hla-novr) |

## Shared setup

You need an AnkerGames installation of Alyx, a local copy of this repository,
`python3`, `curl`, and `kdialog` or `zenity` for the start dialog.
The Steam fix also needs `bsdtar` or `7z`. HLA-NoVR needs `bsdtar`
(from libarchive).

1. Close AnkerGames completely.
2. Open a terminal in the repository and run these commands. Replace the
   example path with the `game` directory of your Alyx installation. It contains
   `bin/win64/hlvr.exe`.

   ```sh
   ./scripts/fix-half-life-alyx.sh "/path/to/Half-Life Alyx/game"
   ./scripts/prepare-half-life-alyx-launcher.sh --starter
   ```

3. Reopen AnkerGames and press **Play** for Alyx. If the launcher reports
   modified files, choose **Keep my files**. Repairing the files would undo
   the Steam fix.
4. Choose the game language in the first dialog. Then choose the start mode.

## Steam fix for VR

Choose **Start in VR (needs a headset)**.

## Steam fix with HLA-NoVR

1. Choose **Install HLA-NoVR first** the first time and confirm the download
   if prompted.
2. After installation, choose **Start without VR (HLA-NoVR)**. On later
   launches, you can choose this mode directly.
3. Start a new game when switching from VR to NoVR. If you already have a
   NoVR save, you can continue it. The starter fixes overlapping subtitles
   automatically.

<details>
<summary>If the start dialog does not open</summary>

Under **Manage → General → Start with**, check that `hlvr.exe` is selected.
If Gamescope is enabled for Alyx, turn it off to use the start dialog.

</details>

[Test log for game launch, map load, and subtitles](../../../evidence/12-half-life-alyx-steam.txt)
