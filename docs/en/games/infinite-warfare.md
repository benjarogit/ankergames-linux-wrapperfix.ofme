# Call of Duty: Infinite Warfare (1784) · Game languages on Linux

[Deutsch](../../de/games/infinite-warfare.md) · [Back to overview](../../../README.md)

The inspected AnkerGames installation contains 434 English localization files
under `english/`. `Run Me!.bat` starts `iw7-mod.exe` with `-nosteam`, and
the existing IW7-Mod log reports `Current language: english`. The player
confirmed an English launch via **Play**. German requires
a compatible language pack and a verified way to select German in this build.
A German launch is still pending.
[Check results](../../../evidence/11-iw7-language-pack.txt)

## Check a language pack

1. Obtain the requested language for **Infinite Warfare** from a compatible
   source. If you own the game on Steam, choose a language in the game's
   properties. Steam downloads the missing localization files to its own
   installation. Check separately whether the files match the Anker build
   and the installed game modes and DLCs.
   [Steam language settings](https://help.steampowered.com/en/faqs/view/4984-C127-121D-B3F2)
2. Run the check from the cloned repository. The first path is the inner game
   directory containing `iw7-mod.exe`. The second is the extracted language
   directory containing the actual files.

   ```bash
   python3 scripts/check-iw7-language-pack.py "/path/to/game-directory" \
     --language german --pack-dir "/path/to/language-pack/german"
   ```

   With no `--pack-dir`, the script checks the installed language directory.
   It reads file names and sizes and checks for the file types expected for
   full localization. A passing check leaves build compatibility and the
   language switch to be verified.
3. Once you have a compatible pack and a setting supported by the specific
   build, back up the affected configuration and install the language files
   at the expected relative paths. Start the game with **Play** in Anker
   Launcher. Check the new startup log, menus, displayed subtitles and spoken
   dialogue in a campaign mission. Switch back to English and check another
   launch. Record the build, pack version and results.

The [Schote pack for Advanced Warfare](https://www.schote.biz/archiv-sprachdateien-deutschpatches/call-of-duty-advanced-warfare)
is an example of a separate download. It contains `.ff`, `.pak` and
`.bik` files. The inspected IW7 build uses `.ff`, `.sabl` and `.sabs`
in its language directory. Use an Infinite Warfare pack for step 2.
In the public IW7-Mod source, the Steam interface
`GetCurrentGameLanguage()` always returns `english`. The setting accepted
by Anker's distributed executable still needs to be verified against its
specific build. [IW7-Mod source](https://github.com/auroramod/iw7-mod/blob/712819bf1fc2f53e625fe2f7a2f5762dea56f817/src/client/steam/interfaces/apps.cpp#L26-L29)

## German Steam depots

For build `2715288`, start with the [German base depot](https://steamdb.info/depot/292736/)
and the [German campaign depot](https://steamdb.info/depot/537463/). Use
[DepotDownloader](https://github.com/SteamRE/DepotDownloader) to download them
into separate working directories. Steam QR sign-in requires an account
with access to the depots.

```bash
./DepotDownloader -app 292730 -depot 292736 -manifest 1801808413360562214 -qr -dir ./iw7-de/base
./DepotDownloader -app 292730 -depot 537463 -manifest 1296943905659517632 -qr -dir ./iw7-de/campaign
```

The base depot also contains `imagefile6.pak` and `imagefile41.pak` in the
game root. Compare those paths and files with the installed build before
installation. In our test, QR sign-in succeeded, but the account had no
access to app `292730`. Download, installation and the in-game test remain
pending.

## Inspected repack language archive

The German archive inspected from the November 2016 repack is for Infinite
Warfare. 7-Zip verified the integrity of all seven RAR volumes. The inner
FreeArc file list contains 245 files under `german/`, plus intermediate audio
and video files. Compared with the German depot for build `2715288`, it lacks
files including `deu_patch_ui_boot.ff` and the finished
`deu_code_post_gfx.sabs`. The check covered the archive listing.
[Archive inspection](../../../evidence/11-iw7-language-pack.txt)

## Proposal for AnkerGames

- **Game page** — List the languages available for the offered build and show
  coverage for menus, subtitles and full audio. Identify included languages
  and those available as separate downloads.
- **Language packs** — Associate each pack with its compatible build, game
  modes and DLCs. Record relative paths, checksums and download size in the
  manifest. Use the same data on the website and in the launcher.
- **Launcher** — Let players choose a language during installation or change
  it later in the game's settings. Download only the required pack, verify it
  before activation and save the selection per installation. Apply the
  language through the setting that the game or mod supports. Keep the
  previous language active if the download fails.
- **Acceptance checks** — Verify selection before installation, switching
  later, launching via **Play** and switching back on Linux and Steam Deck.
  Repeat with the corresponding files and launch checks for other languages.
