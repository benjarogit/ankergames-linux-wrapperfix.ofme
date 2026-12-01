# Half-Life: Alyx unter Linux

[← Spieleliste](../../../README.de.md) · [English](../../en/games/half-life-alyx.md)

Wenn Half-Life: Alyx (265) in AnkerGames am Valve-Logo mit einem Fehler zu
„Steam networking sockets“ hängen bleibt, richte zuerst den Steam-Fix ein.
Danach hast du zwei Startmöglichkeiten.

| Du möchtest spielen | Einrichtung |
| --- | --- |
| Mit VR-Brille | [Steam-Fix für VR](#steam-fix-für-vr) |
| Mit Maus und Tastatur | [Steam-Fix mit HLA-NoVR](#steam-fix-mit-hla-novr) |

## Gemeinsame Einrichtung

Du brauchst Alyx installiert in AnkerGames, dieses Repository auf deinem
Rechner, `python3`, `curl` und `kdialog` oder `zenity` für den Startdialog.
Für den Steam-Fix brauchst du außerdem `bsdtar` oder `7z`. Für HLA-NoVR
brauchst du `bsdtar` (aus libarchive).

1. Schließe AnkerGames vollständig.
2. Öffne ein Terminal im Repository und führe diese Befehle aus. Ersetze den
   Beispielpfad durch den `game`-Ordner deiner Alyx-Installation. Darin liegt
   `bin/win64/hlvr.exe`.

   ```sh
   ./scripts/fix-half-life-alyx.sh "/pfad/zu/Half-Life Alyx/game"
   ./scripts/prepare-half-life-alyx-launcher.sh --starter
   ```

3. Öffne AnkerGames wieder und drücke bei Alyx **Play**. Wenn der Launcher
   geänderte Dateien meldet, wähle **Keep my files**. Eine Reparatur würde
   den Steam-Fix rückgängig machen.
4. Wähle im ersten Dialog die Spielsprache. Danach wählst du den Startmodus.

## Steam-Fix für VR

Wähle **Start in VR (needs a headset)**.

## Steam-Fix mit HLA-NoVR

1. Wähle beim ersten Mal **Install HLA-NoVR first** und bestätige den
   Download, wenn der Starter danach fragt.
2. Wähle nach der Installation **Start without VR (HLA-NoVR)**. Bei späteren
   Starts kannst du diesen Modus direkt auswählen.
3. Beginne beim Wechsel von VR zu NoVR ein neues Spiel. Wenn du bereits einen
   NoVR-Spielstand hast, kannst du ihn fortsetzen. Der Starter korrigiert
   doppelte Untertitel automatisch.

<details>
<summary>Wenn sich der Startdialog nicht öffnet</summary>

Prüfe unter **Manage → General → Start with**, ob `hlvr.exe` ausgewählt ist.
Falls Gamescope für Alyx aktiv ist, schalte es für den Startdialog aus.

</details>

[Testprotokoll für Spielstart, Kartenladen und Untertitel](../../../evidence/12-half-life-alyx-steam.txt)
