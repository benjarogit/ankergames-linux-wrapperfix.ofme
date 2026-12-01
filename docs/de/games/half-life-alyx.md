# Half-Life: Alyx (265)

[← Spieleliste](../../../README.de.md) · [So funktioniert es](../wie-es-funktioniert.md) · **English:** [Half-Life: Alyx](../../en/games/half-life-alyx.md)

| | |
|---|---|
| Store-AppID | 546560 |
| Fix-Art | lokale Steam-API (Goldberg `gbe_fork`) |
| Marker | `ColdClientLoader.ini`, mitgelieferte `steamclient64.dll` |
| Auf 0.1.35 | Steam-Dialog auf dem Valve-Logo, kein Menü |
| Ergebnis mit Fix | `[Networking] Network System Initialized` |
| Play-Knopf | fragt die Sprache und danach VR oder NoVR |

Half-Life: Alyx braucht den Steam-Fix, damit das Spiel überhaupt startet.
Zusätzlich kannst du die HLA-NoVR-Mod installieren, um ohne Brille zu spielen.
Beides richtest du einmal ein; danach startet der **Play**-Knopf von AnkerGames
das Spiel so, wie du es willst.

| Weg | Ergebnis | Brille nötig |
| --- | --- | --- |
| **A — Standard** | Steam-Fix, VR-Build | ja |
| **B — NoVR** | Steam-Fix + HLA-NoVR-Mod | nein |

Weg B enthält Weg A. Wenn du unsicher bist, mach zuerst A.

## Schnellstart

Schließe AnkerGames und führe diese zwei Befehle in diesem Repository aus:

```sh
./scripts/fix-half-life-alyx.sh "/mnt/daten/Games/AnkerGames/Games/Half-Life  Alyx-265/Half-Life Alyx/game"
./scripts/prepare-half-life-alyx-launcher.sh --starter
```

Starte AnkerGames und drücke **Play**. Der Dialog fragt zuerst die Sprache, dann
**Start in VR** oder **Start without VR (HLA-NoVR)**. Solange die Mod fehlt,
bietet der zweite Dialog stattdessen **Install HLA-NoVR first** an.

Das ist die ganze Einrichtung — die zwei Wege unten erklären nur, was dabei
passiert.

## Was du brauchst

| | |
| --- | --- |
| AnkerGames | 0.1.35 mit installiertem Spiel 265; der Launcher muss geschlossen sein, während die Skripte laufen |
| Dialoge | `kdialog` (KDE, Cinnamon) oder `zenity` (GNOME); ohne beides startet Play den gemerkten Modus |
| Downloads | `curl` für Emulator und Mod, `bsdtar` oder `7z` für das Emulator-Archiv |
| Konfiguration | `python3` — `prepare-…` bearbeitet `preferences.json` damit |

Sonst lädst du nichts von Hand: Die Skripte holen den festgelegten
Emulator-Build (SHA256 geprüft) und die Mod, wenn du sie willst.

Alles sind Skripte in `scripts/`; du bearbeitest keine Spieldateien von Hand.

| Skript | Aufgabe |
| --- | --- |
| `fix-half-life-alyx.sh` | installiert den lokalen Steam-API-Stub (Weg A), optional `--language` |
| `prepare-half-life-alyx-launcher.sh` | installiert den Play-Dialog und die anderen Skripte nach `~/.local/share/ankergames-linux/` |
| `half-life-alyx-starter.sh` | der Dialog selbst; `prepare-…` kopiert ihn dorthin |
| `install-half-life-alyx-novr.sh` | installiert oder entfernt HLA-NoVR (Weg B) |
| `half-life-alyx-play.sh` | startet das Spiel ohne Launcher |
| `install-half-life-alyx-novr.ps1` | derselbe Mod-Install für Windows (ungetestet) |
| `half-life-alyx-starter.ps1` | dieselben zwei Fragen als Windows-Fenster (ungetestet) |

> **AnkerGames meldet, dass die Spieldateien verändert wurden.** Das ist
> erwartet: Der Fix ersetzt `steam_api64.dll` und legt Valves zwei
> Steam-Client-DLLs beiseite. Der Launcher fragt direkt beim nächsten Play und
> ist englisch beschriftet: Wähle **Keep my files** (die Option, die die
> vorhandenen Dateien behält), auf keinen Fall reparieren oder verifizieren.
> Eine Reparatur stellt Valves DLLs wieder her, und der Steam-Fehler ist
> zurück. Der Launcher merkt sich die Entscheidung pro Spiel in
> `launch-choices.json` (`kept_files` → `steam_api64.dll`,
> `steamclient64.dll`, `steamclient.dll`) und überspringt den Hinweis bei
> späteren Starts.

