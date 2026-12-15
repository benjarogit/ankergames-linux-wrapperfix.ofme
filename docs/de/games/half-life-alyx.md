# Half-Life: Alyx unter Linux

[← Spieleliste](../../../README.de.md) · [English](../../en/games/half-life-alyx.md) · [**Download und Installation**](#gemeinsame-einrichtung)

Diese Seite dokumentiert einen Fix für Half-Life: Alyx (AnkerGames-Spiel 265)
unter Linux. AnkerGames kann den Befund und die getestete Lösung als Vorlage
für eine eigene Umsetzung nutzen. Mit den Skripten aus diesem Repository
können Spieler Alyx über **Play** starten. Die Skripte korrigieren außerdem
einzelne Interaktionen und Spielhinweise in HLA-NoVR.

| Du möchtest | Abschnitt |
| --- | --- |
| Den Fehler und die Lösung nachvollziehen | [Befund und Vorschlag für AnkerGames](#befund-und-vorschlag-für-ankergames) |
| Mit VR-Brille spielen | [Steam-Fix für VR](#steam-fix-für-vr) |
| Mit Maus und Tastatur spielen | [Steam-Fix mit HLA-NoVR](#steam-fix-mit-hla-novr) |

## Befund und Vorschlag für AnkerGames

### Was beim Start schiefläuft

Unter Anker Launcher 0.1.35 blieb dieser Alyx-Build auf dem Valve-Logo stehen.
Steam lief nativ unter Linux und war angemeldet. Der Fehler ließ sich über
**Play** und beim direkten Start mit Proton reproduzieren.

```text
CNetworkSystem::InitSteamNetworking(): Need Steam Networking sockets
available to connect locally. Is Steam running?
```

![Fehlermeldung zu Steam Networking Sockets auf dem Valve-Logo](../../../assets/half-life-alyx-steam-dialog.png)

Der Build bringt den Windows-Steam-Client als DLL und einen ColdClientLoader
für App-ID `546560` mit. Im Test leitete Wines Steam-Bridge die Anfrage an
den nativen Steam-Client weiter. `ConnectToGlobalUser` schlug für `546560`
auf dem Testkonto fehl, auf dem Alyx nicht vorhanden war. Im Spielprotokoll
scheiterte daraufhin `SteamAPI_Init`, und die Engine bekam keine
`ISteamNetworkingSockets`-Schnittstelle. Auch mit der Windows-Client-DLL im
Prefix erschien derselbe Fehler. [Startprotokoll](../../../evidence/12-half-life-alyx-steam.txt)

### Wie der Start-Fix funktioniert

Das Fix-Skript prüft die Prüfsumme des festgelegten `gbe_fork`-Builds und richtet
dessen lokale Steam-API für diese Alyx-Installation ein. Es ersetzt
`game/bin/win64/steam_api64.dll`, legt die mitgelieferten Windows-Client-DLLs
beiseite und setzt die App-ID auf `546560`. Die Originaldateien bleiben als
`*.anker-linux.orig` gesichert. Danach meldete die Engine
`Network System Initialized` und erreichte das Hauptmenü.
[Fix-Skript](../../../scripts/fix-half-life-alyx.sh)

Für eine eigene Launcher-Lösung bietet sich eine spielspezifische Behandlung
für Spiel 265 unter Linux an. Der Launcher kann die passende Steam-API beim
Start bereitstellen und die bewusst ersetzten Dateien in seiner
Dateiprüfung berücksichtigen. Nach einer Reparatur oder einem Update sollte
er den Zustand erneut prüfen. Für **Play** kann AnkerGames seine eigene
Modusauswahl anbieten. Für einen Start ohne Brille übergibt der Wrapper
`-novr -vsync +vr_enable_fake_vr 1`.
[Launcher-Wrapper](../../../scripts/half-life-alyx-starter.sh)

### Warum NoVR doppelte Untertitel hatte

Auf dem Bildschirm waren das normale Untertitel-HUD und das VR-Panel von
Alyx gleichzeitig sichtbar. HLA-NoVR setzte beim Kartenaufbau
`cc_spectator_only 1`. Mit diesem Wert blieb die zweite Anzeige im Bild,
selbst wenn ihre Höhe verändert wurde. Der Linux-Starter passt das Lua-Skript
der installierten Mod an. Beim Kartenaufbau in NoVR verschieben
`cc_spectator_only 0` und `cc_vr_vertical_offset -1000` zusammen das VR-Panel
aus dem Bild. Die Bildschirm-Untertitel bleiben sichtbar. Die Stelle liegt
im vorhandenen `-novr`-Zweig der Mod.
[Untertitelfix](../../../scripts/half-life-alyx-novr-subtitles.py) ·
[Screenshot nach dem Fix](../../../evidence/12-half-life-alyx-subtitles-fixed.jpg)

### Greifproblem nach F9

Bei einem Test nach F9 waren Blick und Fadenkreuz gestört. Die
Kamera-Eingriffe aus v3 und v4 wurden zurückgenommen. V5 stellt beim
Aktualisieren die ursprüngliche F9-Belegung der Mod wieder her. Das Greifen
selbst ist ein eigener Fehler und wurde nicht als behoben bestätigt.
[Testprotokoll](../../../evidence/12-half-life-alyx-steam.txt)

### Warum NoVR vor VR-Spielständen warnte

Die Warnung stammt von der Mod. Sie sucht `prop_hmd_avatar` und zeigt
`VR_SAVE_NOT_SUPPORTED`. Diese Prüfung kann mit dem Start von NoVR nicht
funktionieren: Mit `-novr +vr_enable_fake_vr 1` erzeugt die Engine auf jeder
Karte den HMD-Avatar, beide VR-Hände und `point_hmd_anchor`, und der nächste
Spielstand speichert sie (auf einer frischen NoVR-Karte geprüft). Jeder von
NoVR geschriebene Spielstand enthält die Klasse deshalb, und die Warnung kam
bei jedem Laden eines NoVR-Spielstands zurück.

Der Patch zeigt die Warnung nur, wenn der Avatar vorhanden ist und im
Spielstand kein `novr_precachemodels` liegt. Diese Entität erzeugt die Mod auf
jeder Karte, sie steht also in jedem Spielstand, den sie geschrieben hat; ein
Spielstand aus VR hat sie nicht. Der geprüfte NoVR-Spielstand löste die Warnung danach
nicht mehr aus. Im Gegentest erschien sie ohne die Stempelprüfung wieder.

### VR-Starts und NoVR-Starts unterscheiden

Der Starter übergibt `-novr` für NoVR. Die Untertitel- und Warnungspatches laufen innerhalb der
vorhandenen `-novr`-Prüfung der Mod. Ein Trockenlauf bestätigte den VR-Start
ohne NoVR-Argumente. Das Laden eines NoVR-Spielstands mit VR-Brille wurde
hier nicht geprüft.

Der Starter protokolliert die zuerst gefundene Schnell- oder Autosave-Datei
in `~/.cache/ankergames-linux/starter.log`. Er prüft erst `quick.sav`,
danach `autosave.sav`. Ein Beispiel aus dem korrigierten Lauf:

```text
mode=novr lang=german fix=1 novr=1 save=novr:quick.sav
```

`novr` bedeutet NoVR-Stempel vorhanden, `vr` bedeutet VR-Avatar ohne
NoVR-Stempel. Ohne beide Merkmale meldet der Starter `unknown`, ohne
passende Datei `none`.

### Warum der Hinweis am Fenster in der Quarantänezone fehlte

HLA-NoVR verbindet den Hinweis zum Ducksprung beim frischen Kartenstart mit
dem Auslöser der Karte. Die Karte schaltet diesen Auslöser nur frei, wenn
die grüne Kiste unter dem Fenster steht. Ab v11 zeigt der Starter auf dem
Balkon vor dem Fenster einen NoVR-Hinweis mit den eingestellten Tasten an.
Er erscheint auf Deutsch oder Englisch und auch nach dem Laden eines
bestehenden Spielstands in der Nähe. Die Kiste muss dafür nicht bewegt werden.
[Screenshot aus dem Spiel](../../../evidence/12-half-life-alyx-window-hint.jpg)

## Gemeinsame Einrichtung

Du brauchst Alyx in AnkerGames, `python3`, `curl` und für die Dialoge
`kdialog` oder `zenity`. Für den
Steam-Fix brauchst du `7z` oder `bsdtar`. Wenn du NoVR installieren willst,
brauchst du `bsdtar` aus libarchive.

1. Lade [v20 mit dem Linux-Launcher für x86-64](https://github.com/benjarogit/ankergames-linux-wrapperfix.ofme/releases/download/alyx-linux-v20/alyx-linux-launcher.zip) für den Tasteneditor oder [die fünf Skripte](https://github.com/benjarogit/ankergames-linux-wrapperfix.ofme/releases/download/alyx-linux-v20/alyx-linux-fix.zip) für die Standarddialoge herunter. Entpacke ein Paket und öffne den Ordner mit `scripts/`.
2. Beende AnkerGames vollständig, damit der Launcher seine Konfiguration beim
   Schließen nicht überschreibt.
3. Öffne ein Terminal im entpackten Ordner. Das Fix-Skript lädt die
   benötigte Steam-API automatisch herunter. Ersetze den Beispielpfad durch den
   `game`-Ordner deiner Installation. In diesem Ordner muss
   `bin/win64/hlvr.exe` liegen.

   ```sh
   sh scripts/fix-half-life-alyx.sh "/pfad/zu/Half-Life Alyx/game" &&
     sh scripts/prepare-half-life-alyx-launcher.sh --starter
   ```

4. Öffne AnkerGames und drücke bei Alyx **Play**. Wenn AnkerGames geänderte
   Dateien meldet, wähle **Keep my files**. Eine Reparatur setzt die
   ursprünglichen Steam-DLLs wieder ein.
   Der Pfeil neben **Play** zeigt unter **Launch into** auch die ausführbare
   Datei `hlvr.exe`.

   ![Alyx im AnkerGames-Launcher mit Play und dem geöffneten Launch-into-Menü](../../../assets/half-life-alyx-launch-into.png)

5. Wenn das Launcher-Paket und NoVR installiert sind, wähle Sprache und VR oder NoVR im selben Fenster und klicke auf **Spielen**. Bei den Standarddialogen wählst du zuerst die Sprache.

   ![Sprachwahl des Alyx-Starters mit Deutsch als aktueller Sprache](../../../assets/half-life-alyx-starter-language.png)

6. Wähle bei den Standarddialogen den Startmodus. Davor kann der Starter ein Update für den Linux-Fix
   anbieten.

   So sieht die Modusauswahl bei installierter Mod aus.

   ![Alyx-Startdialog mit Start in VR und Start without VR](../../../assets/half-life-alyx-starter-dialog.png)

### Updates für den Linux-Fix

Ab v10 prüft der Starter beim Klick auf **Play** höchstens einmal innerhalb
von 24 Stunden die veröffentlichten Alyx-Fix-Releases des Repositorys auf
GitHub. Er vergleicht deren Versionsnummer mit deiner installierten Version.
Gibt es ein neueres Release, zeigt der Dialog beide Versionen an und fragt,
ob du es installieren möchtest. Nach deiner Bestätigung zeigt der Starter
den Download an, prüft die ZIP-Datei anhand der Prüfsumme von GitHub und
meldet das Ergebnis. Wenn du ablehnst oder GitHub gerade unerreichbar ist,
kannst du mit der installierten Version starten.

Wenn du das AnkerGames-AppImage nutzt und **Play** vor dem Sprachdialog
abbricht, installiere v20 manuell. Das gilt auch, wenn du eine ältere Version
nutzt. Beende AnkerGames, entpacke das Paket aus
[Schritt 1](#gemeinsame-einrichtung) und führe daraus einmal
`sh scripts/prepare-half-life-alyx-launcher.sh --starter` aus. v16 hält die
mitgelieferten AppImage-Bibliotheken von den Dialogprogrammen des Systems,
Python und UMU fern.
Die Update-Prüfung gilt für die Skripte des Linux-Fixes. Die Mod installierst du
über **Install HLA-NoVR first**.

## Steam-Fix für VR

1. Wähle **Start in VR (needs a headset)**. Der Starter übergibt die
   Startoptionen für den regulären VR-Modus.
2. Prüfe, ob das Spiel über das Valve-Logo hinaus bis zum Hauptmenü startet.
   Zum Spielen brauchst du eine eingerichtete VR-Brille.

## Steam-Fix mit HLA-NoVR

1. Wähle **Install HLA-NoVR first** und bestätige den Download, wenn der
   Starter danach fragt. Der Starter ermittelt den aktuellen Commit im
   offiziellen Steam-Deck/Linux-Zweig `steam_deck` und lädt genau diesen Build.
   Ein Fenster zeigt Download und Installation. Danach erhältst du eine
   Rückmeldung und kehrst zur Startauswahl zurück.
2. Wenn die Modusauswahl erneut erscheint, wähle **Start without VR
   (HLA-NoVR)**. Bei späteren Starts kannst du diesen Modus direkt wählen.
3. Im Hauptmenü erkennst du die aktive Mod an **NOVR Version**. Wenn du von
   VR wechselst, beginne ein neues Spiel. Bestehende NoVR-Spielstände kannst
   du fortsetzen.

Bei **Start without VR (HLA-NoVR)** wendet der Starter diese Korrekturen
automatisch an.

- Eine Untertitelanzeige und keine falsche VR-Warnung bei NoVR-Spielständen.
- Ursprüngliche **F9**-Belegung der Mod nach früheren Fixes wiederherstellen.
- Greifhilfe und Spielhinweis für die Scout-Figur in Russells Labor.
- Korrigierter Ursprung der Pistolenschüsse im getesteten Alyx-Build.
- Hinweis zum Ducksprung am Fenster in Kapitel 2. Drücke bei Standardbelegung
  zuerst **Leertaste** und halte dann in der Luft **Strg**, während du dich
  durch das Fenster bewegst.
- Fehlendes Multifunktionswerkzeug beim Laden eines Spielstands am Eingang
  zur Quarantänezone wiederherstellen. Drücke **1** in der oberen
  Ziffernreihe, um es auszurüsten. Ziel auf den runden Combine-Anschluss
  und aktiviere ihn mit **Linksklick**.
- Lose Munition und loses Polymer in Griffweite mit einem Druck auf **E**
  aufnehmen.
- Hinweis an den blockierten Zugtüren in Kapitel 2 anzeigen, sobald du auf
  die Metallstange zielst, die eine Tür zuhält.
- Symbole in der NoVR-Waffenauswahl wiederherstellen.
- Beim Zielen auf eine Heilstation in Reichweite den nächsten Schritt
  anzeigen.

### NoVR in v20

Version 20 übernimmt die Hotel-Korrekturen nach v18. Die Desktop-Tastenhilfe
und die Taschen- und Waffenbezeichnungen erscheinen kleiner und weniger fett.
Die Taschenlabels stehen näher am Gesundheits-HUD. Die
markierte deutsche Funkzeile wird für den NoVR-Start aufrecht und fett statt
kursiv eingeblendet. Das deutsche Untertitelarchiv des Spiels bleibt
unverändert. Die Änderung an der Funkzeile ist kein allgemeiner Fix für
alle Darstellungsfehler der Untertitel.

Bei der betroffenen NoVR-Version ergänzt der Starter den fehlenden Eintrag für
den Combine-Suppressor. Dadurch kann der Gegner in der Verarbeitungsanlage
wieder angreifen, auch wenn du direkt vor ihm gespeichert hast. Die Änderung
betrifft nur das bekannte NoVR-Archiv.

Gehe in der Verarbeitungsanlage dicht an die Gittertür mit dem roten Griff heran. Ziele auf das Gitter und drücke einmal **E**. Die Tür öffnet sich über ihre normale Interaktion.

Wenn die farbigen Leitungen am zweiten Stromkreis in der Verarbeitungsanlage verschwinden, scanne den Anschluss erneut mit dem Multitool. Die bisherigen Drehungen bleiben erhalten.

Geh in der Brennerei dicht an die erste weiße Schiebetür mit dem roten Riegel heran. Ziele auf die Türfläche oder den Griff und drücke einmal **E**. Warte kurz, bis die Tür zur Seite gleitet.

Nach dem Stromausfall am Aufzug bleibt der Rückweg zum Kühlraum durch das Rolltor offen. Wenn er in einem älteren NoVR-Spielstand blockiert ist, öffnet sich das Rolltor beim Laden wieder, solange der erste Stromkreis noch nicht fertig ist. Die Aufzugstür und das Kabelrätsel bleiben unverändert.

Sind beide Stromkreise fertig, ziele in der Kabine direkt auf den roten Aufzugsknopf und drücke einmal **E**. Warte kurz auf die Szene. Wenn Jeff am selben Punkt hängen bleibt, setzt der NoVR-Fix seine vorgesehene Szene wieder in Gang, ohne die Fahrt zu überspringen.

### NoVR-Tasten und Hotelkeller

Im AnkerGames-Launcher kannst du unter **Tastenbelegung** eine belegte Taste übernehmen. Prüfe die bisherige Aktion und wähle **Übernehmen** oder **Abbrechen**. Nach der Übernahme steht bei der bisherigen Aktion **Nicht belegt**. Erst **Spielen** übernimmt die Änderungen für NoVR. **F7** und **F8** bleiben als Ausweichtasten reserviert.

Mit **Bild auf** und **Bild ab** änderst du die Spiellautstärke in Schritten von fünf Prozentpunkten. Im Parkhaus zeigt die Tastenhilfe während der Benutzung **[E] / [J] Aussteigen** an. Statt **E** gilt deine aktuelle Benutzen-Taste. **J** erscheint nur, wenn es dafür frei ist.

Im Standard-Hauptmenü beendet **F10** das Spiel. Der Tasteneditor erfordert das Launcher-Paket. Automatische Updates aktualisieren nur die Skripte.

**P** pausiert das Spiel und setzt es beim nächsten Drücken fort. Wenn du Pause im Launcher umbelegt hast, gilt deine gewählte Taste. Sobald der Abspann sichtbar ist, kannst du ihn mit **Benutzen** (standardmäßig **E**) überspringen und zur nächsten Szene gelangen.

Mit **E** benutzt du weiterhin Gegenstände. **I** führt `impulse 101` für
alle Waffen und Munition aus. **O** schaltet den Gottmodus ein oder aus.
**F8** und **F7** bleiben als alternative Tasten verfügbar, sofern sie nicht
in NoVRs `bindings.lua` verwendet werden. Bereits in dieser Datei verwendete
Tasten werden nicht überschrieben; die Tastenhilfe zeigt die verfügbare
Belegung und den aktuellen Noclip-Status (standardmäßig **L**). Beim
Umschalten über **O** oder **F7** erscheint kurz „Gottmodus: An“ bzw. „Aus“.
Die Cheats
werden erst beim Drücken von **I**, **O** oder der jeweiligen Alternativtaste
für die laufende Spielsitzung aktiviert.

Ziel am Hotelfahrstuhl auf das Bild und drück **E**, um Bild und Rückwand
wegzuräumen. Am Sicherungskasten spielst du das ursprüngliche Stromrätsel.
Heb im Keller das Blitzhundherz mit **E** auf. Geh mit dem Herz in der
Tasche vor den Sockel, ziel darauf und drück **X**. Sind beide Taschen voll,
ziel zuerst auf freien Boden und mach mit **X** einen Platz frei.
[Hotel-Testprotokoll](../../../evidence/17-half-life-alyx-hotel-heart-socket.txt)

Im Kontrollraum weiter oben im Hotel gibst du die Kisten frei, indem du
die Schnellfeuerwaffe und die Magazine aus der Ablage mit **E** aufnimmst.
Wenn die Ablage im Spielstand schon leer ist und der Durchgang blockiert
bleibt, ziel auf die Kisten und drück **E**. Lose Kisten kannst du
danach mit **E** aus dem Weg schieben.

![Alyx-Hauptmenü nach dem Start in NoVR über AnkerGames](../../../assets/half-life-alyx-novr-menu-launcher.jpg)

<details>
<summary>Startdialog fehlt, Mod-Download schlägt fehl oder der Steam-Fehler kehrt zurück</summary>

- Prüfe unter **Manage → General → Start with**, ob `hlvr.exe` gewählt ist.
  Falls Gamescope für Alyx aktiv ist, schalte es für den Startdialog aus.
- Wenn du die Mod gezielt neu installieren möchtest, beende Alyx und
  führe aus dem aktuellen Fix-Paket
  `HLA_STARTER_MODE=install sh scripts/half-life-alyx-starter.sh umu-run "/pfad/zum/game/bin/win64/hlvr.exe"`
  aus. Der Befehl lädt den aktuellen Linux-Build. Ein normaler Start über
  **Play** startet die bereits installierte Mod.
- Falls du gezielt ein bereits heruntergeladenes Archiv installieren möchtest,
  kannst du es als zweiten Parameter an
  `sh scripts/install-half-life-alyx-novr.sh "/pfad/zum/game" "/pfad/zur/mod.zip"`
  übergeben. So installierst du den Stand dieses Archivs.
- Wenn der Steam-Fehler nach einer Reparatur oder Neuinstallation zurückkehrt,
  schließe AnkerGames und wiederhole die gemeinsame Einrichtung. Wähle beim
  nächsten Hinweis **Keep my files**.

</details>

<details>
<summary>NoVR startet in einem kleinen Fenster oder mit schwarzen Rändern</summary>

Unter Wayland kann nach einem früheren Start eine kleinere Auflösung für
den Vollbildmodus gespeichert bleiben. Für NoVR fordert der Starter dann
bei einem einzelnen Monitor ein randloses Fenster in der von XWayland
gemeldeten Desktopauflösung an. Bei mehreren Monitoren oder unbekannter
Auflösung nutzt er `-coop_fullscreen`. Eigene Anzeigeoptionen haben Vorrang.

1. Beende Alyx und öffne in AnkerGames **Manage → General → Launch arguments**.
2. Entferne alte Anzeigeoptionen, damit der Starter bei gespeichertem
   Vollbildmodus die Größe automatisch wählt. Du kannst die Größe auch
   selbst angeben, bei einem Desktop mit 1920 × 1080 beispielsweise mit
   `-windowed -noborder -w 1920 -h 1080`.
3. Starte Alyx über **Play → Start without VR (HLA-NoVR)**.

</details>

<details>
<summary>E greift keine Gegenstände in Russells Labor</summary>

Wenn du den Starter bereits eingerichtet hast, entpacke das aktuelle
Skriptpaket und führe daraus bei geschlossenem AnkerGames
`sh scripts/prepare-half-life-alyx-launcher.sh --starter` aus. Starte Alyx
dann über **Play → Start without VR (HLA-NoVR)**.

1. Lade mit **F9** deinen vorhandenen Schnellspielstand, in dem Russell
   auf einen Gegenstand wartet.
2. Nahe dem Holotisch erscheint ein Hinweis auf die kleine Scout-Figur.
   Ziel direkt auf sie und drücke **E**. Die Figur folgt deinem Blick,
   während du sie trägst.
3. Geh an den Holotisch heran, ziele auf die Mitte der Holokarte
   und drücke erneut **E**, um die Figur abzulegen. Sobald die Figur dort
   liegt, geht Russells Dialog weiter.

Der Fix behebt die Blockade am Holotisch in Kapitel 1. Das Aufnehmen und
Ablegen der Scout-Figur wurde nach **F9** mit einem vorhandenen
NoVR-Schnellspielstand bestätigt. Russell fordert im Spiel einen Gegenstand
an. Der Fix stellt sicher, dass du die Aufgabe mit der Scout-Figur
abschließen kannst. Sobald der Tischtrigger ausgelöst hat, funktioniert
**E** wieder wie bei den übrigen Interaktionen.

Die Warnung **VR save not supported** allein sagt nichts darüber aus, ob der
Spielstand im Headset-Modus entstanden ist. Bei einem vorhandenen NoVR-Stempel
unterdrückt der aktuelle Patch diesen Fehlalarm.
[Versionsdatei](https://github.com/HLANoVR/HLA-NoVR/blob/steam_deck/game/hlvr/scripts/vscripts/version.lua) ·
[NoVR-Schnellladen im Quellcode](https://github.com/HLANoVR/HLA-NoVR/blob/0d29fc0486f89b3da6fdbb2517c0a50638320e90/game/hlvr/scripts/vscripts/novr.lua#L1233)

</details>

<details>
<summary>Nach Russells Labor geht es am Gittertor weiter</summary>

1. Nimm die Pistole und das Magazin, die Russell in den Hof wirft.
   Geh dicht an das Magazin heran, ziel darauf und drücke **E**.
2. Lade die Pistole mit **R** nach. Wenn der Munitionszähler sichtbar ist,
   zeigt er die Schusszahl im Magazin an.
3. Stell dich vor das Gittertor und schieß gezielt auf das Vorhängeschloss.
   Öffne danach das Tor mit **E**, falls es noch geschlossen ist.

Bei der getesteten Windows-Spielversion unter Proton starteten normale
NoVR-Pistolenschüsse am Kartenursprung. **v9** korrigiert die Startposition
beim NoVR-Start für den geprüften Build. Nach dem Neustart kannst du deinen
bestehenden Spielstand laden und das intakte Schloss mit der normalen
linken Maustaste selbst aufschießen. Der Starter prüft die Spielversion
und ändert die Pistolenroutine nur im laufenden Prozess.

Der schwebende Handschuh kann nach dem Einsatz der Gravitationshandschuhe
weiterhin auftreten.
[Valve-Entwicklerkommentar zum Schloss](https://combineoverwiki.net/wiki/Developer_commentary/Half-Life:_Alyx) ·
[Testprotokoll](../../../evidence/12-half-life-alyx-steam.txt)

</details>

<details>
<summary>Gesundheit, Polymer oder Munition fehlen im NoVR-HUD</summary>

Alyx’ Monitor-HUD zeigt unten links Gesundheit und Polymer und unten rechts
die Munition. Die große Zahl zeigt die Schusszahl im Magazin, die kleine
die Reserve. `HPHV` zeigt an, dass in den Handgelenk-Taschen eine Heilspritze
und eine Kartusche für die Heilstation stecken.

**v16** stellt das untere HUD bei der geprüften Windows-Spielversion unter
Proton wieder her. Starte NoVR über den Linux-Starter und lade deinen
bestehenden Spielstand. Der Starter prüft die Spielversion und wendet die
Korrektur im laufenden Spiel an. Spielstand und Originaldateien bleiben
erhalten. Der Patch blendet auch den Platzhalter über der Munitionsanzeige
aus, weil die Mod dort kein Symbol hinterlegt.

Für eine kleinere Gesundheits- und Polymeranzeige trägst du einen
Prozentwert von 50 bis 150 in `~/.config/ankergames-linux/half-life-alyx-hud-size`
ein. Mit `90` wird die Anzeige etwas kleiner. Munition und Handgelenktaschen
haben in Alyx eine eigene Darstellung.

[Valves Anleitung zum Monitor-HUD](https://help.steampowered.com/de/faqs/view/0903-351B-CFB0-FB08) ·
[Testprotokoll](../../../evidence/12-half-life-alyx-steam.txt)

</details>

<details>
<summary>Munition und Polymer aufnehmen oder eine Zugtür in Kapitel 2 freigeben</summary>

- Geh dicht an ein loses Magazin oder Stück Polymer heran, ziel darauf und
  drücke einmal **E**. In Griffweite landet es direkt im Inventar.
  Auf Distanz greifen weiterhin die NoVR-Gravitationshandschuhe.
- Ziel auf die Metallstange quer vor der Zugtür. Der Hinweis sagt dir,
  dass du auf die Stange schießen musst, um die Tür freizugeben. Er erscheint
  auch nach dem Laden eines Spielstands mit noch blockierter Tür.

</details>

<details>
<summary>Munition ohne impulse 101 hinzufügen</summary>

Wenn du nur Munition brauchst, gib den passenden Befehl in der NoVR-Entwicklerkonsole ein:

- Pistole: `hlvr_addresources 30 0 0 0`
- Schrotflinte: `hlvr_addresources 0 0 6 0`

`impulse 101` ist in v17 für die geprüfte NoVR-Spielversion korrigiert.
Das HUD zeigt die tatsächlich gehaltene Waffe und einen Munitionszähler.
Die Befehle oben erhöhen gezielt nur die gewünschten Ressourcen.
[Testprotokoll](../../../evidence/13-half-life-alyx-novr-impulse-101.txt)

</details>

<details>
<summary>Die Winde für die Schrotflinte im Tunnel freigeben</summary>

An der Tunnelwinde unter der hängenden Schrotflinte zielst du auf die
blockierende Stange und drückst **E**, sobald die Szene die Winde freigibt.
Die Stange fällt heraus, ohne Munition zu verbrauchen.

Die Schrotflinte braucht eigene Patronen. Zeigt sie `0/0`, sammle
Schrotpatronen mit **E**. Wähle die Schrotflinte mit **3**, bestätige mit
der linken Maustaste und lade sie mit **R**. Mit **Q** wechselst du zur
zuletzt benutzten Waffe, sofern sie Munition hat.

</details>

<details>
<summary>Heilstation mit leerem Steckplatz benutzen</summary>

Der blaue Umriss zeigt, wo der Heilkanister eingesetzt wird. Bei voller
Gesundheit kannst du an der Station vorbeigehen.

1. Nimm einen Heilkanister mit **E** auf. Falls die Handfläche noch
   eingeklappt ist, öffne zuerst die Station mit **E**.
2. Ziel auf den runden Steckplatz mit dem blauen Umriss und setze den
   Kanister dort ein. Falls er in einer Handgelenktasche liegt, geh nah
   an den Steckplatz heran, ziel darauf und hol ihn mit **X** heraus.
3. Ziel auf die leuchtende Handfläche und halte **E** zum Heilen gedrückt.

</details>

<details>
<summary>Alyx bleibt beim Start vor dem Hauptmenü hängen</summary>

Wenn der Launcher auf das Spielfenster wartet oder Alyx am Logo stehen bleibt,
kannst du für Alyx unter **Manage → General → Launch arguments** die Option
`-sdlaudio` testen. Auf dem getesteten Linux-System erreichte Alyx damit das
NoVR-Hauptmenü und öffnete einen Audiostream.

</details>

Drücke im NoVR-Spiel **C** für die Entwicklerkonsole und **Esc** zum Schließen.

## Getestet

| Prüfung | Beobachtung |
| --- | --- |
| Start nur mit Steam-Fix | Steam-Netzwerk initialisiert, Hauptmenü geöffnet. Spielen mit VR-Brille wurde nicht getestet. |
| NoVR-Start über AnkerGames | **Play** öffnete das NoVR-Hauptmenü. Die Mod wurde im Test aus einem lokalen Archiv installiert. Der Download im Dialog wurde nicht getestet. |
| NoVR-Kartenladen | Die Karten `a1_intro_world` und `a3_hotel_lobby_basement` wurden per Startargument geladen. |
| NoVR-Untertitel | Der installierte Wrapper wurde mit `umu-run` und dem AnkerGames-Prefix aufgerufen. Auf der geladenen Karte erschien „Halte weiter Stellung.“ einmal im Bildschirm-HUD. |
| VR-Start nach den Patches | Der Trockenlauf des Wrappers übergab `hlvr.exe` ohne NoVR-Optionen und führte das Patch-Skript nicht aus. Spielen mit Brille wurde nicht getestet. |
| NoVR-Schnellladen auf einem NoVR-Spielstand | `quick.sav` in `a1_intro_world_2` wurde mit F9 geladen. `vr_enable_fake_vr` war 0, der Blick blieb 63 Grad nach unten, Fadenkreuz und Aufnahmehinweis fehlten. Nach `vr_enable_fake_vr 1` war der Blick waagerecht, das Fadenkreuz wurde gezeichnet und `[E] Pick Up/Drop Object` erschien an der Tasse. Das Aufnehmen selbst wurde in diesem Test nicht ausgelöst. |
| VR-Warnung | Der installierte Patch wurde auf einer frischen `a1_intro_world` und auf einem NoVR-Spielstand geprüft: keine Warnungsentität. Ohne die `novr_precachemodels`-Bedingung, nur für diesen Test entfernt, erschien die Warnung wieder; ein Spielstand ohne NoVR-Stempel warnt also weiterhin. |
| Von NoVR geschriebener Spielstand | `save novr_fresh_test` auf einer frischen NoVR-Karte speicherte `prop_hmd_avatar`, `hl_prop_vr_hand` und `point_hmd_anchor`; deshalb stufte die alte Prüfung NoVR-Spielstände als VR ein. |

<details>
<summary>Screenshots der geladenen Karte, des Untertitelfixes und des Schnellladefixes</summary>

![Geladene erste Karte a1_intro_world im NoVR-Modus](../../../assets/half-life-alyx-novr-gameplay.jpg)

![Doppelte Untertitel vor dem Fix](../../../evidence/12-half-life-alyx-subtitles-double.jpg)

![Eine sichtbare Untertitelzeile nach dem Fix](../../../evidence/12-half-life-alyx-subtitles-fixed.jpg)

![Nach F9: kein Fadenkreuz, kein Aufnahmehinweis, Kamera auf dem Boden](../../../assets/half-life-alyx-novr-quickload-before.jpg)

![Gleicher Spielstand mit Fake-VR: Fadenkreuz und Aufnahmehinweis an der Tasse](../../../assets/half-life-alyx-novr-quickload-after.jpg)

</details>

[Vollständiges Testprotokoll](../../../evidence/12-half-life-alyx-steam.txt)

## Volle Taschen und Flaschen

Wenn beide Taschen voll sind, zieht der Handschuh eine lose Batterie nicht mehr an. Der Hinweis nennt deine Taste zum Ablegen. Ziele auf freien Boden, lege einen Gegenstand ab (standardmäßig **X**) und nimm die Batterie mit **E** auf. In der Destillerie zeigt ein Hinweis nach dem Aufnehmen einer Flasche, dass sie in der Tasche liegt und wie du sie herausholst.

Am Wasserturm lassen sich Gittertor **4** und das zweite Gittertor im Gang mit **E** öffnen. Ziele auf das jeweilige Gitter. Der Fix ändert weder Schlösser noch andere Türen.

Beim Wechsel vom Wasserturm ins Parkhaus entfernt der lokale NoVR-Fix den Kabeleffekt am Aufzug und dessen Zielpunkt, sobald der Kartenwechsel beginnt. Im Test ließ sich die bestehende Kampagne im Parkhaus speichern und wieder laden.
