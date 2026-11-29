# Call of Duty: Infinite Warfare (1784) · Spielsprache unter Linux

[English](../../en/games/infinite-warfare.md) · [Zur Übersicht](../../../README.de.md)

Die untersuchte AnkerGames-Installation enthält 434 englische Sprachdateien
unter `english/`. `Run Me!.bat` startet `iw7-mod.exe` mit `-nosteam`.
Das vorhandene IW7-Mod-Log meldet `Current language: english`. Der Spieler
hat einen englischen Start über **Play** bestätigt. Für Deutsch
fehlen ein passendes Sprachpaket und ein bestätigter Weg, die Sprache in
diesem Build zu setzen. Der Start auf Deutsch steht noch aus.
[Prüfergebnisse](../../../evidence/11-iw7-language-pack.txt)

## Sprachpaket prüfen

1. Besorge die gewünschte Sprachfassung für **Infinite Warfare** aus einer
   kompatiblen Quelle. Bei einer Steam-Lizenz lässt sich die Sprache in den
   Spieleigenschaften auswählen. Steam lädt fehlende Sprachdateien in seine
   eigene Installation. Prüfe separat, ob die Dateien zum Anker-Build und zu
   den installierten Spielmodi und DLCs passen.
   [Steam-Sprachhilfe](https://help.steampowered.com/de/faqs/view/4984-C127-121D-B3F2)
2. Führe aus dem geklonten Repository die Prüfung aus. Der erste Pfad zeigt
   auf den inneren Spielordner mit `iw7-mod.exe`. Der zweite zeigt auf den
   entpackten Sprachordner mit den eigentlichen Dateien.

   ```bash
   python3 scripts/check-iw7-language-pack.py "/pfad/zum/spielordner" \
     --language german --pack-dir "/pfad/zum/sprachpaket/german"
   ```

   Ohne `--pack-dir` prüft das Skript den Sprachordner der Installation.
   Es liest nur Dateinamen und Größen. Es prüft, ob die für die vollständige
   Lokalisierung erwarteten Dateitypen vorhanden sind. Ein erfolgreicher
   Check bestätigt weder die Build-Kompatibilität noch den Sprachwechsel.
3. Sobald ein kompatibles Paket und eine vom konkreten Build unterstützte
   Einstellung vorliegen, sichere die betroffene Konfiguration und installiere
   die Sprachdateien an den dafür vorgesehenen relativen Pfaden. Starte über
   **Play** im Anker Launcher. Prüfe das neue Startlog, Menüs, eingeblendete
   Untertitel und gesprochene Dialoge in einer Kampagnenmission. Prüfe danach
   den Rückwechsel auf Englisch und einen weiteren Start. Halte den Build,
   den Paketstand und diese Ergebnisse fest.

Das [Schote-Paket für Advanced Warfare](https://www.schote.biz/archiv-sprachdateien-deutschpatches/call-of-duty-advanced-warfare)
ist ein Beispiel für einen separaten Download. Es enthält `.ff`, `.pak`
und `.bik`. Der geprüfte IW7-Build verwendet `.ff`, `.sabl` und `.sabs`
im Sprachordner. Verwende für Schritt 2 ein Paket für Infinite Warfare.
Im öffentlichen IW7-Mod-Quellcode liefert die Steam-Schnittstelle
`GetCurrentGameLanguage()` fest `english`. Welche Einstellung die von Anker
ausgelieferte Binärdatei akzeptiert, muss am entsprechenden Build geprüft
werden. [IW7-Mod-Quellcode](https://github.com/auroramod/iw7-mod/blob/712819bf1fc2f53e625fe2f7a2f5762dea56f817/src/client/steam/interfaces/apps.cpp#L26-L29)

## Steam-Depots für Deutsch

Für Build `2715288` sind das [deutsche Basisdepot](https://steamdb.info/depot/292736/)
und das [deutsche Kampagnen-Depot](https://steamdb.info/depot/537463/) der
Ausgangspunkt. Lade sie mit [DepotDownloader](https://github.com/SteamRE/DepotDownloader)
getrennt in einen Arbeitsordner. Die Steam-Anmeldung per QR-Code erfordert
ein Konto mit Zugriff auf die Depots.

```bash
./DepotDownloader -app 292730 -depot 292736 -manifest 1801808413360562214 -qr -dir ./iw7-de/base
./DepotDownloader -app 292730 -depot 537463 -manifest 1296943905659517632 -qr -dir ./iw7-de/campaign
```

Das Basisdepot enthält außerdem `imagefile6.pak` und `imagefile41.pak` im
Spielstammordner. Vergleiche diese Pfade und Dateien vor der Installation
mit dem vorhandenen Build. Im Test hat die QR-Anmeldung funktioniert,
aber das angemeldete Konto hatte keinen Zugriff auf App `292730`.
Damit stehen Download, Installation und Spieltest weiterhin aus.

## Geprüftes Repack-Spracharchiv

Das geprüfte deutsche Archiv aus dem Repack vom November 2016 gehört zu
Infinite Warfare. 7-Zip bestätigte die Integrität aller sieben RAR-Teile.
Die innere FreeArc-Dateiliste enthält 245 Dateien unter `german/` sowie
Zwischendateien für Audio und Videos. Gegenüber dem deutschen Depot für
Build `2715288` fehlen dort unter anderem `deu_patch_ui_boot.ff` und die
fertige `deu_code_post_gfx.sabs`. Die Prüfung blieb bei der Dateiliste.
[Archivprüfung](../../../evidence/11-iw7-language-pack.txt)

## Vorschlag für AnkerGames

- **Spielseite** — Zeige pro angebotenem Build die verfügbaren Sprachen und
  ihren Umfang für Menüs, Untertitel und Sprachausgabe. Gib an, welche
  Sprachen enthalten sind und welche als separate Pakete verfügbar sind.
- **Sprachpakete** — Ordne jedes Paket einem kompatiblen Build und den
  unterstützten Spielmodi oder DLCs zu. Führe Dateipfade, Prüfsummen und
  Downloadgröße im Manifest. Nutze dieselben Daten auf der Website und im
  Launcher.
- **Launcher** — Erlaube die Auswahl bei der Installation und später in den
  Spieleinstellungen. Lade nur das benötigte Paket, prüfe es vor der
  Aktivierung und speichere die Wahl pro Installation. Wende die Sprache über
  die vom jeweiligen Spiel oder Mod unterstützte Einstellung an. Bei einem
  fehlgeschlagenen Download bleibt die bisherige Sprache aktiv.
- **Abnahme** — Prüfe auf Linux und Steam Deck die Auswahl vor der Installation,
  den Wechsel nach der Installation, den Start über **Play** und den
  Rückwechsel. Verwende für weitere Sprachen denselben Ablauf mit den jeweils
  passenden Dateien und derselben Startprüfung.