## Die zwei Fragen bei Play

AnkerGames 0.1.35 hat pro Spiel **ein** Startargumente-Feld. VR und NoVR
brauchen unterschiedliche Argumente, deshalb installiert die Einrichtung einen
kleinen **Startdialog** in das Feld *Wrapper command*. **Play** fragt deshalb
zweimal:

![Sprachliste des Startdialogs](../../../assets/half-life-alyx-starter-language.png)

1. **Sprache** — die Sprachen, die dieser Build mitbringt, die aktuelle markiert.
2. **Was starten soll.**

![Startdialog: VR, NoVR und Nicht starten](../../../assets/half-life-alyx-starter-dialog.png)

| Auswahl | Startet |
| --- | --- |
| **Start in VR** | den VR-Build, ohne NoVR-Argumente (Brille nötig) |
| **Start without VR (HLA-NoVR)** | die Mod, mit `-novr -vsync +vr_enable_fake_vr 1` |
| **Install HLA-NoVR first** | erscheint statt NoVR, solange die Mod fehlt |
| **Apply the Steam fix** | erscheint nur, wenn `steam_api64.dll` noch Valves Datei ist |
| **Do not start** | schließt den Dialog |

Die Sprachliste schreibt `steam_settings/configs.user.ini` und
`supported_languages.txt`, bevor das Spiel startet. Der Modus wird in
`~/.config/ankergames-linux/half-life-alyx-mode` gemerkt und ist beim nächsten
Mal der **erste** Eintrag: Zweimal Enter behält also deine letzte Wahl, statt
auf VR zu springen. Mit installierter Mod und ohne gemerkte Wahl steht
„Start without VR" oben, ohne Mod „Start in VR".

Nur `hlvr.exe` bekommt den Dialog. Andere Programme aus **Launch into**
(`hlvrcfg.exe`, `resourcecompiler.exe`, …) laufen unverändert durch, und die
GameMode- und MangoHud-Schalter des Launchers gelten weiter. Ohne `kdialog` oder
`zenity` startet Play den gemerkten Modus mit der Sprache des letzten Laufs.

Der Dialog liegt in `~/.local/share/ankergames-linux/` zusammen mit dem Fix- und
dem Mod-Skript und dem Icon des Launchers, bleibt also nutzbar, wenn du dieses
Repository verschiebst oder löschst.

