# Stadion-Reporter – Discord Bundesliga-Ticker für Stadion-Echo (OpenLigaDB + API-Football)

Live-Ticker für 1. und 2. Bundesliga in Discord. Datenquelle: die kostenlose
[OpenLigaDB](https://www.openligadb.de) (kein API-Key).

## Neu in v5: Live-Daten von API-Football + Vereins-Abos

Zwei Ausbaustufen. Beide sind optional, ohne Key läuft der Bot wie bisher.

**1. Ohne API-Key (sofort nutzbar)**
- **Push-taugliche Titel:** Die Handy-Benachrichtigung zeigt bei Bot-Posts den Embed-Titel. Darum steht dort
  alles Wichtige: `⚽ TOOOR für FC Bayern München! 2:1 – H. Kane (67')`, `🟢 Anpfiff: Bayern – Dortmund`.
  Wer zusätzlich eine Textzeile über jedem Post will: `PUSH_CONTENT=true` (Standard aus, sieht im Chat doppelt aus).
- **Vereins-Abos** (siehe unten): Anpfiff, Tore, Halbzeit und Endstand des eigenen Vereins kommen per DM.

**2. Mit `API_FOOTBALL_KEY`** ([api-football.com](https://www.api-football.com), Pro-Plan, 7.500 Anfragen/Tag)

| Was | Wo (Standard) |
|---|---|
| 🗞 **Vorbericht** 3 h vor Anpfiff: Ausfälle beider Teams, letzte 5 direkte Duelle, Schiri | Spiel-Channel + Abo |
| 📋 **Aufstellung** als Bild: Spielfeld mit beiden Formationen, Nummern, Namen, Trainer, Bank | Spiel-Channel + Abo |
| 🟢 **Anpfiff zum echten Anstoß**: verspätete Anstöße werden erkannt | überall |
| ⚽ **Tore in ~10–20 s** mit Schütze, **Vorlage** und Minute inkl. Nachspielzeit (`45+2'`) | überall + Abo |
| 🟨 Gelb · 🟥 Rot · 🟨🟥 Gelb-Rot | Rot/Gelb-Rot überall, Gelb nur Spiel-Channel |
| 🔁 **Wechsel**: Doppelwechsel als *ein* Post | Spiel-Channel |
| 📺 **VAR**-Entscheidungen (Tor aberkannt, Elfmeter bestätigt …) · ❌ verschossene Elfmeter | überall |
| 📊 **Zwischenbilanz** 15'/30'/60'/75': Ballbesitz, Schüsse, Ecken + Spruch je nach Spielverlauf | Spiel-Channel |
| 🔥 **Druckphase**: ein Team schießt ≥ 3× in 6 Min. | Spiel-Channel |
| ⏳ **Schlussphase** ab 80': "Kann Köln noch ausgleichen?" | Spiel-Channel |
| ⏸ **Halbzeit zum echten Pfiff** und 🏁 Abpfiff mit **Statistik** (Ballbesitz, Schüsse, xG, Ecken, Karten …), **Spieler des Spiels**, Vorlagen | Statistik im Spiel-Channel |
| 📡 Konferenz mit **echter Spieluhr** (`67'`, `45+2'`, `HZ`) und 🟥 bei Unterzahl | Konferenz |

Was wohin geht, regeln `TICKER_CONFERENCE_EVENTS` und `TICKER_MATCH_EVENTS` (siehe `.env.example`).
Alle Texte stehen in `app/assets/sprueche.yaml` und lassen sich wie die anderen Sprüche ändern.

**Schnellste Quelle gewinnt:** Kennt OpenLigaDB ein Tor früher als API-Football, wird es sofort gepostet.
API-Football hat dann 4 Minuten Zeit nachzuziehen (Schütze/Vorlage kommen per Edit). Zieht sie nicht nach,
war es ein Eingabefehler bei OpenLigaDB, und es kommt die übliche Korrektur.

**So funktioniert es:** OpenLigaDB bleibt das Rückgrat (Spielplan, IDs, Channels, Tabelle, Torjäger).
Der Bot ordnet jedes Spiel einmal einem API-Football-Fixture zu (Anstoßzeit + Vereinsnamen,
gespeichert in `af_fixture_map`). Live holt er dann alle laufenden Spiele mit **einer** Anfrage
(`/fixtures?ids=…`) und reichert den OpenLigaDB-Stand damit an. Die Tor-Schlüssel bleiben gleich,
ein Wechsel der Quelle erzeugt also keine doppelten Posts. Fällt API-Football aus oder ist das
Kontingent leer, läuft der Ticker mit OpenLigaDB weiter, ohne Korrektur-Spam.

**Kontingent:** Live 1 Anfrage/10 s (= 360/h), Aufstellung alle 5 Min. bis sie da ist,
Vorbericht 2 je Spiel, Zuordnung 1 je Liga. Ein voller Samstag braucht rund **3.000 Anfragen**.
`API_FOOTBALL_DAILY_BUDGET` ist die harte Grenze. Unter 300 verbleibenden Anfragen wird nur noch
alle 40 s abgefragt.

### Vereins-Abos (DM)

- `/abo <verein> [umfang]`: Verein abonnieren. Umfang **alles** (Vorbericht, Aufstellung, Anpfiff,
  Tore, Platzverweise, Halbzeit, Endstand) oder **nur Tore & Endstand**.
- `/abos`: eigene Abos ansehen, entfernen, Umfang umschalten · `/abo_entfernen <verein>` bzw. `alle:True`
- `/abo_center` (Admin): postet ein **Panel mit Auswahlmenüs** (eine Liga je Menü) und den Buttons
  *Meine Abos*, *Test-DM*, *Alle löschen*. Am besten in einem eigenen Channel posten und anpinnen.
  Das Panel funktioniert auch nach einem Neustart weiter.
- User müssen **DMs von Server-Mitgliedern erlauben**. Der Bot schickt beim Abonnieren eine
  Bestätigung und sagt Bescheid, wenn sie nicht ankommt.
- Jede Meldung geht genau einmal raus (auch nach Neustart), gedrosselt auf `DM_PER_SECOND`.

### Danke für Server-Boosts

Boostet jemand den Server, bedankt sich der Bot öffentlich („💸 Neuer Trikotsponsor!“, mit Fortschrittsbalken
bis Level 3). Steigt der Server ein Boost-Level auf, gibt es einen Jubel-Post mit den neuen Vorteilen.
- Discord legt die Booster-Rolle selbst an („Server Booster“): in den Rollen umbenennen (z.B. *Trikotsponsor*),
  einfärben, **über „Stammspieler“** ziehen und „getrennt anzeigen“ anhaken.
- `.env`: `BOOST_THANKS`, `DISCORD_BOOST_CHANNEL_ID` (0 = Willkommens-Channel bzw. System-Channel),
  `BOOST_TITLE` (so heißen Booster im Dank, passend zum Rollennamen).
- Vorschau: `/test_boost` (Admin).

### Einrichtung & Test in der Winterpause

1. Branch auf den **Test-Server** holen: eigener Bot-Token, eigene `DISCORD_GUILD_ID`, eigene Datenbank
   (z.B. `football_bot_test`), damit der Live-Bot unberührt bleibt.
2. **Ohne Key testen:** `/test_live` spielt ein komplettes Beispielspiel (3:1 mit Karten, Wechseln, VAR,
   verschossenem Elfmeter, Aufstellung, Vorbericht, Statistik) in Konferenz und Test-Spiel-Channel.
   Die Daten sind ausgedacht, das Layout ist echt. `/test_aufraeumen` räumt wieder auf.
   `/abo_center` posten und Abo + Test-DM ausprobieren.
3. **Mit echten Daten testen:** `/test_live quelle:echt` spielt ein **echtes, beendetes Spiel** von
   API-Football Minute für Minute nach (Tore, Karten, Wechsel, VAR, Aufstellung, Vorbericht, Statistik),
   in 2–4 Anfragen. Ohne `saison` wird das letzte Spiel der laufenden Saison genommen (das testet auch
   die Zuordnung OpenLigaDB ↔ API-Football). Der **Free-Plan** (100 Anfragen/Tag) kennt nur die
   Saisons 2022–2024, dann `saison:2024 spieltag:12 spiel:3`. Für den Free-Plan in der `.env`:
   `API_FOOTBALL_POLL_SECONDS=120`, `API_FOOTBALL_DAILY_BUDGET=95`.
   Rohdaten ansehen/weitergeben: `python -m tools.af_dump --liga bl1 --saison 2024 --spieltag 12`
   speichert den Spieltag als JSON unter `data/`.
4. **Liga-IDs und Abdeckung prüfen:** `/af_check` zeigt je Liga, was API-Football liefert
   (✅/❌ Events, Aufstellung, Statistik, Noten, Ausfälle). Wettbewerbe ohne Livescore bleiben laut Doku
   während des Spiels auf „nicht angepfiffen“. Dann nutzt der Bot nach 12 Minuten automatisch nur
   OpenLigaDB. `/af_check` listet außerdem alle deutschen Wettbewerbe bei API-Football. Stimmt eine ID nicht,
   `API_FOOTBALL_LEAGUES` anpassen. Die Frauen-Bundesliga und frühe Pokalrunden haben weniger Daten,
   fehlende Teile werden einfach weggelassen.
5. Nach der Pause: Pro-Plan buchen, Key in die Live-`.env`, `sudo systemctl restart football_bot`, `/status`.

Neue Tabellen (`af_fixture_map`, `team_subscriptions`) legt der Bot selbst an (Doku: `app/migrations/002_*.sql`).

## Channel-Aufbau (ab v4)

```
📁 Live-Ticker            (deine Kategorie, Bot legt hier ggf. Pokal/Frauen an)
   #die-konferenz         DISCORD_TICKER_CHANNEL_ID – alle Spiele 1. + 2. Liga, Live-Konferenz, Tabellen
   #dfb-pokal             automatisch, Konferenz DFB-Pokal
   #frauen-bundesliga     automatisch, Konferenz Frauen-Bundesliga + DFB-Pokal Frauen
📁 Bundesliga 1           automatisch, jeden Spieltag neu
   #🔴dortmund-vs-köln    Vorschau, Anpfiff, Tore, Halbzeit, Endstand – nur dieses Spiel
   #bayern-vs-leverkusen
📁 Bundesliga 2
   #✅magdeburg-vs-fürth
```

- `MATCH_CHANNEL_PREPARE_HOURS` (Standard 24) vor dem ersten Anstoß eines Spieltags legt der Bot die
  Spiel-Channels an und löscht die des alten, beendeten Spieltags. Verlegte Spiele behalten ihren Channel,
  bis sie gespielt sind.
- 🔴 = läuft, ✅ = beendet (Discord erlaubt nur 2 Umbenennungen pro 10 Min. – reicht dafür).
- Discord-Textchannels können keine Großbuchstaben/Leerzeichen → `dortmund-vs-köln`. Der volle Name
  steht im Channel-Thema. Trenner: `MATCH_CHANNEL_SEPARATOR`.
- Rechte der Spiel-Channels kommen von der Kategorie: einmal in „Bundesliga 1/2" `@everyone` →
  *Nachrichten senden* aus, dann ist jeder neue Channel automatisch schreibgeschützt.
- **Karten (Gelb/Gelb-Rot/Rot) gibt es nicht:** OpenLigaDB liefert pro Spiel nur Ergebnisse und Tore.
- Pokal: Verlängerung und Elfmeterschießen werden erkannt („2:2 i.E.", Elfmeterschießen 4:3).

## Was der Bot automatisch postet

| Event | Wann |
|---|---|
| 🏟 Tagesübersicht | `PRE_KICKOFF_WAKE_MINUTES` vor dem ersten Anstoß des Tages |
| 🟢 Anpfiff (mit Wappen-Bild) | zur Anstoßzeit (OpenLigaDB hat keinen Live-Status → zeitbasiert) |
| ⚽ Tor (mit Spielstand-Karte) | sobald Tor oder Spielstand in der API auftaucht; Torschütze wird per **Edit nachgetragen** |
| ⚠️ Korrektur | wenn ein Tor wieder verschwindet (VAR/Datenfehler) |
| ⏸ Halbzeit | 50 Min. nach Anpfiff (OpenLigaDB trägt „Halbzeit 0:0“ schon beim Anpfiff ein → zeitbasiert) |
| 🏁 Abpfiff | mit Halbzeitstand, Zuschauern und allen Torschützen |
| 📡 Live-Konferenz | **eine** Nachricht pro Tag, die laufend editiert wird (alle Spielstände) |
| 📊 Tabelle | ein paar Minuten nach dem letzten Spiel des Tages je Liga |

Alles ist idempotent (Tabelle `posted_events`): Neustarts erzeugen keine Duplikate,
und ein Event gilt erst als gepostet, wenn Discord die Nachricht angenommen hat.
Startet der Bot erst nach einem Spiel, wird nur der Abpfiff nachgereicht statt alles zu spammen.

## Spielstand-Karten

Mit `SCORE_CARDS=true` (Standard) kommen Tor, Halbzeit und Abpfiff als Bild: Wappen links/rechts,
großer Spielstand (die Zahl des Torschützen- bzw. Sieger-Teams in Gold), darunter Torschütze und
Minute bzw. alle Tore je Team, beim Abpfiff zusätzlich HZ / n.V. / i.E.
Der Spruch bleibt als Text im Embed, der Spielstand steht im Titel (für Push-Benachrichtigungen).
Klappt das Bild nicht, wird automatisch das klassische Text-Embed gepostet. `SCORE_CARDS=false` = nur Text.
Testen: `/test_tor`, `/test_halbzeit`, `/test_abpfiff`, `/test_spiel`.

## Wappen

Liegen in `app/assets/crests/<teamId>.png|svg`. Fehlende lädt der Bot selbst aus `teamIconUrl`
von OpenLigaDB, wandelt sie in PNG um (SVG über cairosvg, sonst Wikimedia-Thumbnail) und behält sie:

- nach jedem Saison-Sync (Start + alle `FULL_SYNC_INTERVAL_HOURS`) für alle Teams aller Ligen
- **zum Saisonende**: Ist eine Liga durchgespielt, werden die Teams der Liga darunter geladen
  (2. BL ← 3. Liga, 1. BL ← 2. BL, Frauen-BL ← 2. Frauen-BL – also alle möglichen Aufsteiger
  inkl. Relegation) und, sobald OpenLigaDB ihn veröffentlicht, der Spielplan der neuen Saison.
  So liegen die Wappen der Aufsteiger schon vor der Sommerpause bereit.
- von Hand: `python -m tools.check_crests` (fehlende anzeigen),
  `python -m tools.check_crests --fetch [liga …] [--season 2026] [--force]`

Links auf Wikipedia-*Dateiseiten* (`…/wiki/File:X.svg`) werden über `Special:FilePath` aufgelöst.
Hat ein Frauen-/II-Team kein ladbares Wappen, wird das des Vereins übernommen (z.B. „Hertha BSC F“ ← „Hertha BSC“).
Fehlt trotzdem eines, zeigt das Anpfiff-Bild einen Platzhalter (Kürzel im Kreis); eigene Datei
`app/assets/crests/<teamId>.png` ablegen geht immer.
Neu geladene Wappen einfach mit committen, dann sind sie auch bei einer Neuinstallation da.

## Commands

User: `/hilfe` `/heute` `/live` `/upcoming` `/spieltag` `/spiel <verein>` `/verein <name>` `/tabelle` `/torjaeger`
`/abo <verein>` `/abos` `/abo_entfernen`
(Vereinsnamen mit Autocomplete; Aliase wie `bvb`, `effzeh`, `hsv`, `s04` funktionieren.)

Admin (IDs aus `DISCORD_ADMIN_USER_IDS` **oder** Server-Admins):
`/status` (Ticker-Zustand, Rechte-Check, nächstes Spiel, API-Football-Kontingent, Abos) · `/sync` · `/reload` ·
`/af_check` (API-Football-Key + Liga-IDs) · `/abo_center` · `/test_live` (alle Live-Posts mit Beispieldaten) ·
`/kanaele` (Spiel-/Konferenz-Channels jetzt anlegen) ·
`/test_anpfiff` `/test_tor` `/test_halbzeit` `/test_abpfiff` `/test_opener` `/test_konferenz` `/test_tabelle`
– die Tests posten mit echtem Layout in den Ticker-Channel und melden fehlende Rechte.

## Update auf v4 (Spiel-Channels, Pokal, Frauen)

1. **Bot-Recht:** Servereinstellungen → Rollen → Rolle des Bots → **Kanäle verwalten** an
   (zusätzlich wie bisher: Kanäle ansehen, Nachrichten senden, Links einbetten, Dateien anhängen,
   Nachrichtenverlauf lesen). Die Bot-Rolle muss in der Rollenliste über `@everyone` stehen.
2. `sudo systemctl stop football_bot`
3. Dateien drüberkopieren (`.env`, `venv`, `log/` bleiben), z.B. `cp -r app app.bak` vorher.
4. `.env` ergänzen (alles optional, Standardwerte siehe `.env.example`):
   ```
   LEAGUES=bl1,bl2,dfb,ffb1,dfbf
   MATCH_CHANNEL_LEAGUES=bl1,bl2
   MATCH_CATEGORY_NAMES=bl1:Bundesliga 1,bl2:Bundesliga 2
   CONFERENCE_CHANNEL_NAMES=dfb:dfb-pokal,ffb1:frauen-bundesliga,dfbf:frauen-bundesliga
   ```
   Dein bisheriger `DISCORD_TICKER_CHANNEL_ID` ist ab jetzt „Die Konferenz" (gern umbenennen).
5. `sudo systemctl start football_bot && sudo journalctl -u football_bot -f`
   Neue Tabelle `match_channels` legt der Bot selbst an.
6. Im Discord `/kanaele` (Admin) → legt Pokal-/Frauen-Konferenz und die Channels des nächsten
   Spieltags sofort an, statt auf das 24-h-Fenster zu warten. `/status` zeigt, ob das Recht passt.
7. Optional: Kategorien „Bundesliga 1/2" auf schreibgeschützt stellen (siehe oben).
8. Testlauf: `/test_spiel liga:1. Bundesliga` (dann 2. BL, Frauen, Pokal) spielt das letzte beendete Spiel
   komplett durch – Konferenz + temporärer Channel `🧪test-…` in der Liga-Kategorie. Danach
   `/test_aufraeumen` → alle Test-Nachrichten und Test-Channels sind wieder weg
   (nur bis zum nächsten Bot-Neustart, die Liste liegt im Speicher).

## Sprüche

`app/assets/sprueche.yaml` – über 1.300 Sprüche (30 Tage keine Wiederholung, Verlauf in `data/sprueche_verlauf.json`;
Konferenz und Spiel-Channel bekommen für dasselbe Ereignis denselben Spruch) für Tagesstart, Vorschau, Anpfiff, Tor, Ausgleich,
Elfmeter, Eigentor, späte Tore, Halbzeit, Abpfiff (Sieg/Remis/0:0/Torfestival), Pokal, VAR-Korrektur
und Willkommen. Einfach Zeilen ergänzen – der Bot lädt die Datei bei jeder Änderung selbst neu.
Platzhalter: `{team} {gegner} {heim} {gast} {sieger} {verlierer} {stand} {name}`.
`/reload` zeigt, wie viele Sprüche pro Kategorie geladen sind. Braucht `pip install -r requirements.txt` (PyYAML).

## Channels leeren

`/leeren ziel:alle Ticker-Channels bestaetigen:True` löscht **alle** Nachrichten in den Konferenz-
und Spiel-Channels (`nur_bot:True` = nur Bot-Nachrichten). `ziel:dieser Channel` nur im aktuellen.
Bot braucht dort **Nachrichten verwalten** + **Nachrichtenverlauf lesen**. Nachrichten älter als
14 Tage löscht Discord nur einzeln – dann dauert es länger. Bereits gemeldete Spiele werden danach
nicht erneut gepostet.

## Auto-Rolle für neue Mitglieder

`DISCORD_AUTO_ROLE_ID=<Rollen-ID>` (Rechtsklick auf die Rolle → „Rollen-ID kopieren").
Bot braucht **Rollen verwalten**, seine Rolle muss in der Liste **über** der Auto-Rolle stehen, und im
Developer-Portal → Bot → *Server Members Intent* muss an sein. Mit Regel-Bestätigung (Mitgliedschafts-
Screening) gibt es die Rolle erst nach dem Akzeptieren.

## Update auf v3

```bash
sudo systemctl stop football_bot
cd /home/zer0/football_bot_discord
# alten Stand sichern, dann den Inhalt des Archivs drüberkopieren (.env und venv bleiben)
cp -r app app.bak
# … Dateien kopieren …
source venv/bin/activate && pip install -r requirements.txt
sudo cp football_bot.service /etc/systemd/system/ && sudo systemctl daemon-reload
sudo systemctl start football_bot && sudo journalctl -u football_bot -f
```

- **Keine DB-Migration nötig** – das Schema ist kompatibel. Fehlende Tabellen und die Ligen
  `bl1`/`bl2` legt der Bot beim Start selbst an.
- `app/scheduler.py`, `app/live_poller.py`, `app/repositories/event_templates.py` und
  `app/config/message_templates.json` werden nicht mehr gebraucht und können gelöscht werden.
- `.env`: neue optionale Schlüssel siehe `.env.example`. `SEASON=0` = automatisch.
  `DISCORD_WELCOME_CHANNEL_ID` gesetzt ⇒ im Developer-Portal **Server Members Intent** aktivieren
  (sonst `=0` setzen).
- Bot-Rechte im Ticker-Channel: Kanal ansehen, Nachrichten senden, Links einbetten,
  Dateien anhängen, Nachrichtenverlauf lesen. `/status` prüft das.

## Neuinstallation

```bash
sudo apt install libcairo2 fonts-dejavu-core   # für die Wappen-Bilder
python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt
cp .env.example .env   # ausfüllen
mysql -u root -p -e "CREATE DATABASE football_bot CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
  CREATE USER 'football_bot'@'localhost' IDENTIFIED BY '…';
  GRANT ALL PRIVILEGES ON football_bot.* TO 'football_bot'@'localhost';"
python -m app.main
```

Bot einladen mit den Scopes `bot` **und** `applications.commands`.

## Tests

```bash
pip install pytest && python -m pytest tests
```
Simuliert einen ganzen Spieltag (Opener → Anpfiff → Tor ohne/mit Schütze → Halbzeit →
VAR-Korrektur → Abpfiff → Tabelle → Neustart ohne Duplikate) ohne DB und ohne Discord.

## Architektur

```
app/main.py            Start, Logging, Signale
app/discord_bot.py     Bot, Command-Sync (setup_hook), startet den Ticker
app/ticker.py          Engine: wann pollen, welche Events posten (Konferenz + Spiel-Channel)
app/channels.py        Kategorien/Spiel-Channels je Spieltag anlegen, umbenennen, aufräumen
app/matchdata.py       reines Parsing des OpenLigaDB-JSON (Spielstand, Tore, Seite, Halbzeit)
app/formatters.py      alle Embeds
app/publisher.py       Senden/Editieren + Rechte-Check
app/sync.py            API → DB (Season, Spieltag, Tabelle, Aliase)
app/openligadb_client.py  HTTP mit Retry
app/commands.py        Slash-Commands
app/abo.py             Vereins-Abos: /abo, /abos, /abo_center (Panel mit Auswahlmenüs)
app/notifier.py        Abo-DMs: Warteschlange, Drosselung, genau einmal je Meldung
app/live_formatters.py Embeds/Push-Zeilen für Karten, Wechsel, VAR, Aufstellung, Statistik, Vorbericht
app/lineup_card.py     Aufstellungs-Bild (Spielfeld mit Formationen)
app/apifootball/       client (HTTP + Kontingent) · parse (JSON → Daten) · mapping (Spiel-Zuordnung)
                       merge (OpenLigaDB + API-Football) · narrator (Ticker-Texte) · service (Abfrage-Plan)
                       demo (Beispielspiel für /test_live und Tests)
```

**Polling-Strategie:** Während Spielen fragt der Bot pro Liga+Spieltag nur
`/getlastchangedate/{liga}/{saison}/{spieltag}` ab (winzige Antwort). Nur wenn sich der
Zeitstempel ändert – spätestens alle 2 Minuten – wird der ganze Spieltag in **einem** Request
geladen. Außerhalb der Spielzeiten schläft der Bot bis kurz vor den nächsten Anstoß und
synchronisiert alle 12 h die Saison (Anstoßzeiten werden oft erst kurzfristig festgelegt).