**Wenn du den Dialog ohne Start schließt**, meldet AnkerGames *Half-Life: Alyx
didn't start* mit `hlvr.exe closed while it was starting, before its window
opened`. Das ist die Deutung des Launchers, dass der Wrapper ohne Spielfenster
endet — nichts ist kaputt und keine Datei fehlt. Wähle **Close** in diesem
Dialog (oder **Dismiss** auf der Spielseite) und drücke erneut Play. Ein Wrapper
kann 0.1.35 nicht sagen „der Nutzer hat abgebrochen“; genau das schlägt unsere
AnkerGames-Anfrage vor.

## Weg A · Standardstart (nur Steam-Fix)

### 1 · Fix anwenden

Schließe AnkerGames und führe aus:

```sh
./scripts/fix-half-life-alyx.sh "/mnt/daten/Games/AnkerGames/Games/Half-Life  Alyx-265/Half-Life Alyx/game"
```

Das Skript lädt den Emulator (feste Version, Prüfsumme geprüft) und ändert
fünf Einträge in `game/bin/win64/`:

| Datei | Aktion |
| --- | --- |
| `steam_api64.dll` | ersetzt durch `gbe_fork` `release-2026_09_27` |
| `steamclient64.dll` | verschoben nach `steamclient64.dll.anker-linux.orig` |
| `steamclient.dll` | verschoben nach `steamclient.dll.anker-linux.orig` |
| `steam_appid.txt` | neu geschrieben als `546560` |
| `steam_settings/steam_appid.txt` | angelegt mit `546560` |

Alle Originale bleiben im Ordner; `--restore` stellt sie zurück. Das Skript
fasst sonst nichts an, und ab dem zweiten Lauf ist kein Download nötig (Cache:
`~/.cache/ankergames-linux`). Offline oder manuell: `emu-win-release-vs22.7z`
aus [gbe_fork release-2026_09_27](https://github.com/Detanup01/gbe_fork/releases/tag/release-2026_09_27)
laden (SHA256 `300186c3…e11c85`), entpacken und
`release/regular/x64/steam_api64.dll` (SHA256 `70d9826a…445ea9`) über
`game/bin/win64/steam_api64.dll` kopieren.

### 2 · Startdialog installieren

Weiterhin bei geschlossenem AnkerGames:

```sh
./scripts/prepare-half-life-alyx-launcher.sh --starter
```

Das Skript kopiert Starter, Fix-Skript und Mod-Installer nach
`~/.local/share/ankergames-linux/`, holt das Launcher-Icon aus der installierten
AppImage, setzt `game_launch.265.wrapper` in
`~/.config/net.ankergames.launcher/preferences.json` und leert das Feld für die
Startargumente, damit nur der Dialog entscheidet. Umgebungsvariablen, GameMode,
MangoHud und Gamescope bleiben, wie sie sind.

Kontrolle unter **Manage → General**:

| Feld | Wert |
| --- | --- |
| Start with | `hlvr.exe` — ändern, falls der Launcher `hlvrcfg.exe` gewählt hat |
| Launch arguments | leer (die NoVR-Argumente setzt der Dialog) |
| Environment variables | keine nötig |
| Wrapper command | `~/.local/share/ankergames-linux/half-life-alyx-starter.sh` |

**Wenn AnkerGames meldet, dass Dateien bearbeitet wurden: _Keep my files_
wählen.** Eine Reparatur stellt die Original-DLLs wieder her, und der
Steam-Dialog ist zurück. Der Launcher merkt sich die Entscheidung pro Spiel in
`launch-choices.json` und überspringt den Reparaturhinweis beim Start.

### 3 · Spielen

**Play** drücken und **Start in VR** wählen. Das ist der VR-Build und braucht
eine Brille. Der Lauf nur mit dem Fix wurde getestet: Das Spiel startet, der
lokale Server erreicht `ss_active`, das Hauptmenü öffnet sich — ohne Brille geht
es nicht weiter, und das Spielen mit Brille wurde nicht getestet.
`game/hlvr/console.log` zeigt den Steam-Handshake (für einen Lauf `-condebug`
in die Startargumente aufnehmen und danach wieder entfernen):

```
[Networking] Got ISteamNetworkingSockets user interfaces from steam client
[Networking] Network System Initialized
name[ 0 ] changing from 'unnamed' to 'gse orca'
[Server] CNetworkGameServerBase::SetServerState (ss_dead -> ss_waitingforgamesessionmanifest)
```

## Weg B · Start mit der NoVR-Mod

Weg A muss vorher erledigt sein. Die Mod ist
[HLA-NoVR](https://github.com/HLANoVR/HLA-NoVR) — lade
`HLA-NoVR-steam_deck.zip` von den
[Releases](https://github.com/HLANoVR/HLA-NoVR/releases), wenn du das Archiv
selbst behalten willst.

### 1 · Mod installieren

Am einfachsten: **Play** drücken, die Sprache wählen und **Install HLA-NoVR
first** auswählen. Der Starter lädt das Archiv nach
`~/.cache/ankergames-linux` (etwa 130 MB), installiert es und zeigt das Menü
erneut — der NoVR-Eintrag ist jetzt da, wähle ihn in derselben Sitzung.

Von Hand, wenn das Archiv schon heruntergeladen ist:

```sh
./scripts/install-half-life-alyx-novr.sh \
  "/mnt/daten/Games/AnkerGames/Games/Half-Life  Alyx-265/Half-Life Alyx/game" \
  ~/Downloads/HLA-NoVR-steam_deck.zip
```

Das ergänzt `novr/`, `novr_viewmodels/`, `hlvr_addons/novr/`, `hlvr/scripts/`,
`hlvr/cfg/skill_manifest.cfg` und zwei Suchpfade in `hlvr/gameinfo.gi`.
`--restore` entfernt die ergänzten Dateien und stellt die zwei gepatchten
Dateien wieder her.

### 2 · Spielen

**Play** drücken und **Start without VR (HLA-NoVR)** wählen. AnkerGames startet
`hlvr.exe -novr -vsync +vr_enable_fake_vr 1`; im Hauptmenü steht oben links
`NOVR Version: <Datum>`.

![NoVR-Hauptmenü nach Play in AnkerGames](../../../assets/half-life-alyx-novr-menu-launcher.jpg)

Spielstände der VR-Version sind mit der Mod nicht kompatibel; beginne ein neues
Spiel. Steuerung, FOV und Tastenbelegung änderst du wie in der FAQ beschrieben
in `game/hlvr/scripts/bindings.lua`.

Geprüft mit Anker Launcher 0.1.35: **Start without VR** startet exakt
`hlvr.exe -novr -vsync +vr_enable_fake_vr 1` (aus der Prozess-Kommandozeile
gelesen), und der Launcher meldet `the game is on screen`. Er erkennt den
Goldberg-Build außerdem und schreibt `steam_settings/achievements.json` samt
Icons, der Erfolge-Tab bleibt also gefüllt.

## Windows

Die Spieldateien sind dieselben; nur der Fix ist Linux-spezifisch, weil Proton
keinen Windows-Steam-Client zum Reden hat. Um die Mod unter Windows zu testen:

1. `HLA-NoVR-steam_deck.zip` von den
   [Mod-Releases](https://github.com/HLANoVR/HLA-NoVR/releases) laden.
2. Entpacken und den `game`-Ordner über die Installation kopieren; im Explorer
   die Ordner zusammenführen.
3. **Manage → General → Launch arguments**: `-novr -vsync +vr_enable_fake_vr 1`.

Oder in PowerShell (entfernt sich mit `-Uninstall` wieder):

```powershell
.\scripts\install-half-life-alyx-novr.ps1 -GameDir "C:\Games\AnkerGames\...\game" `
    -Source "$env:USERPROFILE\Downloads\HLA-NoVR-steam_deck.zip"
```

`half-life-alyx-starter.ps1` stellt dieselben zwei Fragen als kleines
Windows-Fenster — erst die Sprache (nur wenn `bin\win64\steam_settings`
existiert, also der Build den lokalen Steam-Emulator nutzt), dann VR / NoVR /
installieren — und startet `hlvr.exe` mit den passenden Argumenten. Am besten
neben dem Installer liegen lassen:

```powershell
.\scripts\half-life-alyx-starter.ps1 -GameDir "C:\Games\AnkerGames\...\game"
```

**Nicht getestet:** Alles hier wurde unter Linux geschrieben und geprüft. Der
PowerShell-Installer folgt dem Linux-Skript Datei für Datei, und das
Starter-Fenster nutzt dessen Fragen, aber beides lief nie unter Windows —
`pwsh` ist auf dem Rechner, auf dem es entstand, nicht installiert. Ob
AnkerGames für Windows überhaupt einen Wrapper akzeptiert, wurde ebenfalls nicht
geprüft; starte das Skript dann über eine Verknüpfung. Nutzt der Windows-Build
Steams eigenen Client, kommt die Sprache von Steam und das Sprachfenster
entfällt.

## Zwischen VR und NoVR wechseln

Mit installiertem Startdialog ist das der **Play**-Knopf: jedes Mal **Start in
VR** oder **Start without VR** wählen. Nichts muss bearbeitet werden, die Mod
bleibt installiert.

Ohne Dialog ist das Argumente-Feld der Schalter. Beide Befehle laufen bei
geschlossenem AnkerGames und ändern nur dieses Feld:

```sh
./scripts/prepare-half-life-alyx-launcher.sh --novr   # NoVR-Start
./scripts/prepare-half-life-alyx-launcher.sh --vr     # VR-Start (NoVR-Flags entfernt)
```

Warum der Dialog nötig ist: Der Pfeil neben **Play** öffnet **Launch into**,
aber dieses Menü wählt nur ein Programm aus dem Installationsordner — eigene
Argumente hat es nicht:

![Launch-into-Menü in AnkerGames](../../../assets/half-life-alyx-launch-into.png)

Das Spiel zweimal hinzuzufügen hilft auch nicht. **Add a game that isn't on
AnkerGames…** lehnt dieselbe Exe ab:

> That program belongs to Half-Life: Alyx, which is already in your Library.
> Choose it from that game's Launch into menu.

![Add a game lehnt einen zweiten Eintrag mit derselben Exe ab](../../../assets/half-life-alyx-add-game-blocked.png)

Für eine sichtbare Auswahl im Play-Menü bräuchte jeder Eintrag eigene Argumente.
Das Backend speichert `launch_profiles` samt `arguments` bereits; 0.1.35 zeigt
und bearbeitet sie nur nicht — genau das schlägt unsere AnkerGames-Anfrage vor.
Bis dahin ist der Wrapper der Schalter.

## Steuerung und Beenden in NoVR

Die Mod belegt die Tasten selbst (`game/hlvr/scripts/bindings.lua`). In einer
echten Sitzung geprüft:

| Taste | Ergebnis |
| --- | --- |
| `ESC` | nichts — das Spiel pausiert nicht auf `ESC` |
| `P` | Pause / weiter (`PAUSED`-Overlay) |
| `M` | zurück ins Hauptmenü (vorher speichern: `F5`) |
| `F5` / `F9` | Schnellspeichern / Schnellladen |
| `~` oder `C` | Konsole |

**`Alt+F4` beendet das Spiel nicht.** Nutze **SPIEL BEENDEN** im Hauptmenü oder
schließe das Spiel über AnkerGames. Tasten erreichen das Spiel nur, solange sein
Fenster den Fokus hat; liegt ein anderes Fenster davor, klick zuerst ins Spiel.

Die erste Karte lädt wie erwartet. Geprüft mit `+map a1_intro_world` (der
Balkon am Spielbeginn):

![Erste Karte nach dem Laden ohne VR](../../../assets/half-life-alyx-novr-gameplay.jpg)

## Sprache

Der erste Dialog bei Play setzt die Sprache. Er listet die Sprachen, die dieser
Build mitbringt — die 28 Codes von
`game/hlvr/resource/subtitles/closecaption_<code>.dat` — und markiert die
aktuelle. Die Wahl schreibt `game/bin/win64/steam_settings/configs.user.ini`
(`[user::general] language=<code>`) und `supported_languages.txt`, bevor das
Spiel startet.

Von Hand (bei geschlossenem AnkerGames):

```sh
./scripts/fix-half-life-alyx.sh "/mnt/daten/Games/AnkerGames/Games/Half-Life  Alyx-265/Half-Life Alyx/game" --language german
```

Codes sind die Steam-API-Namen: `english`, `german`, `french`, `spanish`,
`italian`, `portuguese`, `brazilian`, `latam`, `russian`, `polish`, `czech`,
`dutch`, `danish`, `swedish`, `norwegian`, `finnish`, `hungarian`, `romanian`,
`bulgarian`, `greek`, `turkish`, `ukrainian`, `schinese`, `tchinese`,
`japanese`, `koreana`, `thai`, `vietnamese`. `--restore` entfernt die Einstellung
zusammen mit dem Steam-Fix.

Geprüft: Deutsch (`WEITER`, `SPIELE`, `OPTIONEN`, `SPIEL BEENDEN`) und
Italienisch (`CONTINUA`, `SALVATAGGI`, `INIZIA NUOVA PARTITA`, `ESCI DAL GIOCO`).
Die übrigen Codes stehen zur Wahl, weil der Build ihre Untertitel mitbringt; sie
wurden hier nicht gestartet.

![Hauptmenü auf Italienisch](../../../assets/half-life-alyx-menu-italian.jpg)

Wichtig: Der Emulator liest `configs.user.ini`, **nicht** `language.txt`. Mit
nur `language.txt` auf `german` blieb das Menü im Test englisch.

## Untertitel

Der NoVR-Start schaltet die Untertitel ein, bevor sich das Spielfenster
öffnet:

```
-novr -vsync +vr_enable_fake_vr 1 +cc_subtitles 1 +closecaption 1 +hlvr_closed_caption_type 1 +cc_spectator_only 1
```

`hlvr_closed_caption_type 1` ist „Untertitel“ (`0` keine, `2` Untertitel und
Closed Captions). Die Argumente schlagen die gespeicherten Einstellungen, ein
Start über Play kommt also immer mit Untertiteln hoch; der VR-Start lässt deine
Optionen unangetastet.

HL:Alyx zeichnet Untertitel mit zwei Renderern: die flache HUD-Zeile
(`panorama/layout/hud.vxml_c`, `.TextSubtitle`, Arial 32 px) und ein VR-Panel
vor der Kamera (`panorama/layout/worldui_text_subtitle.vxml_c`, Arial
40-160 px, tippt die Zeile Buchstabe für Buchstabe). Im Fake-VR laufen beide,
dann steht derselbe Satz zweimal da: groß im flachen HUD und klein,
halb ausgetippt. `cc_spectator_only 1` (Option „Nur im Zuschauerfenster“) ist
der Schalter, der die Zeile im flachen HUD hält. Die Mod setzt ihn erst, wenn
die Map geladen ist — der Starter setzt ihn jetzt vor dem Spielstart.

Steht eine Zeile trotzdem doppelt, hilft `M` → `Optionen` → `Untertitel`:

| Eintrag | Werte | Wirkung |
| --- | --- | --- |
| Nur im Zuschauerfenster | an / aus | hält die Zeile im flachen HUD |
| Textgröße | klein / mittel / groß | Größe des VR-Panels |

## Fehlerbild

Das Spiel bleibt auf dem Valve-Logo mit diesem Dialog stehen, obwohl Steam
läuft und angemeldet ist:

```
CNetworkSystem::InitSteamNetworking(): Need Steam Networking sockets
available to connect locally. Is Steam running?
```

![Der Steam-Dialog](../../../assets/half-life-alyx-steam-dialog.png)

Derselbe Dialog erscheint, wenn `hlvr.exe` direkt, über
`steamclient_loader_x64.exe` oder nach dem Kopieren von Valves echter
`steamclient64.dll` in den Prefix gestartet wird.

## Warum

Der Build liefert Valves **Windows**-`steamclient64.dll` neben
`steamclient_loader_x64.exe` (ColdClientLoader, `AppId=546560`). Unter Windows
richtet der Loader das Spiel an den laufenden Windows-Steam-Client, und der
bedient jede App-ID. Unter Proton gibt es keinen Windows-Client: Wines
Steam-Bridge leitet die Aufrufe an den nativen Linux-Client weiter, und der
bedient nur Apps, die der Account besitzt. Gemessen mit der nativen
Client-Bibliothek auf demselben Account:

| App | Im Account | `ConnectToGlobalUser` |
| --- | --- | --- |
| 480 Spacewar | ja | `1` |
| 1070560 Steam Linux Runtime | ja | `1` |
| 546560 Half-Life: Alyx | nein | `0` |

`SteamAPI_Init` scheitert dadurch, `ISteamNetworkingSockets()` bleibt `NULL`,
und die Engine bricht ab. Im eigenen Log des Spiels steht es direkt:

```
[S_API FAIL] Tried to access Steam interface SteamUtils011 before SteamAPI_Init succeeded.
```

Die FAQ der NoVR-Mod beschreibt denselben Dialog für „keine Steam-Version des
Spiels“, ein funktionierender Startweg kommt also zuerst.

## Grenzen

- Der Emulator meldet einen lokalen Nutzer (`gse orca`) und legt seine Daten im
  Spielordner ab. Erfolge sind lokal: AnkerGames liest und schreibt
  `steam_settings/achievements.json` samt Icons. Steam-Freunde,
  Cloud-Speicherstände und Online-Lobbys gibt es nicht.
- Eine Reparatur der bearbeiteten Dateien (oder eine Neuinstallation) macht den
  Steam-Fix rückgängig; wähle **Keep my files** und starte das Skript erneut,
  wenn der Dialog zurückkommt.
- Der Startdialog braucht `kdialog` oder `zenity`. Fehlt beides, startet ohne
  Nachfrage der zuletzt gewählte Modus. Jeder Start schreibt eine Zeile nach
  `~/.cache/ankergames-linux/starter.log` (Modus, Sprache, exaktes Kommando) —
  die erste Stelle, wenn der falsche Modus kam.
- Schließt du den Dialog ohne Start, zeigt AnkerGames *Half-Life: Alyx didn't
  start* (`closed while it was starting, before its window opened`). Das ist
  die Reaktion des Launchers auf das Ende des Wrappers, keine kaputte
  Installation. Hinweis schließen und erneut Play drücken.
- Geprüft: die Sprach- und Modus-Dialoge, der Lauf nur mit dem Fix (Server
  `ss_active`, Hauptmenü), ein NoVR-Start über Play, deutsches und italienisches
  Hauptmenü, eine geladene Karte, Pause- und Menü-Tasten. Das Spielen mit Brille
  wurde nicht getestet, und das Menü im 3D-Raum ließ sich in dieser Sitzung nicht
  mit synthetischer Maus bedienen; eine Menüzeile auszuwählen blieb dem Spieler
  überlassen.
- Fallback ohne Launcher:
  [`scripts/half-life-alyx-play.sh`](../../../scripts/half-life-alyx-play.sh)
  startet mit dem AnkerGames-Prefix und umu-run und ergänzt die NoVR-Optionen,
  sobald `novr/pak01_dir.vpk` existiert.
- Belege: [`12-half-life-alyx-steam.txt`](../../../evidence/12-half-life-alyx-steam.txt).
