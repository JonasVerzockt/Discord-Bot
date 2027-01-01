# AAM Discord Bot

**Aktuelle Version:** `5.4.0` · Lizenz: AGPL-3.0-or-later

> ### 💖 Projekt unterstützen
> Der Bot und der Server, auf dem er läuft, werden **privat finanziert**. Wenn dir das Projekt gefällt und du die **Serverkosten** und Weiterentwicklung unterstützen möchtest, freue ich mich sehr über eine kleine Spende:
> **👉 [paypal.me/JonasBeier1998](https://paypal.me/JonasBeier1998)** – vielen Dank! 🐜

Modularer Discord-Bot für die **Ameisen an die Macht**-Community. Kombiniert mehrere eigenständige Funktionen in einem Bot:

- **Review-Bot** – erkennt Shopbewertungen in einem Discord-Kanal, parst sie automatisch mit Claude Haiku (KI) und schreibt sie strukturiert in ein Google Sheet
- **AntCheck-Bot** – überwacht die Verfügbarkeit von Ameisenarten bei Online-Shops via AntCheck API und benachrichtigt User per DM sobald eine gesuchte Art verfügbar ist; Preise werden in der jeweiligen Währung inklusive EUR-Umrechnungshinweis angezeigt
- **Preis-Tracking** – beobachtet Preise einzelner Produkte und informiert per DM sobald sich ein Preis ändert; interaktive Auswahl über Shop → Produkt → Bestätigen. Alternativ: **Arten-Beobachtung** für eine ganze Art oder Gattung shopübergreifend – benachrichtigt bei Preisänderungen (Neuerscheinungen werden still in die Beobachtung aufgenommen, aber nicht separat gemeldet – dafür gibt es `/notification`)
- **Rabattcode-Tracker** – sammelt automatisch Rabattcodes aus einem Discord-Kanal (KI-Extraktion via Claude Haiku), erkennt sie auch in geposteten **Bildern** (Screenshots, Flyer, Shop-Werbung) per Vision und stellt die aktuell gültigen Codes per `/codes` bereit
- **AI-Chat-Bot** – beantwortet Fragen im konfigurierten AI-Kanal auf @-Erwähnung mit **wählbarem Claude-Modell** (Haiku 5.5 / Sonnet 5.5 / Opus 5.5 / Fable 5.1 per Dropdown), inkl. Konversationsgedächtnis (per Discord-Reply), Tagesbudget-Kontrolle und Shop-Wissen aus dem AAM Google Sheet *(im AAM Discord aktuell nicht öffentlich verfügbar)*
- **iNat-Statistik** – zählt im iNat-Kanal gepostete iNaturalist-Ameisenbeobachtungen je Person (Beobachtungen und gefundene Arten, Jahr und gesamt). Nur eigene Beobachtungen mit per `/inat_verknuepfen` bestätigtem iNat-Konto zählen. Treppchen auf Abruf (`Statistik`) und monatlich.
- **Erfolge** – sammelbare Achievements (sichtbare + versteckte), abrufbar per `/achievements` mit Fortschritt und DM-Ping beim Freischalten – **ohne Rollen**, rein persönlich
- **Feedback-Board** *(optional, standardmäßig aus)* – öffentliches Ideen-/Bug-Board als eigener Webdienst im Bot-Prozess (aiohttp, **eigene DB**): jeder darf **anonym einreichen** und hochvoten (Moderations-Queue), der Owner bekommt bei jeder neuen Einreichung eine **private DM**

---

## Sicherheit: Server-Bindung (Guild-Lock)

> **Diese Bot-Instanz arbeitet ausschließlich auf einem einzigen, fest eingebauten Discord-Server:**
> **`375031723601297409`** (*Ameisen an die Macht*).

Wird der Bot-Account auf einen **fremden** Server eingeladen, funktioniert dort **kein einziger Befehl** und der Bot **verlässt den Server automatisch wieder**. Die Durchsetzung erfolgt mehrschichtig in [`main.py`](main.py):

- **`ALLOWED_GUILD_ID`** – prominente Konstante ganz oben in `main.py` (überschreibbar per Umgebungsvariable `ALLOWED_GUILD_ID`).
- **`on_guild_join`** – bei Einladung auf einen fremden Server verlässt der Bot ihn sofort (mit Log-Warnung).
- **`on_ready`** – beim Start wird jeder bereits beigetretene fremde Server verlassen.
- **Globaler Befehls-Check** (`_guild_lock_check`) – blockt als zusätzliche Sicherheitsebene jeden Befehl außerhalb des gebundenen Servers.

**Warum?** Der Quellcode steht unter der **AGPLv3** – jede und jeder darf den Bot forken und selbst betreiben. Das bedeutet aber ausdrücklich: **mit eigenem Bot-Token und eigener Instanz**. Dieser konkrete Bot-*Account* soll nur für den einen offiziellen Server laufen und nicht versehentlich (oder absichtlich) auf fremden Servern Daten sammeln oder antworten.

**Eigene Instanz betreiben?** Einfach in `main.py` die `ALLOWED_GUILD_ID` auf die eigene Server-ID setzen (oder `ALLOWED_GUILD_ID` als Umgebungsvariable definieren) und einen **eigenen** Bot-Token verwenden.

---

## Inhaltsverzeichnis

1. [Sicherheit: Server-Bindung (Guild-Lock)](#sicherheit-server-bindung-guild-lock)
2. [Voraussetzungen](#voraussetzungen)
3. [Installation](#installation)
4. [Konfiguration](#konfiguration)
5. [Erster Start & Server-Einrichtung](#erster-start--server-einrichtung)
6. [Betrieb als systemd-Dienst](#betrieb-als-systemd-dienst)
7. [Review-Bot](#review-bot)
8. [AntCheck-Bot](#antcheck-bot)
9. [Preis-Tracking](#preis-tracking)
10. [Wochen-Digest](#wochen-digest)
11. [Rabattcode-Tracker](#rabattcode-tracker)
12. [AI-Chat-Bot](#ai-chat-bot)
13. [iNat-Statistik](#inat-statistik)
14. [Erfolge](#erfolge)
15. [Feedback-Board](#feedback-board)
16. [Slash Commands](#slash-commands)
17. [Hintergrundaufgaben](#hintergrundaufgaben)
18. [Grabber](#grabber)
19. [Datenbank](#datenbank)
20. [Projektstruktur](#projektstruktur)
    - [Tests](#tests)
21. [Lokalisierung](#lokalisierung)
22. [Halter-Karte](#halter-karte)
23. [Credits & Danksagung](#credits--danksagung)

---

## Voraussetzungen

- Python 3.13 (getestet mit 3.13; die festen Paketversionen in `requirements.txt` brauchen mindestens 3.12)
- Discord-Bot-Token ([discord.com/developers](https://discord.com/developers/applications)) mit aktivierten Intents: **Message Content**, **Server Members**, **Reactions**
- Google Service Account JSON für Sheets-Zugriff (`service_account.json`)
- Anthropic API Key für Claude Haiku (KI-Parser)
- AntCheck API Key (für den Grabber)

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Installation

```bash
git clone https://github.com/JonasVerzockt/Discord-Bot
cd Discord-Bot
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

> **Wichtig:** Der Bot nutzt `py-cord` für Slash Commands. `discord.py` und `py-cord` sind **nicht** kompatibel – nur eines darf installiert sein:
> ```bash
> pip uninstall discord.py -y
> pip install "py-cord>=2.4.0"
> ```

### Abhängigkeiten (`requirements.txt`)

| Paket | Zweck |
|-------|-------|
| `py-cord>=2.4.0` | Discord (Slash Commands, ApplicationContext) |
| `anthropic>=0.25.0` | Claude Haiku KI-Parser |
| `gspread>=6.0.0` | Google Sheets |
| `google-auth>=2.0.0` | Google Auth |
| `requests>=2.31.0` | HTTP (Grabber + Währungs-APIs) |
| `rapidfuzz>=3.0.0` | Fuzzy Shop-Matching |
| `psutil>=5.9.0` | System-Stats (`/system`) |
| `python-dotenv>=1.0.0` | `.env`-Dateien |
| `Babel>=2.8.0` | Lokalisierte Ländernamen (CLDR) |
| `PyNaCl>=1.5.0` | Voice-Verschlüsselung (unterdrückt discord-Warning) |
| `davey` | Voice-Receive (unterdrückt discord-Warning) |
| `matplotlib>=3.7.0` | Ranking-Bild (iNat-Treppchen, lokal gerendert) |

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Konfiguration

Kopiere `.env.example` nach `.env` und fülle alle Pflichtfelder aus:

```env
# ─────────────────────────────────────────────────────────────
# ─────────────────────────────────────────────────────────────

# ── Discord ───────────────────────────────────────────────────
# Bot-Token aus discord.com/developers/applications
DISCORD_TOKEN=dein_token_hier

# ID des Kanals in dem Shopbewertungen gepostet werden
REVIEW_CHANNEL_ID=123456789012345678

# ── Sicherheit: Guild-Lock ────────────────────────────────────
# Der Bot arbeitet AUSSCHLIESSLICH auf diesem einen Server; fremde Server
# werden automatisch verlassen und Befehle dort blockiert (siehe main.py).
# Standard ist die offizielle AAM-Server-ID. Für eine EIGENE Instanz auf die
# eigene Server-ID setzen (und einen eigenen Bot-Token verwenden!).
# ALLOWED_GUILD_ID=375031723601297409

# ── Anthropic (KI-Parser) ─────────────────────────────────────
# Von https://console.anthropic.com → API Keys
ANTHROPIC_API_KEY=sk-ant-...
# Modell für die KI-Extraktion der Reviews (Standard: claude-haiku-5-5)
# REVIEW_PARSER_MODEL=claude-haiku-5-5
# Wartezeit in Sekunden, bevor eine Review verarbeitet wird – damit geteilte
# Nachrichten desselben Users zusammengeführt werden (Standard: 8)
# ACCUMULATION_DELAY=8

# ── Google Sheets ─────────────────────────────────────────────
# Die ID aus der Sheets-URL:
# https://docs.google.com/spreadsheets/d/<HIER>/edit
GOOGLE_SPREADSHEET_ID=deine_spreadsheet_id_hier

# ── Datenordner ───────────────────────────────────────────────
# Zentraler Ordner für ALLE Laufzeitdaten (DBs, shops_data.json, price_history.db,
# shop_mapping.csv, ant_species.json). Standard: <Projektordner>/data
# Vorhandene Dateien im alten Root-Layout werden beim Start automatisch hierher
# migriert. DATA_DIR=. behält das alte Layout (alles im Projektordner).
# DATA_DIR=/pfad/zum/bot/data

# Ordner für die Bot-Logdateien (bot_log_YYYYMMDD.log). Standard: <Projektordner>/logs
# Bestehende Logs im Root werden beim Start automatisch hierher verschoben.
# Auf /var/log nur zeigen lassen, wenn der Bot-User dort schreiben darf.
# Schlüssel, Tokens, Passwörter, Sitzungs-IDs und Cookies werden in jeder Logzeile geschwärzt
# (Authorization- und Cookie-Header immer komplett, egal welches Schema).
# Danach werden Zeilen über 20.000 Zeichen (Tracebacks: 100.000) in der Mitte gekürzt (Anfang und Ende bleiben).
# LOG_DIR=/opt/discord-bot/logs

# ── AntCheck / Shop-Daten ─────────────────────────────────────
# Nur setzen, wenn shops_data.json/price_history.db woanders liegen sollen als in
# DATA_DIR. Standard: = DATA_DIR
# DATA_DIRECTORY=/pfad/zum/bot/data
# Datenbank-Datei des Bots (Standard: DATA_DIR/antcheckbot.db)
# DB_FILE=/pfad/zum/bot/data/antcheckbot.db

# Optionaler direkter Pfad zur shops_data.json
# Standard: DATA_DIRECTORY/shops_data.json
# SHOPS_DATA_FILE=/pfad/zum/bot/shops_data.json

# Ameisen-Artenliste (AntCat) für Namensprüfung/Kanonisierung – optional.
# Erzeugen mit:  python3 tools/build_ant_species.py  (schreibt data/ant_species.json)
# Fehlt die Datei, ist die Namensprüfung inaktiv (Eingaben werden unverändert
# akzeptiert). Nur setzen, wenn die Datei woanders liegt als data/ant_species.json:
# SPECIES_CATALOG_FILE=/pfad/zum/bot/data/ant_species.json

# AntCheck API Key (Pflicht fuer den Grabber)
ANTCHECK_API_KEY=dein_api_key_hier

# AntCheck API Basis-URL
ANTCHECK_API_URL=https://antcheck.info

# SSL-Zertifikat pruefen (auf false setzen bei self-signed cert)
ANTCHECK_VERIFY_SSL=false

# Wie viele Versuche bei API-Fehlern (Standard: 3)
# ANTCHECK_RETRIES=3
# Timeout pro API-Anfrage in Sekunden (Grabber, Standard: 30)
# ANTCHECK_TIMEOUT=30
# Wartezeit zwischen Wiederholungen in Sekunden (Grabber, Standard: 5)
# ANTCHECK_RETRY_DELAY=5
# Max. Laufzeit in Sekunden für den manuellen Grabber-Abruf per /wartung (Standard: 600)
# GRABBER_TIMEOUT=600

# ── Datenbank-Backup (täglich 03:30, utils/backup.py) ──────────────────
# false = keine Backups
# BACKUP_ENABLED=true
# Zielordner (Standard: <DATA_DIRECTORY>/backups)
# BACKUP_DIR=data/backups
# Aufbewahrung in Tagen (1–7, mehr ist nicht möglich)
# BACKUP_KEEP_DAYS=7
# so viel muss NACH dem Backup frei bleiben, sonst wird übersprungen
# BACKUP_MIN_FREE_GB=2

# ── Auto-Deploy (update.py, liest diese Werte aus der .env) ─────────────
# Vorabprüfung vor dem Neustart (bei Fehler: Rollback, kein Neustart)
# UPDATE_PREFLIGHT=true
# DM an BOARD_OWNER_ID, wenn ein Update abgelehnt wurde
# UPDATE_NOTIFY_DM=true

# ── KI-Chat-Bot ───────────────────────────────────────────────
# Kanal-ID in dem der Bot auf @-Erwaehnung reagiert.
AI_CHAT_CHANNEL_IDS=123456789012345678

# Standard-/Vorauswahl-Modell für den KI-Chat (Standard: claude-haiku-5-5).
# Bei @Bot erscheint ein Dropdown mit 4 Modellen (billig->teuer):
#   claude-haiku-5-5 (Sehr günstig) · claude-sonnet-5-5 (Günstig) ·
#   claude-opus-5-5 (Teuer) · claude-fable-5-1 (Sehr teuer)
# Dieses Modell ist im Dropdown vorausgewählt und wird nach 60 s ohne Auswahl genutzt.
# AI_CHAT_MODEL=claude-haiku-5-5
# Im Dropdown mit 👍 als Empfehlung markiertes Modell (unabhängig von der Vorauswahl).
# Leer lassen = keine Empfehlung anzeigen.
# AI_CHAT_RECOMMENDED_MODEL=claude-sonnet-5-5
# Modell für die Stufe-2-Shop-Relevanz-Klassifikation (Standard: claude-haiku-5-5)
# AI_CHAT_CLASSIFY_MODEL=claude-haiku-5-5

# Tages-Budgets in USD (Reset taeglich 00:00 UTC)
AI_CHAT_DAILY_BUDGET_USD=0.50
AI_CHAT_USER_DAILY_BUDGET_USD=0.10
# Globales Monatsbudget in USD (alle zusammen, Reset am 1. um 00:00 UTC), 0 = aus
AI_CHAT_MONTHLY_BUDGET_USD=0
# Globales Jahresbudget in USD (Reset 1. Januar 00:00 UTC), 0 = aus
AI_CHAT_YEARLY_BUDGET_USD=250

# Limits pro Anfrage
# AI_CHAT_MAX_INPUT_CHARS=1500
# AI_CHAT_MAX_OUTPUT_TOKENS=800
# Anteil der max. Output-Tokens für die Budget-VORAB-Schätzung (0.5 = realistisch,
# 1.0 = immer Maximum/sehr konservativ). Ist-Kosten werden danach exakt abgerechnet.
# AI_CHAT_BUDGET_OUTPUT_RATIO=0.5
# Prompt-Caching (5-Min) für System+Shop-Präfix – nur bei Reply-Fortsetzungen
# (aktive Gespräche); spart Tokens bei Mehr-Turn-Chats. false = ganz aus.
# AI_CHAT_PROMPT_CACHE=true
# AI_CHAT_MAX_HISTORY_TURNS=10
# AI_CHAT_CONVERSATION_TTL_HOURS=24
# true = KI-Befehle in /help anzeigen und KI öffentlich zugänglich
AI_CHAT_PUBLIC=false

# ── Command-Log (Moderation) ──────────────────────────────────
# Kanal-ID für das gebündelte Befehls-Nutzungsprotokoll (leer/0 = kein
# Kanal-Post; das DB-Log läuft trotzdem).
# MOD_LOG_CHANNEL_ID=123456789012345678
# Aufbewahrung der Log-Zeilen in der DB in Tagen (Standard: 365)
# COMMAND_LOG_RETENTION_DAYS=365

# ── Schlagwort-Alerts für den Angebote-Kanal (/offer_alert) ───
# Überwachter Angebote-Kanal (leer/0 = Feature inaktiv).
# OFFER_CHANNEL_ID=543512785171251201
# Prüf-Puffer: Angebote jünger als so viele Minuten werden NICHT gemeldet (Team-Review).
# OFFER_ALERT_DELAY_MIN=60
# Rückblick beim einmaligen Backfill nach dem Hinterlegen eines Schlagworts (Tage).
# OFFER_BACKFILL_DAYS=90
# Custom-Emote-ID, mit der „verkauft" markiert wird (Text/Reaktion).
# OFFER_SOLD_EMOTE_ID=577904916006174741
# Nachtruhe (Berlin): in [START, END) gepostete Angebote werden erst nach Fenster-Ende
# gemeldet. Standard 23–9 Uhr; START==END schaltet die Nachtruhe aus.
# OFFER_QUIET_START_HOUR=23
# OFFER_QUIET_END_HOUR=9

# ── Rabattcode-Tracker ────────────────────────────────────────
# Kanäle, in denen Rabattcodes gepostet werden (leer/0 = Feature inaktiv).
DISCOUNT_CHANNEL_ID=123456789012345678
# Optional ein ZWEITER Kanal, der ebenfalls nach Rabattcodes gelesen wird:
# DISCOUNT_CHANNEL_ID_2=234567890123456789
# Alternativ beliebig viele Kanäle kommagetrennt (wird mit den beiden oben
# zusammengeführt und dedupliziert):
# DISCOUNT_CHANNEL_IDS=123456789012345678,234567890123456789
# Modell für die Code-Extraktion (Standard: claude-haiku-5-5)
# DISCOUNT_PARSER_MODEL=claude-haiku-5-5
# Bild-Analyse: gepostete Screenshots/Flyer per Vision auf Codes prüfen
# (Standard: true). Nur Datei-Anhänge, keine verlinkten Bilder.
# DISCOUNT_VISION_ENABLED=true
# Max. Anzahl Bilder pro Nachricht an die Vision-API (Standard: 4)
# DISCOUNT_VISION_MAX_IMAGES=4
# Max. Bildgröße in Bytes; größere werden übersprungen (Standard: 4000000 = 4 MB)
# DISCOUNT_VISION_MAX_BYTES=4000000

# ── Feedback-Board (öffentliches Ideen-/Bug-Board, eigener Webdienst) ──────────
# Standardmäßig AUS. Erst aktivieren, wenn eingerichtet (Reverse-Proxy/HTTPS davor).
# BOARD_ENABLED=false
# Nur lokal binden – Caddy/nginx macht HTTPS und die öffentliche Domain:
# BOARD_BIND=127.0.0.1
# BOARD_PORT=8080
# Adressen des eigenen Reverse-Proxys: nur von dort wird X-Forwarded-For als Client-IP
# übernommen (Rate-Limits). Direkte Zugriffe nutzen immer die echte Verbindungs-IP.
# BOARD_TRUSTED_PROXIES=127.0.0.1,::1
# Öffentliche URL (für Links/DM-Hinweis) – darf zunächst LEER bleiben:
# BOARD_PUBLIC_URL=
# Discord-Einladungslink für den Kasten „Mitmachen“ auf der Karte (leer = kein Button):
# DISCORD_INVITE_URL=https://discord.gg/xxxxxxx
# Deine Discord-User-ID: Owner-DMs (Einreichungen, Alarme) UND Admin-Login im Board.
# Der Admin-Login läuft über „Login mit Discord“ (BOARD_OAUTH_* und MAP_GUILD_ID nötig),
# ein Token gibt es nicht mehr.
# BOARD_OWNER_ID=
# Optional weitere Discord-IDs mit Admin-Rechten im Board, kommagetrennt:
# BOARD_ADMIN_IDS=
# Eigene DB-Datei fürs Board (getrennt von der Haupt-Bot-DB):
# BOARD_DB_FILE=/opt/discord-bot/board.db
# KI-Chat als Fenster auf dem Board (nur eingeloggte AAM-Mitglieder, gleiches Budget wie Discord):
# BOARD_AI_CHAT=true
# BOARD_AI_CHAT_PER_MIN=5
# BOARD_AI_CHAT_PER_HOUR=40
# PFLICHT bei BOARD_ENABLED=true: geheimer Schlüssel für alle Board-Signaturen (IP-Hashes,
# Admin-/Mitglieder-Cookies, CSRF, Captcha). Mindestens 16 Zeichen – mit Platzhalter oder zu kurzem
# Wert startet das Board NICHT. Erzeugen: python3 -c "import secrets; print(secrets.token_hex(32))"
# BOARD_HASH_SALT=ein-langes-zufaelliges-salt

# ── Halter-Karte (Map-Feature) ────────────────────────────────────────────────
# Standardmäßig AUS. DACH-Karte + International als Liste.
# MAP_ENABLED=false
# Guild-ID für Mitgliedschaftsprüfung (Login) + Auto-Löschung bei Austritt:
# MAP_GUILD_ID=123456789012345678
# fester Pin-Versatz (±, je Person fest, mit geheimem Schlüssel data/geo_fuzz.key)
# MAP_JITTER_METERS=3000
# max. Zoom (Stadt/Umland, keine Straßenebene)
# MAP_MAX_ZOOM=10
# Jahres-Bestätigung: erinnern
# MAP_REMIND_MONTHS=12
# löschen bei Nicht-Reaktion (voller Zweit-Zyklus)
# MAP_DELETE_MONTHS=24
# Bot lädt/konvertiert Geodaten selbst (Leaflet + GeoJSON/CSV)
# MAP_GEODATA_AUTO=false
# Intervall der Selbst-Aktualisierung
# MAP_GEODATA_REFRESH_DAYS=30
# Discord-OAuth2 ("Login mit Discord", nur Scope identify) – Secrets NICHT committen:
# BOARD_OAUTH_CLIENT_ID=
# BOARD_OAUTH_CLIENT_SECRET=
# BOARD_OAUTH_REDIRECT_URI=https://board.jonasants.de:4443/map/callback

# ── Python ────────────────────────────────────────────────────
# Ausgabe sofort flushen (empfohlen für Logs in Docker/systemd)
PYTHONUNBUFFERED=1

# ── Schwarmflug-Radar ─────────────────────────────────────────────────────────
# Kanal mit den Schwarmflug-Meldungen (wird gelesen, nicht beschrieben außer ✅). Leer/0 = aus.
# SWARM_CHANNEL_ID=
# KI-Modell nur für Meldungen ohne erkennbare Art (Standard: wie REVIEW_PARSER_MODEL)
# SWARM_PARSER_MODEL=
# Orte, die nicht in der PLZ-Liste stehen, über OpenStreetMap Nominatim auflösen (1 Anfrage/s, gecacht)
# SWARM_OSM_GEOCODING=true
# Wetter zur Flugzeit stündlich nachtragen (Open-Meteo, gerundete Koordinate + Datum, Daten CC BY 4.0)
# SWARM_WEATHER=true
# Schwarmflug-Prognose (März bis Oktober, Open-Meteo) und Post im Schwarmflug-Kanal bei sehr guten Chancen
# SWARM_FORECAST=true
# SWARM_FORECAST_POST=true
# Höchstens so viele Open-Meteo-Aufrufe am Tag für alles zusammen (freie API: unter 10.000)
# SWARM_OM_DAILY=8500

# ── Jahresrückblick ───────────────────────────────────────────────────────────
# Kanal für den Community-Rückblick am 31.12. um 23:00 (Berliner Zeit). Leer/0 = kein Post.
# YEAR_REVIEW_CHANNEL_ID=
# KI-Chat-Werkzeuge (Arten, Shops, Schwarmflug, Termine, Markt abfragen) und max. Runden pro Frage:
# AI_CHAT_TOOLS=true
# AI_CHAT_TOOL_ROUNDS=3
```

**Eigene `.env` an die Vorlage angleichen:** `python3 tools/env_sync.py` schreibt eine `.env.new` mit Aufbau, Abschnitten und Kommentaren aus `.env.example` und **deinen Werten** aus der `.env` (zeichengenau). Was bei dir gesetzt ist, steht **aktiv** in der neuen Datei – auch wenn es in der Vorlage nur auskommentiert ist. Nicht gesetzte Variablen bleiben auskommentiert, unbekannte landen in einem Prüf-Abschnitt am Ende; das Skript prüft, dass sich die wirksame Konfiguration nicht ändert, und gibt **nur Variablennamen, nie Werte** aus. Passt alles: `python3 tools/env_sync.py --write` (legt vorher `.env.bak-<Zeit>` an), dann den Bot neu starten.

> **Keine Kommentare hinter Werten:** Der Dienst liest die `.env` über systemd (`EnvironmentFile=`). Kommentare gehören in eine **eigene Zeile** davor – `env_sync.py` warnt bei verdächtigen Werten.

Alle auskommentierten Variablen haben sinnvolle Defaults und müssen nur gesetzt werden, wenn sie angepasst werden sollen. Der obige Block entspricht `.env.example` und enthält alle unterstützten Variablen. Ausnahmen: `REPO_DIR`, `BRANCH`, `VENV`, `SERVICE`, `UPDATE_PREFLIGHT` und `UPDATE_NOTIFY_DM` liest nur `update.py` (aus der Umgebung oder der `.env`); die ersten vier werden in `aam-bot-update.service` gesetzt.

Lege außerdem die Google Service Account Datei als `service_account.json` im Projektordner ab (wird in `.gitignore` ignoriert).

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Erster Start & Server-Einrichtung

```bash
# 1. Shopdaten initial laden (einmalig, danach per Cron-Job)
python grabber.py

# 2. Bot starten
python main.py
```

Auf jedem Discord-Server muss einmalig `/startup` ausgeführt werden (Admin):

```
/startup  language: de  channel: #bot-commands
```

Damit wird der Bot-Kanal festgelegt und die Serversprache gesetzt. Ohne `/startup` funktionieren alle Befehle, aber in jedem Kanal. Ist ein Bot-Kanal gesetzt und ein Befehl wird woanders genutzt, wird er für normale Mitglieder mit einem (nur für sie sichtbaren) Hinweis abgelehnt; Mitglieder mit **Nachrichten-verwalten/Admin**-Recht bekommen stattdessen eine ephemere **Ja/Nein-Rückfrage** und können den Befehl bei Bestätigung trotzdem dort ausführen (Ausgabe dann normal/öffentlich).

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Betrieb als systemd-Dienst

Für den Dauerbetrieb liegen drei systemd-Unit-Vorlagen im Repo:

| Datei | Zweck |
|-------|-------|
| `aam-bot.service` | Startet den Bot (`main.py`) als Dienst, lädt `.env` und startet bei Absturz automatisch neu. |
| `aam-bot-update.service` | Oneshot-Auto-Deploy – führt `update.py` aus (siehe unten). |
| `aam-bot-update.timer` | Löst `aam-bot-update.service` alle 5 Minuten aus (`OnUnitActiveSec=5min`). |

**`update.py`** prüft `origin/main` auf neue Commits, zieht sie per Fast-Forward, installiert bei geänderter `requirements.txt` die Abhängigkeiten im venv nach und startet den `aam-bot`-Dienst neu. Gibt es nichts Neues, passiert nichts; **uncommittete lokale Änderungen brechen den Deploy ab** (werden nie überschrieben).

**Sicherheitsnetz:** Vor dem Neustart läuft eine **Vorabprüfung** (`tests/deploy_check.py`: alles kompilierbar, alle Cogs laden, Web-Oberfläche + Templates, Sprachdateien, Prognose-Regionen gegen die echten Umrisse (falls vorhanden, inkl. Enklaven wie Wien/Berlin/Bremen) – offline, ohne die echten Daten anzufassen, ca. 3 s). Schlägt sie oder die Paket-Installation fehl, wird **auf den vorherigen Commit zurückgesetzt** (inkl. der vorherigen Paketversionen) und **nicht neu gestartet** – der Bot läuft mit dem alten Stand weiter. Der abgelehnte Commit wird in `.git/aam_update_rejected` gemerkt und nicht alle 5 Minuten neu versucht; erst ein neuer Commit auf `main` löst den nächsten Versuch aus. Optional kommt eine **DM an den Owner** (`BOARD_OWNER_ID`, gesendet mit `DISCORD_TOKEN` aus der `.env`) – bei Ablehnung, bei fehlgeschlagenem Neustart oder Rollback sowie einmal je Commit, wenn uncommittete Änderungen oder ein nicht möglicher Fast-Forward den Deploy blockieren (`.git/aam_update_notified`).

Überschreibbar per Umgebungsvariable: `REPO_DIR`, `BRANCH`, `SERVICE`, `VENV` (Defaults: `/opt/discord-bot`, `main`, `aam-bot`, `<REPO_DIR>/.venv`), `UPDATE_PREFLIGHT` (Vorabprüfung, Default `true`), `UPDATE_NOTIFY_DM` (DM bei Problemen, Default `true`).

Installation (einmalig, als root):

```bash
sudo cp aam-bot.service aam-bot-update.service aam-bot-update.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now aam-bot.service        # Bot starten + Autostart beim Boot
sudo systemctl enable --now aam-bot-update.timer   # Auto-Deploy alle 5 Minuten
```

Damit der Update-Dienst den Bot neu starten darf, braucht der Service-User (`aam`) eine passwortlose sudo-Regel (eng auf genau diesen Befehl als `root` begrenzt):

```
# /etc/sudoers.d/aam-bot-restart
aam ALL=(root) NOPASSWD: /usr/bin/systemctl restart aam-bot
```

Nach jeder Änderung an einer `.service`- oder `.timer`-Datei einmal `sudo systemctl daemon-reload` ausführen. **Wichtig:** Der Auto-Deploy (`git pull`) aktualisiert die Unit-Vorlagen nur im Projektordner – die aktiv geladenen Kopien in `/etc/systemd/system/` müssen bei Änderungen erneut per `sudo cp … /etc/systemd/system/` + `daemon-reload` übernommen werden. Logs: `journalctl -u aam-bot -f` (Bot) bzw. `journalctl -u aam-bot-update -n 20` (letzter Deploy).

> Hinweis: Der Auto-Deploy zieht aus `main`; die Entwicklung läuft auf `beta` und wird erst durch Merge nach `main` produktiv ausgerollt.

### Dienst härten (optional, empfohlen)

Unter `deploy/` liegen fertige systemd-Drop-ins und die sudoers-Regel. Ein Drop-in ergänzt die bestehende Unit, ohne sie zu ersetzen.

| Datei | Wirkung |
|---|---|
| `deploy/systemd/aam-bot.service.d/10-hardening.conf` | Bot darf nur in `data/` und `logs/` schreiben (der Code inklusive `static/` ist schreibgeschützt; heruntergeladene Kartendateien liegen in `data/static_gen/`, und nur diese Dateien werden von dort ausgeliefert – Code wie `map.js` immer aus `static/`), keine Rechte erweitern, keine Kernel-/Systemeinstellungen ändern, nur Netzwerk über IPv4/IPv6/Unix-Sockets. |
| `deploy/systemd/aam-bot-update.service.d/10-hardening.conf` | Leichte Härtung für den Auto-Deploy (braucht weiter `sudo` und Schreibrechte im Projektordner). |
| `deploy/sudoers.d/aam-bot-restart` | Die sudo-Regel von oben als Datei. |

Annahme: Der Bot liegt unter `/opt/discord-bot` und `DATA_DIR`/`LOG_DIR` sind nicht verlegt. Sonst `ReadWritePaths=` in der Bot-Datei anpassen.

Installieren (im Projektordner):

```bash
sudo install -D -m 0644 deploy/systemd/aam-bot.service.d/10-hardening.conf /etc/systemd/system/aam-bot.service.d/10-hardening.conf
```

```bash
sudo install -D -m 0644 deploy/systemd/aam-bot-update.service.d/10-hardening.conf /etc/systemd/system/aam-bot-update.service.d/10-hardening.conf
```

```bash
sudo visudo -c -f deploy/sudoers.d/aam-bot-restart && sudo install -m 0440 -o root -g root deploy/sudoers.d/aam-bot-restart /etc/sudoers.d/aam-bot-restart
```

```bash
sudo systemctl daemon-reload && sudo systemctl restart aam-bot
```

Prüfen:

```bash
systemctl status aam-bot --no-pager
```

```bash
systemd-analyze security aam-bot
```

Startet der Bot danach nicht oder fehlen Schreibrechte (`Read-only file system` im Log `journalctl -u aam-bot -n 50`), Härtung wieder entfernen:

```bash
sudo rm /etc/systemd/system/aam-bot.service.d/10-hardening.conf && sudo systemctl daemon-reload && sudo systemctl restart aam-bot
```

### Lockfile (`requirements.lock`)

`requirements.lock` enthält alle Pakete inklusive Unterabhängigkeiten mit festen Versionen und SHA-256-Hashes. `update.py` installiert damit (`pip install --require-hashes`), sodass nur exakt die geprüften Dateien installiert werden. Passt die Lockdatei nicht zur `requirements.txt`, **bricht `update.py` den Deploy ab** (Rollback auf den alten Stand, PN an dich; lassen sich dabei die alten Pakete nicht wiederherstellen, steht das ausdrücklich in der PN). Kommt eine PN nicht an, wird sie beim nächsten Lauf nachgeholt (`.git/aam_update_pending_dm`). Scheitert sogar der Rollback (`git reset`), sperrt `update.py` den Auto-Deploy, bis du `.git/aam_update_alert` nach dem Aufräumen löschst und installiert nie ohne Hashes. Damit Dependabot-Updates trotzdem durchlaufen, erzeugt der Workflow [`.github/workflows/lock-refresh.yml`](.github/workflows/lock-refresh.yml) bei jedem Dependabot-Pull-Request, der `requirements.txt` ändert, die `requirements.lock` neu (pip-tools 7.7.0, gleiche Optionen wie unten) und committet sie in denselben Pull Request. Der Workflow läuft nur für Pull Requests, die Dependabot in diesem Repo angelegt hat, und ist in zwei Jobs getrennt: `compile` hat nur Leserechte, erzeugt das Lockfile (dabei können Paketquellen Code ausführen) und prüft es mit `tests/lock_check.py`; `push` hat Schreibrechte, führt keinen Python-Code und nichts aus dem Repo aus, entpackt das Lockfile mit Größenlimit, lehnt Steuerzeichen und Nicht-ASCII ab, prüft das Zeilenformat nur mit Shell-Befehlen (Paketname beginnt mit Buchstabe oder Ziffer, kein `-` im Marker) und pusht es; jede abgelehnte Prüfung nennt den Grund im Log. Beide checken den festen Commit ohne gespeichertes Token aus (`persist-credentials: false`). Hinweis von GitHub: Nach einem Push mit dem `GITHUB_TOKEN` starten die Tests des Pull Requests erst nach Freigabe auf der Pull-Request-Seite (**„Approve and run“**) – vor dem Merge freigeben und grün abwarten. `update.py` prüft außerdem, dass jede Zeile in `requirements.txt` fest gepinnt ist (auch mit Extras wie `paket[x]==1.0`) und jede Lockfile-Zeile genau `name==version` (ohne `*`) mit mindestens einem `--hash=sha256:…` ist – Optionen wie `--index-url` oder `--global-option`, URLs (`name @ https://…`) und fehlende Hashes werden abgelehnt (dieselbe Prüfung in `tests/lock_check.py`). Einfache Umgebungsmarker nach `;` (z. B. `; sys_platform == "win32"`) sind erlaubt, solange sie nur die üblichen Marker-Namen (`python_version`, `sys_platform`, `os_name` …), Vergleichszeichen, Klammern und einfache Werte in Anführungszeichen enthalten; alles andere (z. B. versteckte Optionen) wird abgelehnt. Ist eine der beiden Dateien nicht lesbar, bricht der Deploy ebenfalls ab. Die CI zeigt bei einer unpassenden Lockdatei weiter einen gelben Hinweis.

Lockdatei neu erzeugen (mit [pip-tools](https://github.com/jazzband/pip-tools)):

```bash
pip install pip-tools && pip-compile --generate-hashes --allow-unsafe --strip-extras --no-emit-index-url -o requirements.lock requirements.txt
```

```bash
python tests/lock_check.py
```

### Cronjobs (Grabber & Artenliste)

Zwei wiederkehrende Aufgaben laufen per Cron – **in der Crontab des Bot-Users** (`sudo -u aam crontab -e`), damit die erzeugten Dateien dem Bot-User gehören:

```cron
# Shop-Daten stündlich aktualisieren (schreibt shops_data.json + price_history.db nach data/)
0  * * * *  cd /opt/discord-bot && .venv/bin/python grabber.py                 >> /var/log/antcheck/grabber.log 2>&1
# Ameisen-Artenliste (AntCat) monatlich neu bauen (schreibt data/ant_species.json)
30 4 1 * *  cd /opt/discord-bot && .venv/bin/python tools/build_ant_species.py >> /var/log/antcheck/species_build.log 2>&1
```

Hinweise:

- **Parallel-Schutz:** Der Grabber hält während des Laufs eine Lock-Datei (`data/grabber.lock`, `flock`). Startet ein zweiter Lauf (z. B. Cron, während per `/wartung aktion:AntCheck-Daten jetzt abrufen` manuell abgerufen wird), beendet er sich sofort mit Exit-Code `75` und ändert nichts.
- **Als `aam` einrichten**, nicht als root – sonst gehören `shops_data.json`/`price_history.db`/`data/*` root und der Bot (User `aam`) kann sie nicht mehr schreiben.
- Das `cd /opt/discord-bot` sorgt dafür, dass der Grabber die `.env` findet (`DATA_DIRECTORY`, API-Key). `build_ant_species.py` braucht keinen API-Key (AntCat REST `/v1` ist offen zugänglich; ein identifizierender User-Agent wird als Etikette gesetzt, ist aber technisch nicht nötig).
- Monatlich reicht für die Artenliste (die Ameisentaxonomie ändert sich langsam); der stündliche Grabber übernimmt die frische Liste beim nächsten Lauf automatisch (`canonical_species`).

### Logging & Logrotate

Der Bot schreibt seine Logs nach **`LOG_DIR`** (Standard `logs/` im Projektordner, per `.env` verlegbar – z. B. `LOG_DIR=/var/log/antcheck`). Bestehende Logs im Projekt-Root werden beim Start automatisch dorthin verschoben. Legt man alles nach `/var/log/antcheck`, muss der Ordner dem Bot-User gehören:

```bash
sudo mkdir -p /var/log/antcheck
sudo chown aam:aam /var/log/antcheck
```

Rotation über logrotate – `/etc/logrotate.d/antcheck`:

```
/var/log/antcheck/*.log {
    weekly
    rotate 8
    maxage 60
    compress
    delaycompress
    copytruncate
    missingok
    notifempty
    create 644 aam aam
}
```

Wichtig: `copytruncate`, weil der Bot seine Logdatei dauerhaft geöffnet hält (ohne würde nach der Rotation in die alte Datei weitergeschrieben). `create 644 aam aam` stellt sicher, dass die neue Datei wieder dem Bot-User gehört. Test: `logrotate -d /etc/logrotate.d/antcheck` (Dry-Run).

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Review-Bot

### Funktionsweise

Der Review-Bot überwacht den konfigurierten `REVIEW_CHANNEL_ID` auf neue Shopbewertungen.

**Erkennung:** Eine Nachricht wird als Bewertung erkannt wenn sie das 🛒-Emoji enthält **oder** sowohl `Shop:` als auch `Fazit`, `/10` oder `/5` enthält.

**Geteilte Nachrichten:** Schickt ein User mehrere Nachrichten hintereinander (z. B. weil Discord die Zeichengrenze erreicht), wartet der Bot `ACCUMULATION_DELAY` Sekunden (Standard: 8) nach der letzten Nachricht und führt alle Teile automatisch zu einer Review zusammen.

**Shop-Auflösung** (in dieser Reihenfolge):
1. `shop_mapping.csv` – manuell oder automatisch gelernte Mappings
2. Discord-Mention (`@User`) → Display-Name wenn URL-artig
3. Fuzzy-Match gegen bekannte Sheet-Shopnamen (≥81 % Ähnlichkeit)
4. → 🟡 Reaktion: Shop konnte nicht aufgelöst werden

**KI-Parsing:** Claude Haiku extrahiert aus dem Freitext strukturierte Felder. Dabei kommt **Structured Outputs** (`output_config.format` mit JSON-Schema) zum Einsatz – die Antwort ist damit garantiert valides, vollständiges JSON (alle Felder vorhanden, korrekte Typen), ohne Parse-Fehler oder Reparatur-Heuristik:

| Feld | Beispiel |
|------|---------|
| Datum | `15.06.2026` |
| Shop-Name | `ANTSTORE` |
| Shop-Typ | `ameisenshop` |
| Produkte | `Camponotus ligniperdus Königin` |
| Geld ausgegeben | `24.90` |
| Bewertung | `8` (normalisiert auf 0–10) |
| Positiv | `Schnelle Lieferung; gute Verpackung` |
| Negativ | `Preis etwas hoch` |

**Sheet-Struktur:** Spalten A–I werden pro Bewertung in das Google Sheet „Rohdaten" geschrieben.

**Löschen:** Löscht ein User (oder ein Mod) seine Bewertungs-Nachricht im Review-Kanal, leert der Bot automatisch die zugehörige Sheet-Zeile (Spalten A–I) und entfernt den DB-Tracking-Eintrag. Die Zeile wird nur **geleert**, nicht physisch entfernt – so bleiben alle übrigen Zeilennummern stabil; leere Zeilen werden beim Reconcile ohnehin übersprungen. Funktioniert auch bei Massen-/Bulk-Löschungen. Bei mehrteiligen (zusammengeführten) Bewertungen ist die **erste** Nachricht der Anker: Löschen der Anker-Nachricht leert die Zeile, das Löschen einer reinen Fortsetzungsnachricht nicht.

### Reaktionssystem

| Reaktion | Bedeutung |
|----------|-----------|
| 🟢 | Erfolgreich verarbeitet |
| 🟡 | Shop nicht erkannt oder Parse-Fehler |
| 🔴 | Retry fehlgeschlagen |

**Retry-Mechanismus:** Wenn eine Bewertung 🟡 bekommt, wird der unbekannte Shop-Identifier in `shop_mapping.csv` eingetragen (leer). Der Admin ordnet die korrekte URL per **`/shopmap set identifier:<Shop-Text> url:<domain>`** zu – das aktualisiert die CSV **und** den Live-Cache. Danach die 🟡-Reaktion anklicken (oder `/review neu_verarbeiten`), und die Bewertung wird verarbeitet. *(Alternativ die CSV direkt bearbeiten – das erfordert aber einen Bot-Neustart, da sie sonst nur beim Start bzw. über `/shopmap` neu eingelesen wird.)*

> **Hinweis:** `/shopmap` (Review-Auflösung, Shop-Text → URL, CSV) ist etwas anderes als `/shopmapping` (externer Name → interne AntCheck-Shop-ID, DB). Für ein 🟡 ist **`/shopmap`** das richtige.

### Reconcile-Scan

Beim Start gleicht der Bot automatisch die letzten **90 Tage** Discord-History mit dem Google Sheet ab:
- Nachrichten die im Sheet stehen aber noch nicht gemappt sind → Mapping wird nachgetragen, Bot lernt den Shop automatisch
- Nachrichten die noch nicht im Sheet stehen → werden neu verarbeitet

Manuell auslösbar per `/wartung aktion:Bewertungen abgleichen`.

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## AntCheck-Bot

### Shopbewertungen (AAM-Rating)

Shopbewertungen kommen **nicht** von der AntCheck API, sondern aus dem Google Sheet „Händler A-Z" (Spalte A = Domain oder Name, Spalte C = Durchschnittsbewertung). Der Bot gleicht alle 48 Stunden die Sheet-Einträge mit den AntCheck-Shops ab und speichert die Bewertungen in der DB.

**Matching in zwei Stufen:**

1. **Domain-Exact-Match** – Aus der Shop-URL (oder manuellem Override) wird die Domain extrahiert (`www.` und Trailing-Slashes werden normalisiert) und direkt gegen den Sheet-Eintrag verglichen. So werden Shops mit identischer Basis-Domain aber unterschiedlicher TLD korrekt getrennt (`antstore.at` ≠ `antstore.net`).
2. **Fuzzy-Fallback** (≥81 %) – Für Shops ohne passenden Domain-Eintrag im Sheet wird der normalisierte Shop-Name gegen alle Sheet-Einträge verglichen. Generische TLDs (`.com`, `.net`, `.org`, `.shop`, `.store`, `.info`) werden dabei entfernt; Länder-TLDs (`.de`, `.at`, `.ch` usw.) bleiben erhalten, um Falsch-Matches zwischen ähnlich benannten Shops aus verschiedenen Ländern zu vermeiden.

Manuelle URL-Korrekturen (z.B. wenn die API eine falsche Domain liefert) können per `/shopurl set` dauerhaft gesetzt werden und überleben stündliche Shop-Reloads.

### Vollständiger Ablauf einer Benachrichtigung

**1. `/notification` ausführen**

```
/notification  genus: Messor  regions: de,at  exclude_species: capitatus
/notification  species: Lasius niger  regions: eu
/notification  species: Camponotus ligniperda  swiss_only: True
```

Validierungen vor dem Anlegen:
- Nicht beides (`species` und `genus`) gleichzeitig
- `species` muss Leerzeichen enthalten (Gattung + Art, keine reine Gattung)
- Region muss zu einem vorhandenen Shop passen
- Art/Gattung muss in `shops_data.json` vorkommen (überspringsbar mit `force: True`)
- Bei `eu` als Region: wird automatisch in alle EU-Ländercodes aufgelöst

**2. Sofort-Check nach Einrichten**

Direkt nach dem Anlegen der Benachrichtigung wird einmalig geprüft ob die Art bereits verfügbar ist.

**3. Hintergrund-Loop (alle 5 Minuten)**

Für alle `active`-Benachrichtigungen:
- Lädt `shops_data.json` + DB-Ratings + URL-Overrides
- Filtert nach Region (oder CH-Shops-Liste bei `swiss_only`)
- Filtert Shops auf der persönlichen Blacklist des Users raus
- Gleicht Ergebnisse mit `user_seen_products` ab → nur **neue** Produkte lösen eine DM aus

**4. DM bei Fund**

Produkte werden nach AAM-Rating sortiert (beste zuerst, ohne Rating ganz unten). Preise werden in der Originalwährung des Shops angezeigt, inklusive automatischer EUR-Umrechnung via [Frankfurter API](https://www.frankfurter.app) (EZB, kostenlos, kein API-Key, 6-Stunden-Cache); für Währungen außerhalb der EZB (z. B. TWD) dient die offene [fawazahmed0/exchange-api](https://github.com/fawazahmed0/exchange-api) als Fallback. Hat ein Produkt einzelne **Varianten** (aus `shops_data.json`), werden diese zusätzlich mit Einzelpreis pro Variante aufgelistet (max. 8 pro Produkt, Rest als „… und X weitere") – die Produkt-Preisspanne bleibt als Übersicht erhalten:

```
34.49CAD (ca. 23.50€)
10.00-20.00CAD (ca. 6.80-13.60€)
59.99EUR
```

Die Benachrichtigung kommt als Discord-Embed; lange Ausgaben werden sicher auf mehrere Embeds aufgeteilt (jedes ≤ 4096 Zeichen, auch einzelne sehr lange Einträge werden zerlegt – kein Discord-Fehler mehr). Falls DMs blockiert sind, schreibt der Bot einen Ping in den Server-Kanal. Unter der DM erscheint ein Button **„📉 Preise beobachten"** – ein Klick öffnet direkt die `/track_price`-Auswahl (Shop → Produkte) für die gemeldete Art, ohne den Befehl tippen zu müssen.

**5. Feedback nach DM**

Der Bot fragt per DM nach (48h Wartefenster):

| Reaktion | Was passiert |
|----------|-------------|
| 👍 Gekauft | Benachrichtigung abgeschlossen (`completed`). Gesehene Produkte werden geleert, sodass bei einer neuen `/notification` sofort wieder benachrichtigt wird. |
| 🔄 Weiter suchen | Status zurück auf `active`. Bereits gesehene Produkte bleiben gespeichert – nur neue Produkte triggern erneut. |
| Keine Antwort nach 48h | Status `expired`, Abschluss-DM |

**6. Jahres-Ablauf**

Benachrichtigungen die länger als 365 Tage `active` sind werden täglich als `expired` markiert und der User bekommt eine Abschluss-DM.

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Preis-Tracking

Ergänzend zur Verfügbarkeitsbenachrichtigung gibt es zwei Modi:

### Modus 1: Einzelprodukt-Tracking

Beobachtet gezielt konkrete Produkte und benachrichtigt per DM bei jeder Preisänderung.

**`/track_price species:<Art oder Gattung>`**

1. **Shop auswählen** – Dropdown (max. 24 Shops) + erste Option „🔭 Alle Shops beobachten" (→ Modus 2)
2. **Produkte auswählen** – Multi-Select; Status als Emoji-Icon direkt am Eintrag sichtbar:
   - ✅ Verfügbar – aktueller Preis
   - ❌ Nicht verfügbar – aktueller Preis
   - ⏸️ Zuletzt gesehen – letzter bekannter Preis aus `price_history.db`
   - ❓ Kein Preis bekannt – noch nie erfasst
   
   Wenn mehrere Produkte dieselbe Art haben, wird die ID als Fallback angehängt (`Messor galla (#42)`). Sobald die API Varianteninfo in `description` liefert, wird diese stattdessen genutzt.

3. **Variante wählen (optional)** – wird **genau ein** Produkt gewählt, das Varianten hat, erscheint ein zusätzlicher Auswahlschritt: „🔭 Ganzes Produkt (alle Varianten)" oder eine/mehrere konkrete Varianten. Bei Auswahl einer Variante wird deren Einzelpreis beobachtet (`variant_id`), sonst das ganze Produkt (Produkt-min/max, wie bisher). Bei Mehrfachauswahl von Produkten wird immer das ganze Produkt beobachtet.
4. **Bestätigen** – aktueller Preis als Baseline, öffentliche Ankündigung im Kanal

**Hintergrund-Check alle ~65 Minuten:** Preis gesunken → 📉-DM, gestiegen → 📈-DM. Bei Produkt-Tracking (ganzes Produkt) nennt die DM zusätzlich den **Grund** der Änderung, sofern erkennbar – z. B. „günstigste Variante ausverkauft“ (nur Spannen-Verschiebung, keine echte Erhöhung), „neue teurere/günstigere Variante hinzugekommen“ oder eine echte Preisänderung derselben Variante. Die Preisspanne wird nur aus **lagernden** Varianten gebildet (0 €/ausverkauft fließen nicht ein).

### Modus 2: Arten-Beobachtung (alle Shops)

Beobachtet **alle** Produkte einer Art oder Gattung **shopübergreifend** – ohne Shop- oder Produktauswahl.

**Aktivieren:** Im Shop-Dropdown „🔭 Alle Shops beobachten" wählen → Bestätigung.

**DM wird ausgelöst bei:**
- **Preisänderung** an einem bekannten Produkt → 📉 / 📈. Bei Produkten **mit Varianten** listet die DM **jede betroffene Variante einzeln** auf (pro Variante eine eigene Baseline): geänderte Varianten mit alt→neu (📈/📉) und **neu hinzugekommene** Varianten (🆕) – auch wenn sich mehrere gleichzeitig ändern. **Entfallene** Varianten (⚫) werden nicht sofort gemeldet, sondern **einmal täglich um 10:00 (Berliner Zeit)** als Sammel-Übersicht verschickt (dämpft kurzlebiges Ausverkauft-Flackern; taucht eine entfallene Variante vorher wieder auf, entfällt ihre Meldung). Produkte **ohne Varianten** melden weiterhin die aggregierte Preisspanne alt→neu (plus, sofern erkannt, den vom Grabber ermittelten Grund).

Neue Produkte werden beim nächsten Check automatisch zur Baseline hinzugefügt und ab dann auf Preisänderungen beobachtet – ohne eigene DM (Neuerscheinungen deckt `/notification` ab).

Beim Einrichten werden alle aktuell bekannten Produkte sofort als Baseline gespeichert (kein Spam).

**Hintergrund-Check alle ~67 Minuten** (läuft parallel zu Modus 1).

`/my_price_tracking` zeigt Arten-Beobachtungen (🔭) oben getrennt von Einzelprodukten (🏷️).  
`/untrack_price` zeigt beides gemeinsam im Dropdown – in einer Interaktion entfernbar.

`/price_history` rendert für ein beobachtetes Produkt **oder eine beobachtete Variante** den Preisverlauf lokal als Diagramm (matplotlib, Step-Chart aus `price_history.db` bzw. `variant_price_history`) und markiert das historische Tief („Bestpreis seit Beobachtungsstart"). Zur Auswahl stehen sowohl **einzeln getrackte** Produkte/Varianten als auch Produkte aus deinen **Arten-Beobachtungen** (alle Shops), sofern für sie bereits ein Preisverlauf vorliegt.

Mit `/set_target` legst du pro beobachtetem Produkt einen **Zielpreis** fest – Modus `zusätzlich` (weiter Änderungs-DMs plus 🎯-DM beim Erreichen), `ersetzt` (nur noch die 🎯-DM) oder `aus` (entfernen). Der Zielpreis gilt in der Shop-Währung und wird im laufenden Preis-Check (~65/67 Min.) ausgewertet.

### DM-Fallback

Falls DMs des Users blockiert sind, wird der Server-Kanal als Fallback genutzt.

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Wochen-Digest

Optionaler wöchentlicher Überblick **per DM** – nur für User, die sich per **Opt-in** angemeldet haben (`/digest action:aktivieren`). Versand **montags 09:00 (Berliner Zeit)**; der Task feuert täglich, handelt aber nur montags.

**Inhalt:**
- **Größte Preisstürze der letzten 7 Tage** – aus `price_history.db` (Top 10, mit altem/neuem Preis und prozentualem Rückgang)
- **Neue Arten im Angebot** – Diff gegen die Baseline-Tabelle `known_species`, **nach Gattung gruppiert** und mit **klickbarem Produktlink** je Art (antcheck.info; Klartext, falls ausnahmsweise keine URL vorliegt). Es werden **alle** neuen Arten angezeigt – bei vielen Einträgen verteilt sich der Digest automatisch auf mehrere DMs (nichts wird mehr mit „… und N weitere" gekürzt)
- **Neue Shops** – Diff gegen die Baseline-Tabelle `known_shops` (ebenfalls vollständig, ohne Kürzung)

Die Baseline-Tabellen (`known_species`, `known_shops`) werden beim **ersten Lauf** befüllt – in diesem Lauf gibt es daher noch keine „neu"-Meldung; echte Neuzugänge werden erst ab dem zweiten Lauf erkannt. Gibt es in einer Woche nichts Neues, bekommen Abonnenten trotzdem eine kurze „nichts Neues"-DM.

An-/Abmelden und Status prüfen über `/digest` (`aktivieren` / `deaktivieren` / `status`).

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Rabattcode-Tracker

Liest in einem oder mehreren konfigurierten Kanälen Nachrichten, extrahiert per Claude Haiku Rabattcodes (Shop, Code, Rabatthöhe, Gültigkeitszeitraum, ggf. Mindestbestellwert) und speichert sie in der Datenbank. Die Kanäle werden aus `DISCOUNT_CHANNEL_ID` (primär), dem optionalen zweiten Kanal `DISCOUNT_CHANNEL_ID_2` und der optionalen kommagetrennten Liste `DISCOUNT_CHANNEL_IDS` zusammengeführt (dedupliziert). Die Extraktion nutzt **Structured Outputs** (JSON-Schema `{codes:[…]}`) – die KI liefert damit garantiert valides JSON, kein Parse-Fehler-Risiko. Codes werden dabei sowohl aus dem Text als auch – sofern `DISCOUNT_VISION_ENABLED` (Standard an) – aus geposteten **Bildern** (Screenshots, Flyer, Shop-Werbung) per Vision erkannt. Ist kein Kanal gesetzt, bleibt das Feature inaktiv.

### Funktionsweise

- **Einmal pro Nachricht:** Jede verarbeitete `message_id` wird in `discount_scanned` festgehalten, damit dieselbe Nachricht nie zweimal an Haiku geschickt wird.
- **Backfill beim Start:** Beim ersten `on_ready` wird jeder konfigurierte Kanal (älteste zuerst) durchgegangen; bereits gescannte Nachrichten werden übersprungen. Mehrfaches `on_ready` (Reconnects) löst keinen erneuten Scan aus.
- **Live:** Neue Posts in einem der konfigurierten Kanäle werden sofort verarbeitet (Reaktion 🏷️ bei gefundenem Code).
- **Kein Keyword-Vorfilter:** Jede Nachricht mit Text und/oder Bild-Anhang geht an Haiku, das im Zweifel selbst entscheidet (kein Code → leeres Ergebnis). Nur Nachrichten ganz ohne Text und ohne verwertbares Bild werden ohne API-Aufruf übersprungen und nur als gescannt markiert.
- **Bild-Analyse (`DISCOUNT_VISION_ENABLED`, Standard an):** Datei-Anhänge (jpg, jpeg, png, gif, webp) werden per Vision mitgeschickt – so werden auch Codes erkannt, die nur im Bild stehen. Max. `DISCOUNT_VISION_MAX_IMAGES` Bilder pro Nachricht (Standard 4), jeweils ≤ `DISCOUNT_VISION_MAX_BYTES` (Standard 4 MB); größere/andere Anhänge werden übersprungen. Text und Bilder einer Nachricht gehen gemeinsam in **einen** Haiku-Aufruf. Nur Datei-Anhänge, keine verlinkten Bilder/Embeds.
- **Datumslogik:** Relative/teilweise Angaben werden anhand des Nachrichtendatums aufgelöst (`nur heute`, `bis morgen`, `bis 14.06.`, `vom X bis Y`); Saison-Aktionen ohne Enddatum (Black Friday, Ostern, …) erhalten ein geschätztes Enddatum; `dauerhaft`/`immer` ⇒ permanenter Code ohne Enddatum. Codes **ohne** Enddatum (und nicht permanent) gelten ab 90 Tagen nach der Quellnachricht automatisch als abgelaufen, damit alte Saison-Codes nicht ewig als „aktuell" erscheinen.
- **Shop-Normalisierung:** Für Anzeige und Duplikat-Erkennung wird der Shop auf seine Domain reduziert (`Ant Farm Supplies`, `antfarmsupplies.com`, `AntFarmSupplies.com` ⇒ derselbe Shop).
- **Mehrere Codes pro Nachricht** werden unterstützt (z. B. Sammel-Posts mit mehreren Shops).

### Anzeige

`/codes` listet standardmäßig nur gültige Codes: permanente, solche ohne Enddatum, alle mit `valid_until` ≥ heute sowie manuell als gültig markierte. Abgelaufene werden ausgeblendet, Duplikate (gleicher Shop + Code) zusammengefasst. Mit der Option `show_expired:true` werden zusätzlich abgelaufene (⌛) und manuell deaktivierte (🚫) Codes angezeigt.

**Geteilte Nachrichten:** Wie beim Review-Bot werden mehrere aufeinanderfolgende Nachrichten desselben Users zusammengeführt: Der Bot wartet nach der letzten Nachricht `ACCUMULATION_DELAY` Sekunden (Standard: 8) und schickt Text + Bilder gebündelt an die KI. So werden Nachfolge-Infos („gilt nur bis morgen", ein zweiter Code) mit erfasst.

**Kurzlink-Auflösung:** Geteilte Kurzlinks (`share.google`, `bit.ly`, `goo.gl`, `t.co`, …) und Google-Weiterleitungen (`…/url?q=`) werden beim Speichern automatisch zur echten Shop-Adresse aufgelöst und um Tracking-Parameter (`srsltid`, `utm_*`, `gclid`, …) bereinigt – aus `https://share.google/Ctvpg…` wird so z. B. `https://www.estheticants.com/`. Normale Links lösen keinen Netzwerk-Aufruf aus (sie werden nur von Tracking-Parametern befreit); Auflösungen werden zwischengespeichert.

**Manuelle Steuerung:** Admins können mit `/codes_admin setzen <code> <status>` einen Code übersteuern – `valid` (immer gültig), `invalid` (immer ausgeblendet) oder `auto` (zurück zur Datumslogik); optional auf einen `shop` begrenzt. Mit `/codes_admin datum <code> <gueltig_bis> [gueltig_ab] [shop]` lässt sich das Gültigkeitsdatum eines Codes nachträglich anpassen (Datum als `JJJJ-MM-TT` oder `TT.MM.JJJJ`, `-` löscht das Datum). Mit `/wartung aktion:Rabattcodes scannen` lässt sich der Kanal nach noch nicht gescannten Nachrichten durchsuchen (bereits Gescanntes wird übersprungen). Ein kompletter Neuaufbau erfolgt bewusst nicht per Befehl – dafür die Tabellen `discount_codes`/`discount_scanned` manuell leeren.

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Custom Commands (Info-Einträge)

Admins können beliebig viele benannte Text-Bausteine („Info-Einträge") anlegen, die dann per `/info name:<…>` (mit Autocomplete) abgerufen werden – ideal für FAQ, Regeln, wiederkehrende Antworten.

- **Anlegen/Bearbeiten** über ein **mehrzeiliges Popup (Modal)** – der Inhalt inkl. **Markdown und Zeilenumbrüchen** wird 1:1 gespeichert und beim Abruf **unverändert** gepostet.
- **Sichtbarkeit je Eintrag:** `nur_admin:true` → nur Admins dürfen den Eintrag nutzen, die Antwort ist dann **ephemer** (nur für den Aufrufer); für normale User ist ein solcher Eintrag **komplett unsichtbar** (Autocomplete, Liste und Direktaufruf verraten seine Existenz nicht). Öffentliche Einträge sind **für alle sichtbar**.
- **Ausgabeform automatisch:** ab **1000 Zeichen** als Embed (fasst bis ~4000 Zeichen), darunter als reiner Text.
- **Sicherheit:** Ausgaben mit `allowed_mentions=none` – aus dem Text kann kein `@everyone`/Rollen-Ping ausgelöst werden. Anlegen/Ändern/Löschen ist Admins vorbehalten.
- **Technik:** Bewusst **keine** zur Laufzeit registrierten Slash-Commands (Discord-100er-Limit, Namensregeln) – ein einziger `/info`-Command mit Autocomplete bedient alle Einträge aus der Tabelle `custom_commands`. Verwaltung: `/info_admin anlegen`, `/info_admin bearbeiten`, `/info_admin löschen`, `/info_admin quelltext`, Übersicht: `/info_list`.

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## AI-Chat-Bot

> **Hinweis:** Der AI-Chat-Bot ist im AAM Discord aktuell **nicht öffentlich verfügbar**. Die Funktion ist vollständig implementiert und kann jederzeit aktiviert werden, wird aber momentan nur intern genutzt. Hintergrund: Die Community setzt bewusst auf echte Antworten von erfahrenen Haltern statt auf KI – viele Mitglieder schätzen den persönlichen Austausch und stehen KI-generierten Antworten skeptisch gegenüber. Der Bot bleibt als optionales Feature erhalten, das bei Bedarf aktiviert werden kann.

### Funktionsweise

Der AI-Chat-Bot reagiert ausschließlich auf **@-Erwähnungen** in den konfigurierten `AI_CHAT_CHANNEL_IDS`. Slash-Commands und eigene Bot-Nachrichten werden ignoriert.

**Konversationsgedächtnis:** Wenn ein User auf eine Bot-Antwort antwortet (Discord-Reply), wird die gespeicherte Gesprächshistorie geladen und der Kontext fortgeführt. Die KI „erinnert sich" bis zu `AI_CHAT_MAX_HISTORY_TURNS` Gesprächsrunden (Standard: 10) oder bis zur TTL-Grenze (Standard: 24 Stunden).

**Prompt-Caching (nur in Gesprächen):** Bei **Reply-Fortsetzungen** wird der stabile System+Shop-Präfix per 5-Minuten-Prompt-Caching markiert (`AI_CHAT_PROMPT_CACHE`, Standard an). Folge-Turns lesen den Cache zu 10 % des Input-Preises statt ihn voll zu bezahlen – das senkt die Kosten spürbar bei Mehr-Turn-Chats, besonders mit teuren Modellen. **Kalte Einzelfragen bleiben ungecacht** (kein Write-Aufschlag ohne Nutzen); ist der Präfix unter der Modell-Mindestlänge, ignoriert Anthropic das Caching kostenneutral. Die Kostenabrechnung berücksichtigt Cache-Write (1,25×) und Cache-Read (0,1×) exakt.

**Budget-Kontrolle (Tagesreset 00:00 UTC / 01:00 MEZ / 02:00 MESZ):**
- Globales Tagesbudget (`AI_CHAT_DAILY_BUDGET_USD`, Standard: $0,50) – gemeinsamer Pool aller User
- Pro-User-Tagesbudget (`AI_CHAT_USER_DAILY_BUDGET_USD`, Standard: $0,10) – individuelles Limit
- Globales Jahresbudget (`AI_CHAT_YEARLY_BUDGET_USD`, Standard: $250) – Summe aller Tageswerte im laufenden UTC-Jahr, Reset am 1. Januar 00:00 UTC
- Globales Monatsbudget (`AI_CHAT_MONTHLY_BUDGET_USD`, Standard: 0 = aus) – Summe aller Tageswerte im laufenden UTC-Monat, Reset am 1. um 00:00 UTC
- Prüfreihenfolge: Jahr → Monat → Tag global → Tag pro Person; alle Limits gelten für Discord und den Board-Chat gemeinsam. `/ai_status` zeigt Jahr, Monat, Tag und eine eigene Gutschrift, „Mein Konto“ Hinweise ab 90 % und die Gutschrift
- **Gutschriften** (`/ai_budget gutschrift`): einmaliger Betrag für eine Person über ihr **persönliches** Tageslimit hinaus (nie über die globalen Limits), gilt bis verbraucht; PN bei Vergabe und wenn sie verbraucht ist
- **KI-Chat ausschalten** (Board → Mein Konto → „Betreiber“, nur `BOARD_OWNER_ID`): schaltet den KI-Chat in Discord und im Board sofort ab, z. B. bei wenig Guthaben. Discord antwortet mit einem Hinweis (ohne Modellauswahl), das Board blendet das Chatfenster aus; es entstehen keine Kosten. Bleibt auch nach einem Neustart gespeichert (Tabelle `bot_flags`). KI-Auswertung von Bewertungen, Rabattcodes und Schwarmflug-Meldungen läuft weiter. `/ai_budget status` zeigt den Zustand
- **Globale Erhöhung** (`/ai_budget erhoehen`): Tages-, Monats- oder Jahreslimit einmalig für den laufenden Zeitraum erhöhen, verfällt mit dessen Ende
- Ist eines der Budgets erschöpft, antwortet der Bot mit einer Fehlermeldung inkl. geschätzter Anforderungskosten und Resetzeit (beim Monatslimit: Hinweis auf den 1. des Folgemonats statt „morgen“)

**Dateianhänge:** Der Bot verarbeitet Anhänge die zusammen mit einer @-Erwähnung gesendet werden:

| Typ | Formate | Max. Größe |
|-----|---------|-----------|
| Bilder (Vision) | jpg, jpeg, png, gif, webp | 4 MB |
| Textdateien | txt, md, csv, log | 10 KB |
| Videos | – | nicht unterstützt (wird abgelehnt) |
| Sonstige | – | nicht unterstützt (wird abgelehnt) |

**Werkzeuge (Tool Use, `utils/ai_tools.py`, abschaltbar mit `AI_CHAT_TOOLS=false`):** Die KI fragt echte Daten ab statt zu raten. Gebündelt, damit die Werkzeugbeschreibungen (bei jeder Anfrage mitgeschickt) klein bleiben:

| Werkzeug | Ansichten | Datenquelle |
|---|---|---|
| `art_suchen` | Name suchen, Synonym → gültiger Name | Shop-Angebot, AntCat-Artenliste |
| `art` | `angebote` (optional `shop_laender`, `lieferung_ch`), `preisverlauf`, `saison` | Shopdaten, Preishistorie, `species_stock_daily` |
| `shop` | `info` (Bewertung, Lieferzeit, Sortiment, Preisniveau mit Richtung, Partner), `rabattcodes` | Shopdaten, Bewertungen, Rabattcode-Kanal |
| `schwarmflug` | `prognose` (heute/morgen je Region), `steckbrief` (Flugzeit einer Art/Gattung), `aktuell` (Meldungen der letzten Tage) | Prognose, Schwarmflug-Meldungen – **nur Regionen, nie Orte oder Meldende** |
| `termine` | kommende freigegebene Termine, optional je Land | Board-Kalender (ohne Einreicher) |
| `markt` | Shops, Angebote, Arten, Preis-Kennzahlen, Verbreitung | Marktstatistik (`/stats`) |

Warnhinweise zu Shops gibt es bewusst nicht über die KI. Die alten Werkzeugnamen (`angebote`, `preisverlauf`, `shop_info`, `rabattcodes`) werden weiter angenommen.

**System-Prompt:** Wird beim Start aus sprachspezifischen Dateien geladen – `ai_chat_system_prompt_de.txt`, `ai_chat_system_prompt_en.txt`, `ai_chat_system_prompt_eo.txt`. Der Platzhalter `{model}` wird automatisch durch das konfigurierte Modell ersetzt. Jeder Prompt ist vollständig in der jeweiligen Sprache verfasst und konfiguriert die KI als AAM-Community-Assistent für Ameisenhaltung, inkl. Quellenpflicht, Jugendschutz und Discord-Markdown-Formatierung. Die `en`-Datei ist Pflicht und dient als Fallback für alle Sprachen – fehlt sie, wird beim Start ein Fehler geloggt und der KI-Chat lehnt Anfragen mit einer Fehlermeldung ab.

**Shop-Wissen:** Beim Start und alle 6 Stunden werden vier Tabs aus dem AAM Google Sheet geladen: **„Übersicht"** (Warnhinweise, neue/länger nicht bewertete Shops), **„Händler A-Z"** (Bewertungen), **„Prüfung"** (Shop-Kategorien: ameisenshop, futtershop, terraristikshop …) und **„Close"** (nicht mehr aktiv verkaufende Shops). Händler A-Z wird kompakt aufbereitet (`shopname ⭐9.97 (63x)`) und auf Shops mit **mindestens 4 Bewertungen** gefiltert. Der Shop-Block wird nur bei shop-relevanten Anfragen in den System-Prompt eingebettet – per **3-stufiger Vorqualifizierung**:

1. **Keyword-Check** (kostenlos): enthält die Nachricht shop-relevante Begriffe oder einen bekannten Shop-Namen? → ja: Shop-Daten rein
2. **Haiku-Klassifikation** (~$0.00025): kein Keyword gefunden – Haiku entscheidet ob die Frage indirekt shop-relevant ist (z.B. „wo kaufe ich günstig?")
3. **Hauptaufruf mit dem gewählten Modell**: mit oder ohne Shop-Block je nach Stage 1/2. Die Haiku-Kosten der Vorklassifikation werden immer zum Gesamtbetrag addiert und im Disclaimer angezeigt.

Nutzt denselben Service Account und dieselbe Spreadsheet-ID wie der Review-Bot – keine extra Konfiguration nötig.

**Disclaimer:** Jede Antwort wird automatisch im Code um einen Disclaimer ergänzt (nicht durch die KI selbst), inkl. der tatsächlichen Anforderungskosten und einem Link zum Quellcode:
> -# 🤖 KI-Antwort – nur zur Orientierung, kein Ersatz für Fachrat. Angaben immer selbst prüfen! · 💰 $0.00312 · Quellcode: https://github.com/JonasVerzockt/Discord-Bot

**Modellauswahl:** Bei jeder neuen `@Bot`-Anfrage erscheint ein **löschendes Dropdown** (nur der Fragesteller kann wählen) mit vier Modellen, sortiert **billig → teuer** samt Kostenstufe und Beschreibung:

| Modell | Kostenstufe | Beschreibung |
|--------|-------------|--------------|
| 🟢 Haiku 5.5 (`claude-haiku-5-5`) | Sehr günstig ($0.10 / $0.50) | Am schnellsten · Niedrigste Kosten · Hohes Volumen |
| 🟡 Sonnet 5.5 (`claude-sonnet-5-5`) | Günstig ($2 / $10) | Alltagsaufgaben · Schreiben · Kosteneffizient |
| 🟠 Opus 5.5 (`claude-opus-5-5`) | Teuer ($4 / $20) | Komplexe Projekte · Agenten · Programmieren |
| 🔴 Fable 5.1 (`claude-fable-5-1`) | Sehr teuer ($10 / $50) | Am leistungsfähigsten · Recherche · Mehrtägige Aufgaben |

Das in `AI_CHAT_MODEL` gesetzte Modell (bzw. die **zuletzt vom User gewählte** Wahl) wird in der Liste mit **⭐** hervorgehoben – aber bewusst **nicht** als Discord-Default vorangeklickt (sonst löst ein Klick darauf kein Event aus und man müsste auf den Timeout warten). Nach **60 s ohne Auswahl** läuft die Anfrage automatisch mit dieser ⭐-Vorauswahl. Zusätzlich wird – **unabhängig** von der Vorauswahl – das empfohlene Modell mit **👍** markiert (Standard **Sonnet 5.5**, konfigurierbar per `AI_CHAT_RECOMMENDED_MODEL`; leer = keine Empfehlung). Beim **Antworten (Reply)** auf eine Bot-Nachricht wird **dasselbe Modell** wie in der Ursprungsantwort genutzt (kein erneutes Dropdown). Am Ende jeder Antwort steht im Footer, **welches Modell** geschrieben hat und dessen Kostenstufe, z. B. `🤖 Sonnet 5.5 · 🟡 Günstig · 💰 $0.0021`. Alle Modelle stehen allen Nutzern im Rahmen des normalen Tagesbudgets frei zur Verfügung; teurere Modelle verbrauchen es schneller. Übersteigt die **geschätzte Anfrage** das (globale oder persönliche) Tagesbudget, wird die Anfrage **nicht** ausgeführt – stattdessen erhält der User einen Hinweis mit einer **Preisübersicht aller Modelle** und der Bitte, es mit einem **günstigeren Modell** oder **morgen** erneut zu versuchen. Die Budget-Vorprüfung nutzt den **`count_tokens`-Endpoint** für eine exakte Input-Token-Schätzung (Fallback: Zeichen-Heuristik, falls der Endpoint nicht erreichbar ist). Für den Output wird nicht das Maximum, sondern ein realistischer Anteil davon angesetzt (`AI_CHAT_BUDGET_OUTPUT_RATIO`, Standard `0.5`), damit die Schätzung nicht stark überhöht ausfällt und Anfragen unnötig blockt; die **tatsächlichen** Kosten werden danach exakt abgerechnet. Beim Start ermittelt der Bot außerdem per **`GET /v1/models`**, welche Modelle der API-Key freigeschaltet hat, und **blendet nicht verfügbare Modelle** im Dropdown aus (schlägt der Abruf fehl, werden alle vier angezeigt). Die Stufe-2-Klassifikation (Shop-Relevanz) läuft separat über `AI_CHAT_CLASSIFY_MODEL` (Standard Haiku), der Review-Parser über `REVIEW_PARSER_MODEL`.

**Kosten:** Preise in USD pro Mio. Tokens (Input / Output), Stand Oktober 2026 laut [Anthropic-Preisliste](https://platform.claude.com/docs/en/about-claude/pricing). Haiku 5.5 kostet bei Prompts über 100.000 Tokens $0.50 / $2.50 – das wird bei Schätzung und Abrechnung berücksichtigt. Cache-Reads kosten bei Opus 5.5 und Sonnet 5.5 0,05×, bei Fable 5.1 0,025× des Input-Preises (sonst 0,1×). Ältere Modell-IDs bleiben in der Preistabelle, falls sie per `.env` gesetzt sind; eine gespeicherte alte Nutzerwahl wird im Dropdown automatisch auf das neue Modell derselben Familie umgestellt. Adaptives Denken muss nicht separat berechnet werden – Denk-Tokens werden als Output-Tokens abgerechnet und sind über `response.usage.output_tokens` bereits in den Kosten enthalten.

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## iNat-Statistik

Dauerhafte Statistik für den iNaturalist-Kanal (`INAT_CHANNEL_ID` in `cogs/inat_tracker.py`). Der frühere Wettbewerb mit Google-Tabelle, Apps Script, Zeitfenster und Countdown ist vollständig entfernt; alles liegt jetzt in der Bot-Datenbank (`utils/inat.py`).

**Ablauf**
- Wer einen Beobachtungslink (`inaturalist.org/observations/<id>`, mit oder ohne `www.`) postet, wird mit Discord-ID, Nachrichten-ID und Zeitpunkt in `inat_obs` gemerkt. Doppelte Links werden ignoriert.
- Der Bot holt per iNaturalist-API (bis 200 IDs je Anfrage, eigener User-Agent) Besitzer, Beobachtungsdatum und Bestimmung. Nur Taxa unterhalb von Formicoidea (`1269340`) zählen.
- **Gezählt** wird nur, wenn die Beobachtung dem per `/inat_verknuepfen` bestätigten iNat-Konto der postenden Person gehört. Posts vor der Verknüpfung zählen nachträglich automatisch mit; fremde Beobachtungen nie.
- Reaktionen: ✅ gezählt · 🆕 neue Art für dich · 🌟 neu für die Community · 🔗 Konto noch nicht verknüpft (einmaliger Hinweis, löscht sich nach 90 s) · ❌ fremde Beobachtung · ⏳ iNat nicht erreichbar (stündlicher Nachholversuch, danach werden die Reaktionen gesetzt).
- **Arten** wie früher in der Tabelle: verschiedene Taxa; grobe Bestimmungen (Gattung, Untergattung, Tribus, Unterfamilie, Familie) zählen nur, wenn die Person darin noch keine genauere Bestimmung hat. **Jahr** = Beobachtungsdatum.
- Bestimmungen werden täglich um 04:17 neu abgerufen, aber nur für Posts der letzten 6 Monate (`REFRESH_DAYS`).
- Post gelöscht → zugehörige Beobachtungen werden entfernt.

**Verknüpfung (`/inat_verknuepfen login:<name>`)**: Der Bot nennt einen Code (`AAM-XXXXXX`, 1 h gültig), den man vorübergehend in die **Bio** des iNat-Profils schreibt; Button „Jetzt prüfen“ bzw. `/inat_verknuepfen` ohne Namen prüft ihn über die öffentliche API. Die Bio liefert nur die API v2 (`/v2/users/<id>?fields=description`), die API v1 kennt das Feld nicht; Beobachtungen kommen über v1. Ein iNat-Konto kann nur mit einem Discord-Konto verknüpft sein. `/inat_trennen` löst die Verknüpfung.

**Anzeige**: `/inat_statistik [jahr]` (nur für dich: Jahr und gesamt, Platz, gefundene Arten). `Statistik` (oder `Rangliste`) im Kanal postet das Treppchen-Bild des laufenden Jahres (höchstens alle 3 Stunden). Am 1. jedes Monats postet der Bot es automatisch, am 1. Januar den Endstand des Vorjahres. Erfolge bei 10/25/50 Arten, Zeile im persönlichen Jahresrückblick.

**Artenliste im Board**: `/inat` zeigt alle je von der Community gefundenen Arten (nach Gattung einklappbar, Beobachtungen und Erstfund-Jahr je Art, nur Summen, keine Namen); verlinkt im Footer und im Rückblick.


## Erfolge

Sammelbare Achievements – **rein persönlich, ohne Rollen**. Abrufbar per `/achievements`: freigeschaltete (✅ mit Datum), in Arbeit (Fortschrittsbalken) und die **Existenz** versteckter Erfolge (🔒 `???`). Pro neu freigeschaltetem Erfolg schickt der Bot eine dezente DM (sind DMs gesperrt, bleibt die Freischaltung trotzdem erhalten).

**Prüfung:** event-getrieben, kein periodischer Job. Ausgewertet wird nach jedem Slash-Command (Completion-Listener in `cogs/achievements.py`), beim Öffnen von `/achievements` sowie an gezielten Stellen (u. a. Zielpreis gesetzt/getroffen, Rabattcode gepostet, KI-Chat genutzt, Tracking/Beobachtung bestätigt). Alle Kennzahlen werden bei der Abfrage frisch aus den vorhandenen Tabellen + `user_events` berechnet; Freischaltungen werden in der Tabelle `achievements` persistiert.

### Sichtbare Erfolge

| Emoji | Titel | Bedingung |
|-------|-------|-----------|
| 🔔 | Erste Suche | Erste Verfügbarkeitsbenachrichtigung eingerichtet |
| 📋 | Sammler | 10 Benachrichtigungen eingerichtet |
| 🛒 | Endlich! | Erste Benachrichtigung als gekauft markiert |
| 🌈 | Artenvielfalt | 10 verschiedene Arten gesucht |
| 📉 | Preisfuchs | Erstes Produkt im Preis-Tracking |
| 📊 | Beobachter | 10 Produkte im Preis-Tracking |
| 🎯 | Zielsicher | Ersten Zielpreis gesetzt |
| 🔭 | Weitblick | Erste Arten-Beobachtung (alle Shops) |
| 📬 | Immer informiert | Wochen-Digest abonniert |
| 🏷️ | Code-Bringer | Ersten Rabattcode gepostet |
| 🏷️ | Code-Sammler | 5 Rabattcodes gepostet |
| 🏷️ | Code-Meister | 15 Rabattcodes gepostet |
| 🤖 | KI-Neugier | Den KI-Chat einmal genutzt |
| 📅 | Stammgast | An 7 verschiedenen Tagen Befehle genutzt |
| 🏃 | Marathon | 15 Befehle an einem einzigen Tag |
| 💪 | Power-User | Insgesamt 100 Befehle ausgeführt |
| 🧰 | Werkzeugkasten | Befehle aus allen Bereichen (Verfügbarkeit, Preis, Stöbern, Community, bei aktiver Halter-Karte zusätzlich Karte: `/map_join`, `/map_tags`, `/event_add`) genutzt |
| 🏆 | Komplettist | 12 von 14 der wichtigsten Befehle eingesetzt (bei aktiver Halter-Karte 15 von 17) |

Die Reihe **Code-Bringer / Code-Sammler / Code-Meister** ist derselbe Erfolg in drei Stufen (1 / 5 / 15 gepostete Rabattcodes).

Zusätzlich gibt es **versteckte Erfolge**, die erst beim Freischalten in `/achievements` sichtbar werden – bis dahin erscheinen sie nur als 🔒 `???`. Titel und Bedingungen werden hier bewusst nicht verraten.

**Metamorphose-Ränge:** Je nach Anzahl freigeschalteter Erfolge steigst du auf: 🥚 Ei → 🐛 Larve → ⚪ Puppe → 🐜 Arbeiterin → 🪖 Soldatin → 👑 Königin. Der aktuelle Rang steht oben in `/achievements`; beim Aufstieg kommt eine dezente DM.

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Slash Commands

> Alle Slash-Befehle sind **guild-only** – sie funktionieren nur auf einem Server, nicht in der Bot-DM. Durchgesetzt wird das auf zwei Ebenen: (1) `main.py` setzt zentral `walk_application_commands().guild_only = True`, (2) die Laufzeit-Checks `allowed_channel()` und `admin_or_manage_messages()` (in `cogs/server_settings.py`) geben in DMs zusätzlich `False` zurück – das ist die eigentlich zuverlässige Sperre. Das Senden/Empfangen von DMs durch den Bot (Benachrichtigungen, Preis-DMs, Feedback-Reaktionen) läuft über Events und ist davon unberührt.

### Für alle User (nur im Bot-Kanal)

| Befehl | Parameter | Beschreibung | Beispiel |
|--------|-----------|--------------|----------|
| `/notification` | `species` oder `genus` (Pflicht, nicht beides), `regions` (z.B. `de,at` oder `eu`), `swiss_only`, `exclude_species`, `force` | Verfügbarkeitsbenachrichtigung einrichten. `regions: eu` wird automatisch auf alle EU-Ländercodes aufgelöst. `exclude_species` schließt bestimmte Arten innerhalb einer Gattungs-Suche aus. `force: True` überspringt die Prüfung ob die Art in der DB vorkommt. Legt man dieselbe Kombination (Taxon + Regionen) erneut an, entsteht **kein Duplikat** – der bestehende Eintrag wird aktualisiert und man erhält den Hinweis „bereits aktiv – ich prüfe erneut". | `/notification species:Messor barbarus regions:de,at swiss_only:true` |
| `/delete_notifications` | `ids` (komma- oder leerzeichengetrennte Benachrichtigungs-IDs) | Eigene Benachrichtigungen löschen. Die IDs sind aus `/history` ersichtlich. | `/delete_notifications ids:12 15` |
| `/history` | – | Zeigt (als Embed) die letzten 20 eigenen Benachrichtigungen mit ID, Art, Region und Status (active / completed / expired / failed). Als zweites Embed: Übersicht über aktive Preis-Tracking-Einträge (Einzelprodukte mit Shops und ältestem Eintrag, Arten-Beobachtungen mit Datum). | `/history` |
| `/testnotification` | – | Schickt eine Test-DM an sich selbst, um zu prüfen ob DMs vom Bot empfangen werden. | `/testnotification` |
| `/track_price` | `species` (Art oder Gattung, Pflicht), `force` (optional) | Startet die interaktive Preis-Tracking-Einrichtung. Der Name wird gegen die **Artenliste** geprüft (`force: True` überspringt das). Erste Option im Shop-Dropdown ist **Alle Shops beobachten** (Arten-Beobachtung: Preisänderungen + Neuerscheinungen shopübergreifend). Alternativ: spezifischer Shop mit Produkt-Auswahl (Mehrfachauswahl). Bei genau einem gewählten Produkt mit **Varianten** folgt ein optionaler Varianten-Auswahlschritt (ganzes Produkt oder konkrete Variante). Aktueller Preis als Baseline. Bereits beobachtete Produkte/Arten erzeugen kein Duplikat und werden als „bereits beobachtet" gemeldet. | `/track_price species:Camponotus` |
| `/my_price_tracking` | – | Listet alle aktiven Preis-Beobachtungen: oben Arten-Beobachtungen (🔭, alle Shops) mit Startdatum, darunter Einzelprodukte/**Varianten** mit aktuellem Preis (Variantenname wird mit angezeigt). | `/my_price_tracking` |
| `/untrack_price` | – | Zeigt Einzelprodukte/Varianten und Arten-Beobachtungen gemeinsam im Multi-Select-Dropdown und entfernt die ausgewählten (Produkt und einzelne Variante getrennt entfernbar). | `/untrack_price` |
| `/price_history` | – | Zeigt für eines deiner beobachteten Produkte/**Varianten** den Preisverlauf als Diagramm (Step-Chart; bei Varianten der Einzelpreis) mit markiertem historischem Tief („Bestpreis"). Auswahl per Dropdown. | `/price_history` |
| `/set_target` | `mode` (`zusätzlich`/`ersetzt`/`aus`), `target_price` (optional, Shop-Währung) | Setzt für ein beobachtetes Produkt **oder eine beobachtete Variante** (Auswahl per Dropdown) einen Zielpreis. `zusätzlich` = weiter Änderungs-DMs + 🎯-DM bei Erreichen; `ersetzt` = nur die 🎯-DM; `aus` = Zielpreis entfernen. | `/set_target mode:ersetzt target_price:12.50` |
| `/usersetting language` | `language` (`de` / `en` / `eo`) | Eigene Sprache setzen. Wirkt auf alle Bot-Antworten – Slash-Command-Ausgaben, DMs und KI-Antworten. | `/usersetting language language:de` |
| `/usersetting blacklist_add` | `shop` (Name oder Teile davon, Fuzzy-Match) | Shop dauerhaft von Verfügbarkeits-DMs ausschließen. Der Bot sucht den besten Treffer im Shop-Verzeichnis. | `/usersetting blacklist_add shop:Antstore` |
| `/usersetting blacklist_remove` | `shop` | Shop wieder in Benachrichtigungen einschließen. | `/usersetting blacklist_remove shop:Antstore` |
| `/usersetting blacklist_list` | – | Eigene Blacklist anzeigen (Shop-Name + ID). | `/usersetting blacklist_list` |
| `/usersetting shop_list` | `country` (optional, z.B. `de`) | Alle bekannten Shops anzeigen. **Ohne** `country`-Filter nach Ländern gruppiert (Überschrift z.B. `🇦🇹 Österreich (AT)` – Ländernamen in deiner Sprache (de/en/eo, via Babel/CLDR), Gruppen alphabetisch nach Ländername, Shop-Reihenfolge innerhalb wie im Ranking). **Mit** Filter flache Liste. Zeigt Name, URL und AAM-Rating. **Community-Warnhinweise** (aus dem `Übersicht`-Tab: Stufe 1–3, Hinweis, Shop, Datum) erscheinen oben als ⚠️-Block und als ⚠️-Marker beim betroffenen Shop. Ausgabe als Embed. | `/usersetting shop_list country:ch` |
| `/ch_delivery add` | `shop` (Name, Fuzzy-Match) | Shop zur CH-Lieferliste vorschlagen (für `swiss_only`-Benachrichtigungen). Einträge von Mods/Admins gelten sofort; alle anderen warten auf Freigabe (Hinweis im Mod-Log-Kanal) und zählen erst danach. Automatische CH-Shops (aus `country=ch` in der API) werden immer einbezogen. | `/ch_delivery add shop:Antstore` |
| `/ch_delivery approve` | `shop` (Name) | 🔒 Mods/Admins: wartenden Vorschlag freigeben. `/ch_delivery list` markiert wartende Einträge. | `/ch_delivery approve shop:Antstore` |
| `/ch_delivery remove` | `shop` (Name, Fuzzy-Match) | Shop aus der CH-Lieferliste entfernen. Angegeben wird der Shop-**Name** (nicht die ID). Jeder User kann eigene Einträge entfernen; Admins können alle entfernen. | `/ch_delivery remove shop:Antstore` |
| `/ch_delivery list` | – | CH-Lieferliste anzeigen: automatisch erkannte Shops (aus API) und manuell hinzugefügte. | `/ch_delivery list` |
| `/ai_budget status · gutschrift · gutschriften · gutschrift_entfernen · erhoehen` | nur Betreiber (`BOARD_OWNER_ID`) | KI-Budget verwalten: Übersicht aller Limits (Grundwert, Erhöhungen, Verbrauch, offene Gutschriften); Gutschrift für eine Person vergeben, anzeigen, widerrufen; globales Tages-/Monats-/Jahreslimit einmalig erhöhen. Sichtbar wie die anderen Admin-Befehle (Nachrichten verwalten), ausführen kann nur der Betreiber. | `/ai_budget gutschrift user:@Name betrag:0.50` |
| `/ai_status` | – | Eigenen KI-Chat Budget-Status anzeigen: aktuell verbrauchte Kosten, verbleibendes persönliches und globales Tagesbudget sowie Uhrzeit des nächsten Resets. | `/ai_status` |
| `/codes` | `show_expired` (optional) | Aktuell gültige Rabattcodes anzeigen (permanente, ohne Enddatum, noch nicht abgelaufene sowie manuell gültig markierte). Pro Shop+Code nur ein Eintrag. Mit `show_expired:true` werden auch abgelaufene (⌛) und manuell deaktivierte (🚫) Codes mit angezeigt. | `/codes show_expired:true` |
| `/info` | `name` (Autocomplete) | Einen benutzerdefinierten Info-Eintrag anzeigen. Inhalt wird **1:1 inkl. Markdown** gepostet. **Öffentliche** Einträge sind für alle sichtbar, **admin-only** Einträge nur für den Aufrufer (ephemer) und für normale User komplett unsichtbar. Ab **1000 Zeichen** automatisch als Embed (sonst reiner Text). @-Pings aus dem Text sind deaktiviert. | `/info name:regeln` |
| `/info_list` | – | Verfügbare Info-Einträge auflisten (Admins sehen auch admin-only Einträge, markiert mit 🔒). | `/info_list` |
| `/digest` | `action` (`aktivieren`/`deaktivieren`/`status`) | Meldet dich für den **wöchentlichen Digest per DM** an oder ab: größte Preisstürze der Woche, neue Arten, neue Shops. Nur angemeldete User bekommen die DM (montags). | `/digest action:aktivieren` |
| `/offer_alert` | Gruppe: `add schlagwort:<…>` (mehrere **kommagetrennt**), `list`, `remove`, `check` (🔒 Admin) | **Schlagwort-Alerts für den Angebote-Kanal.** Hinterlege Begriffe (Arten *oder* Beliebiges) – mehrere Schlagworte in einem `add` mit Komma/Semikolon trennen (ein Begriff *mit Leerzeichen* bleibt ein Schlagwort). Artnamen werden **synonym-bewusst** gematcht (AntCat, wie bei `/sells`), sodass z. B. „Camponotus ligniperdus" auch „…ligniperda" findet. Lange PN-Trefferlisten werden automatisch in mehrere Nachrichten (≤ 4000 Zeichen) aufgeteilt; passt ein Angebot dazu, kommt eine **PN mit Link**. Beim `add` werden **einmalig** noch offene Angebote der letzten `OFFER_BACKFILL_DAYS` (Standard 90) Tage gebündelt gemeldet; danach neue Posts, die älter als der Team-Review-Puffer (`OFFER_ALERT_DELAY_MIN`, Standard 60 min) sind. **Nachtruhe:** Angebote, die in der Nachtruhe (`OFFER_QUIET_START_HOUR`–`OFFER_QUIET_END_HOUR`, Berlin, Standard **23–9 Uhr**) gepostet werden, werden zurückgehalten und erst nach Fenster-Ende gemeldet. **Admin-Pause:** reagiert ein Team-/Mod-Mitglied (Manage Messages) mit **⏸️ (`:pause_button:`)** auf ein Angebot, wird es zurückgehalten, solange die Reaktion gesetzt ist. Der **Backfill** beim Einrichten überspringt per **⏸️ pausierte** Angebote; wird er **während** der Nachtruhe ausgelöst, lässt er zusätzlich – analog zum 60-min-Puffer – die Angebote der **gerade laufenden Nacht** weg (nachts gepostete Angebote *früherer* Tage sind normal dabei; wird tagsüber ausgelöst, gibt es keinen Nacht-Cut). Als **verkauft** markierte Positionen (`:sold:`-Emote im Text, `~~durchgestrichen~~`, „verkauft/reserviert/…") werden **pro Zeile und pro Nachricht** aussortiert; eine `:sold:`-**Reaktion** zählt dabei nur, wenn sie vom **Autor** oder einem Mitglied mit **„Nachrichten verwalten"** (Team/Mod) stammt – Reaktionen beliebiger Mitglieder werden ignoriert. Auf jede Alert-PN: **✅** = erledigt (Schlagwort entfernen) · **🔄** = weiter suchen. `check` listet Admins alle aktuell als verfügbar erkannten Angebote (Prüfung). | `/offer_alert add schlagwort:Lasius niger` |
| `/bewerten` | `shop` (Pflicht, Vorschläge aus den bekannten Shops, Freitext erlaubt) | Bewertung nach der Community-Vorlage ausfüllen: zwei Formulare (Discord erlaubt höchstens 5 Felder je Formular), Note als Freitext 0 bis 10 (z. B. `7,5`), Vorschau, dann kommt der fertige Text als eigene Nachricht ohne Codeblock (am Handy per „Text kopieren“ direkt übernehmbar, am PC markieren). Leere Felder bleiben mit Überschrift stehen, damit jede Bewertung gleich aussieht. **Der Bot postet nichts und speichert nichts**; du postest den Text selbst im Bewertungskanal, der Bewertungs-Bot verarbeitet ihn wie jede andere Bewertung. Wie alle User-Befehle nur im Bot-Kanal. | `/bewerten shop:antstore.net` |
| `/konto` | – | Schickt dir (nur für dich sichtbar) den Link zu deiner Kontoseite im Board: alles, was der Bot zu dir gespeichert hat, ansehen, ändern, herunterladen und löschen. Siehe [Mein Konto](#mein-konto-konto). | `/konto` |
| `/achievements` | – | Zeigt deine Erfolge: freigeschaltete (✅ mit Datum), in Arbeit (Fortschrittsbalken) und versteckte (🔒 `???`, bis freigeschaltet). Beim Freischalten kommt eine dezente DM. Keine Rollen, nur für dich sichtbar. | `/achievements` |
| `/offers` | `shop` (Shopname, auch Teilname; Pflicht) | Listet **alle lagernden Angebote eines Shops** (Quelle: antcheck.info). Öffentliche Ausgabe, pro Produkt die Varianten-Einzelpreise (Original + EUR), Länderflagge, **AAM-Bewertung** (falls vorhanden), Shop-Link + **Produktlink** je Angebot. Bei mehreren Treffern werden die Shops zum Eingrenzen gelistet. Angebote mit **0 €/unbekanntem Preis** werden ausgeblendet; bei einem **Community-Warnhinweis** erscheint ein ⚠️ beim Shop. Ausgabe als Embed(s). | `/offers shop:Antstore` |
| `/sells` | `species` (Art/Gattung, auch Teilname; Pflicht), `country` (optional, Ländercode), `force` (optional) | Vergleicht **lagernde Angebote** einer Art/Gattung über alle Shops (Quelle: antcheck.info). Öffentliche Ausgabe, gruppiert nach Art → Shop mit Länderflagge und **AAM-Bewertung** (falls vorhanden), **pro Variante** der Preis in Originalwährung + EUR-Umrechnung (Fallback auf Produkt-Preisspanne, falls keine Varianten vorliegen), plus **Produktlink** je Angebot. Bei mehreren Treffern Hinweis, für welche Arten es Angebote gibt. Optional per Ländercode filterbar; findet der Filter nichts, nennt die Antwort die Region und die Zahl der lagernden Angebote ohne Filter. Angebote mit **0 €/unbekanntem Preis** werden ausgeblendet; bei einem **Community-Warnhinweis** erscheint ein ⚠️ beim Shop. Die Gruppierung nach Art erfolgt **case-insensitiv** (Groß-/Kleinschreibung egal), sodass reine Schreibweise-Varianten desselben Artnamens nicht mehrere Gruppen bilden. Als Land ist auch **`eu`** möglich – das wird (wie bei `/notification`) automatisch auf **alle EU-Ländercodes** aufgelöst; bei `eu` bleibt die Gruppierung nach Shop-Region erhalten (nur bei genau einem Land entfällt die Regions-Unterüberschrift). Ist die Suche ein **Binomen** (Gattung + Art), werden zudem alle Treffer unter dieser einen Art gebündelt – auch abweichend benannte Bundle-/Varianten-Angebote (z. B. „Bundle Offer – …", „… 2 koninginnen met broed") erscheinen so als Unterpunkte statt als eigene „Arten". Wird **kein Land** angegeben, werden die Angebote je Art zusätzlich **nach Shop-Region** (Land) gruppiert, mit einer Regions-Unterüberschrift (Flagge + Ländername). Der eingegebene Name wird gegen die **Artenliste** geprüft (siehe unten); `force: True` überspringt das. Ist die Artenliste vorhanden, nutzt die Gattungs-/Teilsuche zusätzlich das Grabber-Feld `canonical_species`: Angebote werden dann nach dem **akzeptierten Artnamen** gruppiert und **Synonyme shopübergreifend vereinheitlicht** – eine Suche nach dem akzeptierten Namen findet auch synonym benannte Angebote. Ausgabe als Embed(s). | `/sells species:aethiops` |
| `/map_join` | – (geführt) | **Halter-Karte (Opt-in, nur wenn `MAP_ENABLED`).** Geführter Ablauf, nur für dich sichtbar: 1) Auswahlmenüs für **Land** (DE/AT/CH/LI/anderes) und **Alter** (18+ / unter 18) sowie freiwillige **Optionen** (Mehrfachauswahl): **anonym anzeigen**, **Kontakt über Discord anbieten** (Standard: aus; zeigt eingeloggten Mitgliedern im Pin und in der Liste einen Button „Auf Discord kontaktieren“, der das Discord-Profil über die User-ID öffnet; nur zusammen mit sichtbarem Namen, bei „anonym“ gibt es keinen Kontakt-Link, weil er die Discord-ID verraten würde) und **nur grobes PLZ-Gebiet** (letzte zwei Ziffern weg: DE 3, AT/CH/LI 2 Ziffern; Pin in der Mitte aller PLZ des Gebiets, auf der Karte **pink** statt blau; die **vollständige PLZ** wird trotzdem abgefragt, nur zur Prüfung und Gebietsermittlung genutzt und **nicht gespeichert**). 2) Button **Zustimmen und weiter** (= Einwilligung) öffnet ein Formular für **PLZ** (DACH) bzw. **Länderkürzel** (anderes Land) und optional **Vorname** (kein Nachname). Unbekannte PLZ (nicht im GeoNames-Datensatz oder falsche Länge) werden abgelehnt. 3) Danach direkt die **Tag-Auswahl**. Gespeichert wird nur ein **grober** Standort (aus der PLZ abgeleitete, **zufällig verschobene** Näherung, keine genaue Adresse). Der Discord-Name wird **nicht gespeichert**. DACH → gefuzzter Pin (nur für eingeloggte Mitglieder sichtbar), sonst Listeneintrag. Wer **unter 18** angibt, erscheint **nicht einzeln**, sondern nur in der anonymen Regionszählung. | `/map_join` |
| `/map_tags` | – | Setzt/ändert die selbst gewählten **Schlagworte** (fester Katalog, Mehrfachauswahl) für den eigenen Karteneintrag. | `/map_tags` |
| `/map_confirm` | – | Bestätigt, dass der eigene Karteneintrag **noch aktuell** ist (setzt die jährliche Bestätigung zurück). | `/map_confirm` |
| `/map_remove` | – | Löscht den **eigenen** Karteneintrag vollständig (Selbstbedienung, jederzeit). | `/map_remove` |
| `/event_add` | – (geführt) | Schlägt einen **Termin/Event** für die Karte vor (alle dürfen einreichen). Geführter Ablauf: 1) Formular mit **Titel**, **Datum** (`TT.MM.JJJJ`), **Ort** (Pflicht) sowie Uhrzeit und Beschreibung (optional). 2) Auswahlmenüs für **Art** (Börse/Messe, Treffen, Shop-Event, Workshop/Vortrag, Exkursion, Sonstiges), **Wiederholung** (einmalig/wöchentlich/monatlich/jährlich) und **Land**; Button **Weitere Angaben** für PLZ (Kartenpunkt in DACH), Enddatum (mehrtägig) und **Endzeit** (`HH:MM`; nur mit Startzeit, ohne Enddatum gilt der Starttag) und Link. 3) **Einreichen**. Erscheint **erst nach Freigabe** durch einen Admin (Betreiber bekommt eine PN). Nur **öffentliche** Veranstaltungsorte, keine Privatadressen. Wiederholungen werden als iCal-RRULE gespeichert (auch im ICS-Feed `/map/events.ics`). | `/event_add` |
| `/art` / `/sells`: Preis-Ampel & Saison | – | **Preis-Ampel:** jedes lagernde Angebot wird mit seinem **eigenen** Preis der letzten 12 Monate verglichen (gleiche Koloniegröße, gleiche Währung; `utils/price_signal.py`): 🟢 unteres Drittel der Spanne, 🟡 Mitte, 🔴 oberes Drittel. Keine Ampel bei weniger als 90 Tagen Historie oder ohne nennenswerte Preisbewegung (< 5 % bzw. 0,50). Angezeigt in `/sells`, `/art` und auf Art- und Händlerseite im Board. **Saison:** die Daten-Pipeline erfasst stündlich je Art die Zahl der Shops mit lagerndem Angebot (`species_stock_daily`, Maximum pro Tag; `utils/season.py`). Sobald ein volles Jahr erfasst ist, zeigen `/art` und die Artseite, in welchen Monaten die Art meist lagernd ist (Monat zählt ab 50 % der Tage, ganzjährig ab 80 % in jedem Monat). | – |
| KI-Chat auf dem Board | – | Schwebendes Chatfenster (💬 unten rechts) auf allen Board-Seiten außer der Karte, **nur für eingeloggte AAM-Mitglieder** (Login mit Discord). Gleiche KI, Werkzeuge, Modellauswahl und gleiches Tagesbudget wie im Discord; Folgefragen im laufenden Gespräch, „Neues Gespräch“ setzt zurück. Verläufe in `ai_chat_history` mit `channel_id = -1`, Löschung nach `AI_CHAT_CONVERSATION_TTL_HOURS`. Nur Text, keine Bilder. Schutz: CSRF-Token, Begrenzung `BOARD_AI_CHAT_PER_MIN`/`BOARD_AI_CHAT_PER_HOUR` je Mitglied, abschaltbar mit `BOARD_AI_CHAT=false`. Endpunkte `/chat/models`, `/chat/send` (im nginx-Proxy freigeben). | – |
| `/inat_verknuepfen` | `login` (dein iNat-Name; leer = offenen Code prüfen) | Verknüpft dein iNaturalist-Konto: Der Bot nennt einen Code (1 h gültig), den du vorübergehend in die Bio deines iNat-Profils schreibst, dann „Jetzt prüfen“. Erst danach zählen deine Beobachtungen im iNat-Kanal, auch frühere Posts. | `/inat_verknuepfen login:jonas_ants` |
| `/inat_statistik` | `jahr` (optional) | Deine iNat-Statistik, nur für dich sichtbar: Beobachtungen und Arten im Jahr und insgesamt, dein Platz, gefundene Arten. | `/inat_statistik` |
| `/inat_trennen` | – | Löst die iNat-Verknüpfung; deine Posts zählen dann nicht mehr. | `/inat_trennen` |
| `/schwarmflug` | `zeitraum` (optional: 48 Stunden, 1 Woche, 1 Monat; Standard 48 Stunden) | Was im gewählten Zeitraum im Schwarmflug-Kanal gemeldet wurde (Art und Regionen, höchstens 15 Arten, danach Hinweis auf die Karte), mit Link zum Schwarmflug-Radar. Nur für dich sichtbar. | `/schwarmflug zeitraum:1 Woche` |
| `/schwarmflug_vorlage` | `art` (Pflicht, Vorschläge), `region` (optional, Vorschläge) | Meldung nach der angepinnten Vorlage ausfüllen wie `/bewerten`: Teil 1 (Art, Datum und Uhrzeit, Ort, Temperatur, Wind), optional Teil 2 (Wetter, geschützt ja/nein, Zusatzinformationen), Vorschau, dann kommt die fertige Vorlage als eigene Nachricht ohne Codeblock zum Kopieren. Die Region wird als Rollen-Erwähnung eingesetzt. Der Bot postet nichts selbst. | `/schwarmflug_vorlage art:Lasius niger region:Bayern` |
| `/art` › „Als Bild posten“ | – | Unter jeder `/art`-Antwort ein Button, der eine **Artenkarte** (PNG: Preise heute/vor 3/vor 12 Monaten, Preisverlauf, Saison, Board-Link) in den Kanal postet. Dieselbe Karte gibt es auf der Artseite im Board als Download (`/art/<Art>/karte.png`, `utils/species_card.py`). | – |
| `/rueckblick` | `jahr` (optional) | Persönlicher **Jahresrückblick** (nur für dich sichtbar): eigene Bewertungen, Befehle, Benachrichtigungen, Erfolge. Nur vom **1. November bis 31. Januar** verfügbar (im Januar für das Vorjahr); außerhalb kommt ein Hinweis mit einem Ameisen-Fakt samt Quelle (`utils/ant_facts.py`). Abgeschlossene Jahre bleiben das ganze Jahr über abrufbar (`/rueckblick jahr:…`, auf dem Board als Kacheln, auch auf der Hinweisseite). Die Board-Seite `/rueckblick` folgt demselben Zeitfenster, zeigt ältere Jahre als Kacheln und eingeloggten Mitgliedern oben zusätzlich ihren persönlichen Teil. Am 31.12. um 23 Uhr postet der Bot den Community-Rückblick in `YEAR_REVIEW_CHANNEL_ID`. | `/rueckblick jahr:2026` |
| `/help` | – | Befehlsübersicht (lokalisiert in der eingestellten Sprache). Der **User-Teil ist immer öffentlich** im Kanal sichtbar. Der **Admin-Abschnitt** wird nur Mitgliedern mit „Nachrichten verwalten"/„Administrator" gezeigt und kommt separat **ephemer** (nur für sie sichtbar), damit er nicht öffentlich gepostet wird. *(`!help` als Textbefehl kann nicht ephemer antworten und zeigt daher nur den öffentlichen User-Teil.)* | `/help` |

### Nur Admin / Nachrichten verwalten

> Diese Befehle werden im Discord-Befehlsmenü (`/`) **nur Mitgliedern mit dem Recht „Nachrichten verwalten" oder „Administrator" angezeigt** – für normale Mitglieder tauchen sie gar nicht erst auf. Umgesetzt über Discords `default_member_permissions`; zusätzlich prüft weiterhin der interne Check `admin_or_manage_messages()` bei jeder Ausführung (die Sichtbarkeit ist nur ein Discord-*Default* und könnte serverseitig überschrieben werden). Zur einheitlichen Kennzeichnung tragen alle Admin-Befehle das Präfix **`🔒 [Admin]`** in ihrer Beschreibung. Discord bietet keine Möglichkeit, die Reihenfolge im Menü selbst festzulegen (immer alphabetisch) – durch das Ausblenden stören sie normale Nutzer aber ohnehin nicht mehr.

Die meisten Admin-Befehle sind zu **Gruppen** zusammengefasst, damit das Befehlsmenü übersichtlich bleibt (Discord erlaubt höchstens 100 Befehle): `/bot …` (Status, System, Statistik, Nutzer, Protokoll, Export, Angebote), `/review …` (offen, test, neu_verarbeiten), `/codes_admin …`, `/info_admin …`, `/event_admin …` sowie `/wartung aktion:…` für die einmal anzustoßenden Wartungsläufe. Umgesetzt in `cogs/admin_groups.py` (wird als letztes Cog geladen; die Befehle selbst bleiben unverändert in ihren Cogs und werden nur umgehängt).

| Befehl | Parameter | Beschreibung | Beispiel |
|--------|-----------|--------------|----------|
| `/wartung` | `aktion` (Hintergrund-Jobs / Shop-Daten / AntCheck-Daten jetzt abrufen / Karte / Bewertungen abgleichen / Rabattcodes scannen) | Wartungsläufe in **einem** Befehl: entspricht den früheren Einzelbefehlen `/run_jobs`, `/reloadshops`, `/grab_now`, `/map_refresh`, `/rescan` und `/codes_rescan` (Details siehe die jeweiligen Zeilen unten). „Karte“ erscheint nur mit `MAP_ENABLED`. | `/wartung aktion:Hintergrund-Jobs` |
| `/startup` | `language` (`de`/`en`/`eo`), `channel` (optional) | Bot-Kanal und Sprache für diesen Server festlegen. Muss einmalig pro Server aufgerufen werden. Ohne `channel` sind Befehle in allen Kanälen erlaubt. | `/startup language:de channel:#ameisen-bot` |
| `/bot status` | – | Zeigt die Anzahl der Bewertungen im Google Sheet, die verarbeiteten Reviews und die ausstehenden (🟡) Nachrichten, dazu eine **Gesundheits-Übersicht** (dieselben Checks wie die Status-Seite des Boards: Discord, Datenbanken, KI-Chat, iNaturalist-API, Hintergrund-Jobs, Cronjobs; nur Auffälligkeiten einzeln) und die Größe der Datenbanken. | `/bot status` |
| `/review offen` | – | Listet alle ausstehenden Nachrichten mit Message-ID, Grund und kurzem Nachrichtenausschnitt. | `/review offen` |
| `/review test` | `text` | KI-Parser mit einem frei eingegebenen Bewertungstext testen (ohne Sheet-Eintrag). Zeigt das von der KI extrahierte JSON. | `/review test text:🛒 Shop: Antstore, Messor barbarus, 9/10` |
| `/wartung aktion:Bewertungen abgleichen` | – | Gleicht die letzten 90 Tage Discord-History manuell mit dem Google Sheet ab. Nützlich nach manuellen Sheet-Korrekturen oder Bot-Ausfällen. | `/wartung aktion:Bewertungen abgleichen` |
| `/review neu_verarbeiten` | `ids` (Leerzeichen- oder kommagetrennte Message-IDs) | Bewertungsnachricht(en) neu verarbeiten. Mehrere IDs werden zu einem einzigen Sheet-Eintrag zusammengeführt (für geteilte Nachrichten). | `/review neu_verarbeiten ids:1176542880 1176542995` |
| `/bot export` | `user_id` (optional) | Ohne Parameter: alle DB-Tabellen als JSON-Datei (Admin-Debug, max. 500 Zeilen/Tabelle). Mit `user_id`: alle gespeicherten Daten des Users als JSON per DM (DSGVO-Auskunft). | `/bot export user_id:123456789012345678` |
| `/rueckblick_post` | `posten` (Ja/Nein) | Community-Jahresrückblick als Vorschau anzeigen oder sofort in `YEAR_REVIEW_CHANNEL_ID` posten (sonst automatisch am 31.12. um 23 Uhr). | `/rueckblick_post posten:False` |
| `/export_chat` | `channel` (ID, Pflicht), `von`/`bis` (`JJJJ-MM-TT`, optional, `bis` inklusive), `reaktionen_detail` (optional, Standard aus) | Exportiert einen **kompletten Channel/Thread** (optional im Datumsbereich) als **umfangreiche JSON** und liefert sie als **Datei-Download in der ephemeren Antwort**. Erfasst pro Nachricht Autor, Zeitstempel (erstellt/bearbeitet), Inhalt, **Anhänge inkl. Bild-Links**, Embeds, Sticker, **Reaktionen** (Emoji + Anzahl; mit `reaktionen_detail:true` auch **wer** reagiert hat – langsam bei großen Channels), Antwort-/Referenzbezug, Mentions und Thread-Info. Ohne Zeitraum wird **alles** exportiert. Bei Überschreitung des Server-Upload-Limits wird automatisch **gzip** komprimiert (`.json.gz`). Nicht abrufbar (Discord-API): gelöschte Nachrichten, frühere Bearbeitungsversionen, „gelesen von". | `/export_chat channel:123… von:2026-07-01 bis:2026-07-31` |
| `/bot stats` | – | Benachrichtigungsstatistiken: aktive, abgeschlossene, abgelaufene und gelöschte Benachrichtigungen sowie die Top-5-gesuchten Arten. | `/bot stats` |
| `/bot system` | – | Systemstatus: **laufende Bot-Version**, Uptime, Server-/Nutzerzahl, DB-Integrität, Gesamtzahl Benachrichtigungen, Alter der `shops_data.json`, Latenz, CPU- und RAM-Auslastung, Betriebssystem. | `/bot system` |
| `/wartung aktion:Shop-Daten` | – | `shops_data.json` sofort neu einlesen und DB aktualisieren (ohne `average_rating` und `url_override` zu überschreiben). Holt **keine** neuen Daten von AntCheck – zeigt aber den **Datenstand** (`_meta.fetched_at`) samt Alter an und warnt, wenn die Daten älter als 2 Std. sind (Grabber-Cron prüfen). | `/wartung aktion:Shop-Daten` |
| `/wartung aktion:AntCheck-Daten jetzt abrufen` | – | Startet den **Grabber sofort** (statt auf den stündlichen Cron zu warten) – mit demselben venv-Python und User wie der Bot (`aam`), Timeout `GRABBER_TIMEOUT` (Standard 600 s). Danach werden Shop-Daten neu geladen und Daten-Pipeline (Preis → Arten) sowie Verfügbarkeits-Check direkt ausgeführt, sodass DMs sofort rausgehen. Läuft gerade der Cron-Grabber, wird abgebrochen (Lock-Datei, siehe [Grabber](#grabber)). Nützlich, wenn AntCheck einen Datenfehler behoben hat. | `/wartung aktion:AntCheck-Daten jetzt abrufen` |
| `/uncanonical` | – | Listet alle **Nicht-Merch-Angebote ohne `canonical_species`** (Artname weder exakt noch per Tippfehler-Fallback der Artenliste zuordenbar – also unbekannte Arten oder Tippfehler > 1 Editierschritt). Je Artname gebündelt mit Anzahl und betroffenen Shops; lange Listen als `uncanonical.txt`. Hilft, Datenlücken/Shop-Tippfehler aufzuspüren. | `/uncanonical` |
| `/shopmapping add` | `external`, `shop_id` | Externen Shopnamen (z.B. aus Discord-Review) dauerhaft einer internen Shop-ID zuordnen. | `/shopmapping add external:Antstore.de shop_id:2` |
| `/shopmapping show` | – | Alle gespeicherten Shop-Name-Mappings anzeigen. | `/shopmapping show` |
| `/shopmapping remove` | `external` | Mapping löschen. | `/shopmapping remove external:Antstore.de` |
| `/shopurl set` | `shop_id`, `url` | Manuelle URL für einen Shop setzen. Überschreibt die API-URL dauerhaft und überlebt stündliche Shop-Reloads. Nützlich wenn die API eine falsche Domain liefert. | `/shopurl set shop_id:2 url:https://antstore.net` |
| `/shopurl clear` | `shop_id` | Manuelle URL-Override entfernen – API-URL wird wieder genutzt. | `/shopurl clear shop_id:2` |
| `/shopurl list` | – | Alle aktiven URL-Overrides anzeigen. | `/shopurl list` |
| `/ai_reset` | `user` (optional) | KI-Chat Budget für einen bestimmten User (heute) oder global zurücksetzen. Ohne `user`-Angabe wird das globale Tagesbudget freigegeben (nur Betreiber `BOARD_OWNER_ID`; der Verbrauch zählt weiter für Monat und Jahr). | `/ai_reset user:@Mitglied` |
| `/ai_prompt` | – | Aktuell geladenen System-Prompt des KI-Chats anzeigen – in der eingestellten Sprache des ausführenden Users. | `/ai_prompt` |
| `/codes_admin setzen` | `code`, `status` (`valid` / `invalid` / `auto`), `shop` (optional) | Einen Rabattcode manuell als **immer gültig**, **ungültig** oder zurück auf **automatisch** (Datumslogik) setzen. Ohne `shop` werden alle Einträge mit diesem Code aktualisiert, sonst nur die des angegebenen Shops. | `/codes_admin setzen code:ANT10 status:valid shop:Antstore` |
| `/codes_admin datum` | `code`, `gueltig_bis` (`JJJJ-MM-TT`/`TT.MM.JJJJ` oder `-` zum Löschen), `gueltig_ab` (optional), `shop` (optional) | Gültigkeitsdatum eines Rabattcodes nachträglich anpassen (z. B. wenn die KI ein Enddatum falsch/gar nicht erkannt hat). Ohne `shop` werden alle Einträge mit diesem Code aktualisiert. | `/codes_admin datum code:ANT10 gueltig_bis:31.12.2026` |
| `/codes_admin bearbeiten` | `code` (Ziel), optional: `neuer_code`, `neuer_shop`, `shop_url`, `rabatt`, `mindestbestellwert`, `gueltig_ab`, `gueltig_bis`, `dauerhaft`, `status`, `shop` (Ziel-Filter) | **Beliebige** Felder eines Rabattcodes in einem Befehl anpassen (Obermenge von `/codes_admin setzen` + `/codes_admin datum`). Nur die angegebenen Optionen werden geändert; Textfelder lassen sich mit `-` leeren, Datumsfelder mit `-` löschen. Ohne `shop` werden alle Einträge mit diesem Code aktualisiert. | `/codes_admin bearbeiten code:ANT10 rabatt:15% mindestbestellwert:50€ gueltig_bis:31.12.2026 dauerhaft:false` |
| `/wartung aktion:Rabattcodes scannen` | – | Rabattcode-Kanal nach noch nicht gescannten Nachrichten durchsuchen (z. B. nachdem der Bot offline war). Bereits gescannte Nachrichten werden übersprungen. | `/wartung aktion:Rabattcodes scannen` |
| `/info_admin anlegen` | `name`, `beschreibung` (optional), `nur_admin` (optional) | Info-Eintrag anlegen. Der Text wird in einem **mehrzeiligen Popup (Modal)** eingegeben – Markdown/Zeilenumbrüche werden 1:1 übernommen. `beschreibung` erscheint als Hinweis in der `/info`-Autocomplete (als `name — Beschreibung`). `nur_admin:true` = nur für Admins nutzbar (Antwort dann ephemer). Ausgabe automatisch als Embed ab 1000 Zeichen. | `/info_admin anlegen name:regeln beschreibung:Serverregeln` |
| `/info_admin bearbeiten` | `name` (Autocomplete), `nur_admin` (optional) | Info-Eintrag bearbeiten (Text im Modal, vorausgefüllt; Nur-Admin-Flag optional ändern). | `/info_admin bearbeiten name:regeln` |
| `/info_admin löschen` | `name` (Autocomplete) | Info-Eintrag löschen. | `/info_admin löschen name:regeln` |
| `/info_admin quelltext` | `name` (Autocomplete) | Quelltext eines Info-Eintrags als Codeblock anzeigen (ephemer). | `/info_admin quelltext name:regeln` |
| `/bot protokoll` | `user_id` (Pflicht), `period` (optional: `1m`/`1h`/`1d`/`1w`) | Befehls-Nutzungsprotokoll eines Users aus der `command_log`-DB anzeigen (jüngste zuerst, max. 100, ephemeral). Ohne `period` alle vorhandenen Einträge (im Rahmen der 12-Monats-Retention), sonst nur das Zeitfenster. Sensible Parameter bleiben ausgeblendet. | `/bot protokoll user_id:123456789012345678 period:1d` |
| `/wartung aktion:Hintergrund-Jobs` | – | Stößt **alle Hintergrund-Jobs einmalig sofort** an (unabhängig vom Zeitplan) und meldet je Job Erfolg/Fehler + Dauer (ephemeral). Nützlich direkt nach Deploy/Neustart, um nicht auf den nächsten uhr-ausgerichteten Lauf zu warten. Umfasst u. a. die Daten-Pipeline (Shop-Reload → Preis → Arten), Verfügbarkeits-Check, Shop-Bewertungs-Sync, DB-Optimierung, Command-Log-Flush/-Cleanup und die KI-Chat-Wartung. **Ausgenommen** ist bewusst der Wochen-Digest (fester Montags-Versand). | `/wartung aktion:Hintergrund-Jobs` |
| `/bot nutzer` | – | Listet **alle Nutzer, die den Bot je genutzt haben** (ID → Name), ephemeral. Quelle ist die Union **aller** User-Tabellen (Einstellungen, Benachrichtigungen, Preis-/Arten-Beobachtungen, KI-Chat, Erfolge, Digest, Command-Log u. a.) – nicht nur das Command-Log. Namen werden über den Server-Cache bzw. die Discord-API aufgelöst; wer den Server verlassen hat, wird als solcher markiert, nicht mehr auflösbare IDs entsprechend. | `/bot nutzer` |
| `/shopmap set` | `identifier`, `url` | Ordnet einen Shop-Text aus einer Bewertung einer Shop-URL zu (schreibt `shop_mapping.csv`, aktualisiert den Live-Cache) → löst ein 🟡 auf. | `/shopmap set identifier:Home of Insects url:home-of-insects.com` |
| `/shopmap list` | – | Alle Shop-Zuordnungen anzeigen (inkl. noch offener). | `/shopmap list` |
| `/shopmap remove` | `identifier` | Eine Shop-Zuordnung entfernen. | `/shopmap remove identifier:Home of Insects` |
| `/event_admin offen` | – | **Halter-Karte:** offene Event-Vorschläge (Status `pending`) mit ID auflisten (ephemeral). | `/event_admin offen` |
| `/event_admin freigeben` | `event_id` | **Halter-Karte:** einen eingereichten Termin **freigeben** (erscheint danach öffentlich auf der Karte/im ICS-Feed). | `/event_admin freigeben event_id:3` |
| `/event_admin ablehnen` | `event_id`, optional `reason` | **Halter-Karte:** einen eingereichten Termin **ablehnen**; die einreichende Person bekommt eine PN (mit Grund, falls angegeben). | `/event_admin ablehnen event_id:3 reason:Doppelt` |
| `/event_admin absagen` | `event_id`, `date` (`JJJJ-MM-TT`) | **Halter-Karte:** bei einem **Serien-Termin** ein einzelnes Vorkommen **absagen** (EXDATE; wirkt auf Karte, Agenda und ICS-Feed). | `/event_admin absagen event_id:3 date:2026-12-06` |
| `/event_admin bearbeiten` | `event_id` (Ziel), optional: `title`, `date`, `time` (`-`=ganztägig), `end_date` (`-`=löschen), `end_time` (`HH:MM`, `-`=löschen), `location`, `country`, `plz`, `url` (`-`), `etype`, `recurring`, `description` (`-`), `status` | **Halter-Karte:** beliebige Felder eines eingereichten/aktiven Events anpassen (nur angegebene ändern; Koordinaten/Wiederholung werden bei Bedarf neu berechnet). | `/event_admin bearbeiten event_id:3 time:- location:Messe Dornbirn status:approved` |
| `/wartung aktion:Karte` | – | **Halter-Karte:** Geodaten (Leaflet, geoBoundaries-Umrisse, GeoNames-PLZ) sofort neu laden. | `/wartung aktion:Karte` |

### Beispiele für umfangreiche Befehle

Die Befehle mit vielen Optionen hier mit mehreren typischen Aufrufen und der jeweiligen Wirkung.

**`/notification` – Verfügbarkeitsbenachrichtigung**

```text
/notification species:Messor barbarus
→ Meldet per DM, sobald Messor barbarus irgendwo lieferbar ist.

/notification species:Messor barbarus regions:de,at
→ Wie oben, aber nur Shops aus Deutschland und Österreich.

/notification genus:Camponotus regions:eu
→ ALLE Camponotus-Arten; regions:eu wird automatisch auf alle EU-Ländercodes aufgelöst.

/notification genus:Camponotus exclude_species:Camponotus ligniperda
→ Ganze Gattung beobachten, aber C. ligniperda ausnehmen (exclude_species wirkt nur bei genus).

/notification species:Lasius niger swiss_only:true
→ Nur Shops, die in die Schweiz liefern (automatische CH-Shops + manuelle CH-Liste).

/notification species:Atta sexdens force:true
→ Legt die Benachrichtigung auch an, wenn die Art aktuell in keiner Shop-Liste vorkommt.
```

**`/track_price` – Preisbeobachtung** *(interaktiv über Dropdowns)*

```text
/track_price species:Oecophylla smaragdina
→ Öffnet das Shop-Dropdown. Erste Option „Alle Shops beobachten" = shopübergreifende
  Arten-Beobachtung (Preisänderungen + Neuerscheinungen). Alternativ ein einzelner Shop
  mit Mehrfach-Produktauswahl. Der aktuelle Preis wird als Baseline gespeichert.

/track_price species:Camponotus
→ Gattung statt Einzelart: Beobachtung greift für alle Camponotus-Produkte.
```

**`/codes` & `/codes_admin setzen` – Rabattcodes**

```text
/codes
→ Zeigt nur aktuell gültige Codes (ein Eintrag pro Shop+Code).

/codes show_expired:true
→ Zusätzlich abgelaufene (⌛) und manuell deaktivierte (🚫) Codes.

/codes_admin setzen code:ANT10 status:valid
→ Markiert ANT10 in ALLEN Shops als dauerhaft gültig (ohne shop = alle Einträge).

/codes_admin setzen code:ANT10 status:invalid shop:Antstore
→ Nur den Eintrag bei Antstore ungültig setzen.

/codes_admin setzen code:ANT10 status:auto
→ Zurück auf automatische Datumslogik (Gültigkeit nach Enddatum).
```

**`/export` – Daten-Export**

```text
/export
→ Alle DB-Tabellen als JSON-Datei (Admin-Debug, max. 500 Zeilen pro Tabelle).

/export user_id:123456789012345678
→ DSGVO-Auskunft: alle zu diesem User gespeicherten Daten als JSON per DM.
```

**`/startup` – Server-Einrichtung**

```text
/startup language:de
→ Sprache Deutsch; Befehle sind in allen Kanälen erlaubt.

/startup language:en channel:#ant-bot
→ Sprache Englisch; Befehle nur noch im Kanal #ant-bot nutzbar.
```

**`/shopurl` – URL-Overrides**

```text
/shopurl set shop_id:2 url:https://antstore.net
→ Setzt eine feste URL für Shop 2; überlebt die stündlichen Shop-Reloads.

/shopurl clear shop_id:2
→ Entfernt den Override – die API-URL wird wieder verwendet.
```

**`/sells` – Angebote einer Art/Gattung vergleichen**

```text
/sells species:aethiops
→ Findet alle Arten, deren Name „aethiops" enthält. Gibt es Treffer für mehrere
  Arten, aber nur für manche Angebote, wird das genannt. Pro Art: Quelle
  (antcheck.info), Versand-Disclaimer, dann je Shop (mit Länderflagge) Produkttitel
  + Preis in Originalwährung, bei Nicht-EUR zusätzlich die EUR-Umrechnung.

/sells species:Lasius flavus
→ Konkrete Art statt Teilname.

/sells species:Camponotus
→ Ganze Gattung: alle lagernden Camponotus-Angebote über alle Shops.

/sells species:Messor barbarus country:de
→ Nur Angebote aus Shops mit Ländercode „de". Ist dort nichts lagernd (oder die
  Art gar nicht im Angebot), nennt die Antwort die Region und zählt gegen, wie
  viele lagernde Angebote mit Preis es ohne Regionsfilter gibt, mit Länderflaggen,
  oder sagt, dass es auch dann nichts gibt.
```

> Es werden ausschließlich **lebende Ameisen** angezeigt. Merchandise/Präparate
> (Sticker, Aufkleber, Poster, Präparate usw.), die manche Shops in AntCheck unter
> derselben „ants"-Kategorie führen, werden herausgefiltert – analog zur
> Benachrichtigungs-Logik, die ebenfalls nur echte Kolonien berücksichtigt. Das
> Gleiche gilt für `/offers`.

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Hintergrundaufgaben

| Task | Intervall | Beschreibung |
|------|-----------|-------------|
| Verfügbarkeitsprüfung | alle 5 Minuten | Prüft alle `active`-Benachrichtigungen gegen `shops_data.json` |
| Preis-Check Einzelprodukte | alle ~65 Minuten | Vergleicht aktuelle Preise aus `price_history.db` mit gespeicherten Baselines; sendet DM bei Preisänderung |
| Arten-Beobachtung alle Shops | alle ~67 Minuten | Prüft alle Arten-Beobachtungen shopübergreifend; sendet DM bei Preisänderung (pro Variante) und neuen Varianten; neue Produkte werden still zur Baseline hinzugefügt |
| Entfallene Varianten (Sammel-DM) | täglich 10:00 (Berliner Zeit) | Verschickt die über den Tag gesammelten „nicht mehr verfügbar"-Varianten der Arten-Beobachtungen als eine Übersicht |
| Shop-Daten-Reload | stündlich | Liest `shops_data.json` neu, schreibt Shops in DB (ohne `average_rating` und `url_override` zu überschreiben) |
| Shop-Ratings-Sync | alle 48 Stunden | Liest AAM-Bewertungen aus Google Sheet „Händler A-Z": erst Domain-Exact-Match, dann Fuzzy-Fallback ≥81 % |
| Abgelaufene Benachrichtigungen | täglich | Markiert Benachrichtigungen >365 Tage als `expired` und sendet Abschluss-DM (Zustellung wird geloggt) |
| Aufbewahrungsfristen | täglich 04:17 (Berliner Zeit) | `utils/retention.py`: Befehls-Ereignisse > 365 Tage werden zusammengefasst (Erfolge bleiben), gelöscht werden Angebots-Alarm-Merker > 90 Tage, Angebots-Alarm-Nachrichten > 180 Tage, zurückgestellte Angebots-Alarme > 30 Tage, Rabattcode-Scans > 365 Tage, KI-Tageskosten > 2 Jahre, Geocode-Cache > 180 Tage, abgeschlossene Board-Störungen > 1 Jahr, Prognose-Laufvermerke > 30 Tage sowie verwaiste „gesehen“-Merker (Arten-/Varianten-Beobachtung und Produkte ohne aktive Benachrichtigung) und Board-Hinweise ohne Eintrag. Pausierte Angebots-Alarme (⏸️), die 30 Tage nicht freigegeben wurden, werden gelöscht; das steht als Warnung im Log |
| Rückfragen ablaufen lassen | alle 30 Minuten | Offene 👍/🔄-Rückfragen nach Verfügbarkeits-PNs nach 48 h schließen |
| Konto-Löschung nachholen | alle 30 Minuten | Bereiche, deren Löschung fehlschlug, erneut löschen |
| Bewertungs-Löschung nachholen | alle 15 Minuten | Sheet-Zeilen gelöschter Bewertungen leeren, wenn es beim ersten Mal nicht ging |
| DB-Wartung (ANALYZE, VACUUM bei Bedarf) | sonntags 04:41 (Berliner Zeit); war der Bot sonntags aus, am nächsten Tag um 04:41 nachgeholt (auch nach mehreren verpassten Sonntagen) (letzter Lauf in `bot_flags.db_optimize_last`) | `ANALYZE`; `VACUUM` (sperrt die Datenbank kurz) nur, wenn mehr als 20 % der Datei frei sind; ist die Datenbank gerade belegt, wird es übersprungen und nächste Woche erneut versucht |
| Datenbank-Backup | täglich 03:30 (Berliner Zeit) | Sichert `antcheckbot.db`, `board.db` und `price_history.db` per SQLite-Backup-API (konsistent auch während geschrieben wird, danach `quick_check`) nach `data/backups/JJJJ-MM-TT/`. **Höchstens 7 Tage** werden behalten. Läuft **nur, wenn danach mindestens 2 GB frei bleiben** (vorher geschätzt, nachher geprüft) – sonst übersprungen und als gelbe Kachel auf der Statusseite gemeldet. Manuell: `/wartung aktion:Hintergrund-Jobs`. Wiederherstellen: Bot stoppen, gewünschte Datei aus dem Tagesordner nach `data/` kopieren, Bot starten. |
| Bot-Status | alle 2 Minuten | Rotierender Discord-Status mit Ameisen-Sprüchen (20 Quotes), jeweils mit der Bot-Version davor (z. B. `v0.1.0 · …`) |
| AI-Chat Konversations-Cleanup | alle 6 Stunden | Löscht abgelaufene Konversationshistorien (>24h TTL) |
| AI-Chat Shop-Daten-Refresh | alle 6 Stunden | Liest die Tabs „Übersicht", „Händler A-Z", „Prüfung" (Kategorien) und „Close" (inaktive Shops) aus Google Sheet und aktualisiert den System-Prompt-Anhang |
| Wochen-Digest | montags 09:00 (Berliner Zeit) | DM an Opt-in-Abonnenten: Preisstürze (7 Tage), neue Arten & neue Shops |
| Halter-Karte: Wartung | täglich (nur `MAP_ENABLED`) | Gleicht Karteneinträge gegen die Guild-Mitgliedschaft ab (entfernt Ausgetretene) und steuert die **jährliche Bestätigung**: nach `MAP_REMIND_MONTHS` Erinnerungs-PN, nach `MAP_DELETE_MONTHS` ohne Reaktion Löschung + Info-PN |
| Halter-Karte: Event-Cleanup | täglich (nur `MAP_ENABLED`) | Entfernt vergangene **Einmal-Events** (ohne RRULE); Serien bleiben bis zu ihrem Ende |
| Halter-Karte: Geodaten-Refresh | alle `MAP_GEODATA_REFRESH_DAYS` Tage (nur `MAP_GEODATA_AUTO`) | Lädt via `utils/map_geodata.py` **vollautomatisch** Leaflet, die GeoJSON-Umrisse (geoBoundaries ADM1, fester Stand `GEOBOUNDARIES_COMMIT` in `utils/map_geodata.py`) und baut `data/plz_dach.csv` aus den GeoNames-PLZ-Dumps; danach wird der PLZ-Datensatz neu geladen. Kein externes Tool/cron nötig. Manuell: `/wartung aktion:Karte` (Admin). |

> Zusätzlich löscht ein `on_member_remove`-Listener den Karteneintrag **sofort**, wenn jemand den Server verlässt.

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Grabber

Eigenständiges Skript, das **nicht** Teil des Bots ist und separat läuft. Lädt Shops, Produkte und Varianten von der AntCheck API v2 in drei Schritten:

1. `GET /api/v2/ecommerce/shops?online=true&crawler_active=true` → alle aktiven Shops
2. `GET /api/v2/ecommerce/products?shop_id={id}&product_type=ants` → Produkte pro Shop
3. `GET /api/v2/ecommerce/variants?limit=-1` → **alle Varianten global**, nach `product_id` gruppiert und dem jeweiligen Produkt zugeordnet

Ergebnis wird atomar als `shops_data.json` geschrieben (`.json.tmp` → rename). Ein **manueller Sofort-Abruf** ist per `/wartung aktion:AntCheck-Daten jetzt abrufen` möglich (gleicher Grabber, gleiche venv, gleicher User); gleichzeitige Läufe verhindert eine Lock-Datei (`data/grabber.lock`, Exit-Code `75` beim zweiten Lauf). Jedes Produkt trägt zusätzlich ein Feld `variants` (Liste mit `title`, `description`, `price`, `currency_iso`, `url`, `in_stock`, `is_active`) – dadurch stehen die Einzelpreise pro Variante **allen** Bot-Funktionen zur Verfügung (aktuell genutzt von `/sells`; `min_price`/`max_price` pro Produkt bleiben als Zusammenfassung erhalten). Fällt der Varianten-Endpoint aus, bleibt `variants` leer und alle Funktionen arbeiten wie bisher auf Produkt-Ebene weiter. Ist die **Artenliste** (siehe unten) vorhanden, schreibt der Grabber je Produkt außerdem `canonical_species` – den aus dem (oft verrauschten) `species`-Feld extrahierten, **AntCat-akzeptierten** Artnamen (Synonyme aufgelöst) bzw. `null`, wenn nichts Bekanntes erkannt wurde. **Klammer-Inhalte** werden bewusst **nicht** entfernt, da manche Shops die echte Art in Klammern schreiben (z. B. „Lesser Red Carpenter Ant (Camponotus decipiens)" → „Camponotus decipiens"); reine Kommentare in Klammern („(Tococa)", „(helle Variante)") ergeben kein bekanntes Binomen und schaden daher nicht. Die **Gattungs-Fuzzy** (verschriebene Gattung) übernimmt einen Treffer nur, wenn dabei eine **echte Art** herauskommt oder ein `sp.` vorlag – so werden Nicht-Arten wie „Lesser Red Carpenter Ant" oder „Formicarium" **nicht** fälschlich zu Gattungen. Bestimmungs-Qualifier und Commerce-/Kasten-Wörter (`cf.`, `aff.`, `colony`, `queen`, `workers`, `starter`, `kit` … – alle gegen den Katalog als Nicht-Epitheton geprüft, `major`/`minor` bleiben als echte Epitheta erhalten) werden als eigenständige Token entfernt, sodass z. B. „Lasius cf. niger" zu „Lasius niger" kanonisiert wird und „Pheidole colony" korrekt zur Gattung „Pheidole" statt fälschlich zu einer ähnlich klingenden Art wird. **`sp.`/`spp.`** (Art *unbestimmt*) unterbindet die Art-Bestimmung ganz – dann wird nur die **Gattung** gesetzt (kein Epitheton geraten); `cf.`/`aff.` meinen dagegen eine konkrete Art und werden normal aufgelöst. Ist die **Gattung selbst** verschrieben, wird sie – analog zum Epitheton – per **Fuzzy** (Damerau ≤ 2, eindeutig nächste Gattung, ab 5 Zeichen) auf die nächste bekannte Gattung korrigiert und die Art darin bestimmt (z. B. „Tetramoirum caespitum" → „Tetramorium caespitum"). Lässt sich **kein** Binomen bestimmen (unbestimmte/mehrdeutige Art oder reines „Camponotus sp."), aber die **Gattung** ist bekannt, wird als **Gattungs-Fallback** wenigstens der akzeptierte **Gattungsname** gesetzt (z. B. „Camponotus"). `null` bleibt nur, wenn nicht einmal die Gattung erkannt wird. Das Roh-`species`-Feld bleibt unangetastet und zeigt weiterhin `cf.`/`sp.`/`aff.`, die Unsicherheit ist also weiter sichtbar. Findet die exakte Zuordnung nichts, greift ein **konservativer Tippfehler-Fallback** für Tippfehler im **Shop-eigenen** Artnamen: die Gattung muss exakt eine bekannte Gattung sein, das Epitheton (≥ 4 Zeichen) darf höchstens **zwei Editierschritte** vom akzeptierten Epitheton abweichen – Ersetzen, Einfügen, Löschen **oder Nachbar-Dreher** (Damerau/OSA-Distanz ≤ 2) – und korrigiert wird nur auf den **eindeutig nächsten** Treffer. **Schutz vor Art-Verwechslung:** Ist das Shop-Epitheton **selbst ein im Katalog akzeptiertes Epitheton** (nur in einer *anderen* Gattung), wird es **nicht** auf eine fremde Art umgebogen – erlaubt bleibt dann nur eine reine Endungs-/Gender-Variante (gemeinsamer Präfix ≥ Länge − 2, z. B. `niger→nigra`). So bleibt etwa „Camponotus chinensis" unangetastet (`chinensis` ist eine echte Art anderer Gattungen), statt fälschlich zu „chilensis" zu werden. So werden z. B. „Monomorium chiense/chiensa" → „Monomorium chinense", „Lasius nigar/nigre" → „Lasius niger" korrigiert, ohne über Gattungsgrenzen hinweg zu raten (jede Korrektur inkl. Distanz erscheint im Grabber-Log; teilen sich zwei Arten die kleinste Distanz → keine Korrektur). Dadurch finden `/sells` und `/notification` solche Angebote trotz Shop-Tippfehler. Für Fälle, die der Automatik nicht sicher gelingen (mehrdeutige Tippfehler oder bekannte Fehlzuordnungen), gibt es im Grabber eine kleine **manuelle Override-Map** (`_OVERRIDES`): ein Eintrag kann eine Korrektur **erzwingen** (z. B. das bestätigte „monomorium chiense" → „Monomorium chinense", das per Distanz mehrdeutig zu „chilense" wäre) oder eine Fuzzy-Korrektur **blocken** (bleibt `null`). Verbleibende, nicht zuordenbare Artnamen (unbekannte Arten oder > 2 Editierschritte) lassen sich per Admin-Befehl **`/uncanonical`** auflisten.

### Artenliste & Namensprüfung (AntCat)

Eine optionale lokale Ameisen-Artenliste ermöglicht **Namensprüfung**, **Tippfehler-Vorschläge** und **Synonym-Auflösung**. Quelle ist die [AntCat REST API](https://antcat.org/api_docs) (`antcat.org/v1`) – die maßgebliche taxonomische Autorität für Ameisen (Formicidae). Anders als der allgemeine GBIF-Backbone ist AntCat bei Gültig/Synonym aktuell (z. B. **Camponotus ligniperda**, **Neoponera apicalis**). Der Generator zieht alle Taxa und baut daraus akzeptierte Arten, Gattungen und die **Synonym→akzeptiert**-Zuordnung (über `current_taxon_id`).

Erzeugung (einmalig/gelegentlich auf dem Server, Netzzugang nötig):

```
python3 tools/build_ant_species.py      # schreibt data/ant_species.json
```

Nutzung im Bot: Bei `/sells`, `/track_price` und `/notification` wird der eingegebene Gattungs-/Artname vor der Verarbeitung geprüft:

- **Tippfehler** → der Bot **korrigiert nicht selbst**, sondern nennt die richtige Schreibweise („meintest du **Camponotus nicobarensis**?") und bricht ab.
- **Synonym/veralteter Name** → Hinweis auf den akzeptierten Namen (z. B. `Iridomyrmex humilis` → **Linepithema humile**).
- **Unbekannt** → Hinweis, Schreibweise zu prüfen.
- Mit `force: True` wird die Prüfung übersprungen (für Handelsnamen/sehr neue Arten, die (noch) nicht im Katalog stehen).

**Synonym-Vereinheitlichung überall:** `/sells`, `/notification` und `/track_price` matchen Shop-Angebote gegen **Rohname UND `canonical_species`** und lösen zusätzlich den Suchbegriff bzw. die gespeicherte Beobachtung auf den akzeptierten Namen auf. Dadurch findet/beobachtet man eine Art unabhängig davon, ob der Shop den aktuellen oder einen veralteten Namen führt (z. B. Suche „Neoponera apicalis" trifft auch ein als „Pachycondyla apicalis" gelistetes Angebot). Das gilt auch für **bestehende** Beobachtungen/Notifications (Kanonisierung zur Laufzeit, keine DB-Migration nötig). Einzelprodukt-Trackings laufen über die Produkt-ID und sind ohnehin unberührt.

Fehlt `data/ant_species.json`, ist die Prüfung **inaktiv** – alle Eingaben werden dann unverändert akzeptiert und das Matching fällt automatisch auf den Rohnamen zurück (kein Feature-Bruch). Die Datei ist gitignored und wird auf dem Server erzeugt (analog `shops_data.json`).

Außerdem schreibt der Grabber aktuelle Preisdaten in `price_history.db` – Tabelle `product_price_history` (Produkt-min/max) und `variant_price_history` (Einzelpreis pro Variante). Diese Datei wird vom Bot für das Preis-Tracking gelesen (read-only).

**Empfohlener Cron-Job (stündlich):**

```cron
0 * * * * cd /opt/discord-bot && .venv/bin/python grabber.py >> /var/log/grabber.log 2>&1
```

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Datenbank

> **Datenordner:** Alle Laufzeitdaten liegen zentral in **`data/`** – `antcheckbot.db`, `board.db`, `price_history.db`, `shops_data.json`, `shop_mapping.csv` und `ant_species.json`. Über die Env-Variable `DATA_DIR` verlegbar (`DATA_DIR=.` behält das alte Root-Layout). Beim Start werden vorhandene Dateien aus dem alten Root-Layout **automatisch nach `data/` migriert** (idempotent, inkl. SQLite-`-wal`/`-shm`; nur wenn das Ziel noch fehlt) – kein manuelles Verschieben nötig. Der Ordner ist gitignored.

### `antcheckbot.db` (Bot-Datenbank)

SQLite-Datei (in `data/`), wird beim Start automatisch angelegt. Wichtige Tabellen:

| Tabelle | Inhalt |
|---------|--------|
| `shops` | Shopdaten: ID, Name, Land, URL, AAM-Bewertung, manuelle URL-Override |
| `notifications` | Benachrichtigungen mit Status (active / completed / expired / failed / pending_feedback) |
| `user_settings` | Sprache pro User |
| `server_settings` | Bot-Kanal + Sprache pro Server |
| `server_info` | Server-Metadaten: Name, Mitgliederzahl, Erstelldatum, Icon-/Splash-/Banner-URL, Beschreibung (beim Join/Update aktualisiert) |
| `user_shop_blacklist` | Blacklisted Shops pro User |
| `shop_name_mappings` | Externer Shopname → interne Shop-ID (für Review-Bot) |
| `ch_delivery_shops` | Shops die nach CH liefern (manuell hinzugefügt; `approved=0` = Vorschlag wartet auf Freigabe) |
| `notification_feedback` | Offene Rückfragen 👍/🔄 nach Verfügbarkeits-PNs (übersteht Neustarts, läuft nach 48 h ab) |
| `account_delete_retry` | Konto-Löschungen, die nicht vollständig geklappt haben (werden alle 30 Minuten wiederholt, höchstens 50-mal; eine neue Löschanfrage setzt den Zähler zurück; Einträge mit unbekanntem Bereich werden mit Fehler im Log entfernt; aufgegebene Einträge bleiben als Nachweis stehen, bis du sie von Hand erledigst; ist bei der Datenauskunft der Discord-Name nicht abrufbar, gilt der Rabattcode-Teil als unvollständig, und der Admin-Export nennt unvollständige Bereiche; scheitert auch der letzte Versuch, kommt eine PN an den Betreiber) |
| `user_event_summary` | Zusammenfassung von Befehls-Ereignissen, die älter als 365 Tage sind (für Erfolge) |
| `review_delete_retry` | Gelöschte Bewertungen, deren Sheet-Zeile noch nicht geleert werden konnte |
| `server_user_mappings` | User → Server-Zuordnung (für DM-Fallback) |
| `user_seen_products` | Bereits gemeldete Produkt-IDs (Deduplizierung) |
| `user_price_tracking` | Preis-Tracking: User → beobachtete Produkte/**Varianten** mit Baseline-Preis und letzter Benachrichtigung. `variant_id=0` = ganzes Produkt (Default, abwärtskompatibel), `variant_id>0` = konkrete Variante; PK `(user_id, product_id, variant_id)` |
| `user_species_watch` | Arten-Beobachtung: User → beobachtete Arten/Gattungen shopübergreifend |
| `user_species_watch_seen` | Bekannte Produkt-IDs + letzter Preis je Arten-Beobachtung (Baseline, Produktebene) |
| `user_species_watch_variant_seen` | Baseline pro **Variante** je Arten-Beobachtung (Preis/Währung; für variantengenaue Änderungs-Alerts) |
| `pending_variant_removed` | Entfallene Varianten der Arten-Beobachtung, gesammelt für den **einmal täglichen** Sammel-Alert (10:00 Berlin) |
| `review_tracking` | Discord-Nachrichten-ID → Sheet-Zeilennummer |
| `review_pending` | Ausstehende Nachrichten (unaufgelöster Shop / Parse-Fehler) |
| `global_stats` | Gesamtstatistiken (z.B. gelöschte Benachrichtigungen) |
| `eu_countries` | EU-Ländercodes (beim Start einmalig befüllt) |
| `ai_chat_budget` | KI-Chat Tagesbudgets pro User (date, user_id, cost_usd) |
| `ai_chat_history` | KI-Gesprächshistorie pro Bot-Nachricht-ID inkl. verwendetem **Modell** (TTL: 24h) |
| `ai_chat_user_model` | Zuletzt von jedem User gewähltes KI-Modell (Vorauswahl im Dropdown) |
| `ai_chat_user_spend` | Kumulierte KI-Ausgaben pro User je Zeitraum (Tag/Woche/Monat/Jahr; nur für den Datenexport) |
| `discount_scanned` | Bereits an Haiku geschickte Nachrichten-IDs (Rabattcode-Tracker, nur einmal parsen) |
| `discount_codes` | Extrahierte Rabattcodes (Shop, Code, Rabatt, Gültigkeit, Mindestbestellwert, `status_override` für manuell gültig/ungültig, `author_id` = Discord-ID der Person, die den Code gepostet hat, für Datenauskunft und Löschung; funktioniert auch, wenn das Discord-Konto gelöscht ist. Codes von vor 5.3.12 haben keine ID und werden nur über den Discord-Namen zugeordnet – wer einen früher vergebenen Namen übernimmt, könnte diese alten Einträge sehen bzw. anonymisieren; ist der Discord-Name bei der Löschung vorübergehend nicht abrufbar, gilt der Bereich als nicht fertig und wird im Lösch-Nachlauf wiederholt; ist das Discord-Konto gelöscht, werden nur die Codes mit ID anonymisiert und der Bereich gilt als fertig). Nur plausible Codes (2 bis 32 Zeichen ohne Leerzeichen, ohne `*` und `#`; ein Code mit Punkt nur ohne Kleinbuchstaben, also `SAVE.IT`, `FREE.TO`, `ANT.SALE` ja, `Evil.co`, `shop.dev`, `Min.Bestellwert` nein; dazu keine gängige Domain-Endung wie `SAVE10.DE` oder `SHOP.COM`) werden gespeichert; Rabatt und Mindestbestellwert ohne Links, Domains (gängige und oft missbrauchte Endungen, auch mit Unicode-Punkt; normale Wörter wie „25.Oktober“ bleiben) und Markdown, Daten nur als `JJJJ-MM-TT` |
| `digest_subscribers` | Opt-in-Abonnenten des Wochen-Digests (nur User-ID) |
| `known_species` | Baseline bekannter Arten (Diff für „neue Arten" im Digest) |
| `known_shops` | Baseline bekannter Shops (Diff für „neue Shops" im Digest) |
| `achievements` | Freigeschaltete Erfolge pro User (user_id, achievement_id, Datum) |
| `user_events` | Leichtes Event-Log (Befehlsnutzung, Zielpreis-Treffer) für Aktions-/Versteckt-Erfolge |
| `command_log` | Befehls-Nutzungsprotokoll (User, Befehl, Parameter, Kanal, Zeit, Erfolg/Fehler) für Moderation; sensible Parameter ausgeblendet, DB-Retention 12 Monate |
| `custom_commands` | Benutzerdefinierte Info-Einträge (`/info`): Name, Inhalt (Markdown), admin_only, as_embed, Ersteller, Aufrufzähler |
| `map_entries` | **Halter-Karte:** Opt-in-Einträge – Discord-User-ID, Land, Region/PLZ-Präfix, **gefuzzte** Koordinate (NULL außerhalb DACH), optionaler **Vorname** (Discord-Name wird NICHT gespeichert), `coarse` (1 = Pin in der Mitte des groben PLZ-Gebiets), `show_entry` (0 = nur anonyme Zählung, z. B. U18), Einwilligungs-/Bestätigungs-Zeitstempel |
| `map_entry_tags` | **Halter-Karte:** selbst gewählte Schlagworte je User (fester Katalog) |
| `map_entry_regions` | **Halter-Karte:** „Auch aktiv in“ – bis zu 2 weitere Bundesländer/Kantone je User (nur 18+, nur Region, kein Ort) |
| `map_events` | **Halter-Karte:** eingereichte Termine/Events (Titel, Zeit, Ort, Koordinate, `rrule`, Status `pending`/`approved`/`rejected`) |
| `map_rsvp_reminded` | Termin-Erinnerung: bereits verschickte Erinnerungs-PNs (je Vorkommen und Person einmal; nach 30 Tagen gelöscht) |
| `user_prefs` | **Mein Konto:** Termin-Erinnerung an/aus, Ruhezeit (volle Stunden, Berlin), Zeitpunkt „überall abmelden“, geheimer Teil des persönlichen Kalender-Links, Intros an/aus und bis wann Erfolge/Meilensteine schon gefeiert wurden. Fehlende Zeile = Standard |
| `dm_log` | **Mein Konto:** PN-Verlauf, nur eine kurze Vorschau je PN (30 Tage, höchstens 50 je Person, täglich aufgeräumt) |
| `quiet_offer_queue` | **Mein Konto:** Angebots-Alerts, die während der persönlichen Ruhezeit anfielen und danach zugestellt werden |
| `map_event_rsvp` | **Halter-Karte:** „Ich gehe hin“ je Termin-Vorkommen (Discord-ID, Datum; Löschung 30 Tage nach dem Termin) |
| `offer_keywords`, `offer_alert_seen`, `offer_alert_msgs`, `offer_cursor`, `offer_deferred` | `/offer_alert`: Schlagworte je User, bereits gemeldete Angebote, gesendete PNs, Scan-Fortschritt, verschobene Meldungen |
| `review_delivery` | Lieferzeit je Bewertung (Kalendertage) für die Ø-Lieferzeit je Shop |
| `review_authors` | Discord-ID der verfassenden Person je Bewertung – nur für den persönlichen Rückblick |
| `year_review_posted` | Bereits gepostete Community-Jahresrückblicke (kein Doppel-Post) |
| `usage_monthly` | Öffentliche Nutzungsstatistik: Monatssummen ohne Admin-Befehle |
| `species_stock_daily` | Saison-Verfügbarkeit: Zahl der Shops mit lagernder Art je Tag |
| `inat_accounts`, `inat_link_codes` | iNat-Statistik: bestätigte Verknüpfung Discord ↔ iNat, offene Verknüpfungs-Codes (1 h) |
| `inat_obs`, `inat_posted_months` | iNat-Statistik: gepostete Beobachtungen mit Bestimmung, bereits gepostete Monats-Treppchen |

### `price_history.db` (Grabber-Datenbank, read-only für den Bot)

Wird vom Grabber geschrieben und vom Bot nur gelesen. Enthält `product_price_history` (Produkt-Preisverlauf), `variant_price_history` (Varianten-Preisverlauf), `variant_snapshot` (letzter lagernder Varianten-Stand je Produkt – Basis für die Grund-Erkennung) und `product_price_reason` (erkannter Grund der letzten Spannen-Änderung je Produkt).

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Projektstruktur

```
.
├── main.py                  # Einstiegspunkt – lädt alle Cogs (inkl. Guild-Lock)
├── config.py                # Zentrale Konfiguration + Umgebungsvariablen
├── grabber.py               # AntCheck API → shops_data.json + price_history.db
├── update.py                # Auto-Deploy (git pull + venv-pip + Vorabprüfung + Neustart/Rollback)
├── aam-bot.service          # systemd: Bot-Dienst (main.py)
├── aam-bot-update.service   # systemd: Oneshot-Auto-Deploy (update.py)
├── aam-bot-update.timer     # systemd: löst den Auto-Deploy alle 5 Min aus
├── deploy/                  # optionale Härtung: systemd-Drop-ins + sudoers-Regel (README „Dienst härten“)
├── service_account.json     # Google Service Account (nicht im Git)
├── .env                     # Umgebungsvariablen (nicht im Git)
├── .env.example             # Vorlage
├── requirements.txt         # Laufzeit-Pakete, exakt gepinnt (getestete Versionen)
├── requirements.lock        # alle Pakete mit SHA-256-Hashes (pip-compile, siehe „Lockfile“)
├── requirements-dev.txt     # zusätzlich für Tests (pytest, openpyxl, pyflakes)
├── .github/workflows/tests.yml  # automatische Tests auf GitHub (Push/Pull Request)
├── .github/dependabot.yml   # wöchentliche Update-Vorschläge für die festen Paketversionen (auf beta)
├── .github/workflows/lock-refresh.yml  # erzeugt requirements.lock in Dependabot-Pull-Requests neu
├── data/                    # Laufzeitdaten (nicht im Git): antcheckbot.db, board.db, price_history.db, backups/,
│                            #   shops_data.json, shop_mapping.csv, species_profiles.json, plz_dach.csv
├── ai_chat_system_prompt_de.txt  # System-Prompt Deutsch
├── ai_chat_system_prompt_en.txt  # System-Prompt Englisch
├── ai_chat_system_prompt_eo.txt  # System-Prompt Esperanto
│
├── cogs/
│   ├── server_settings.py   # /startup + allowed_channel/admin_or_manage_messages Decorators
│   ├── reviews.py           # Review-Bot: on_message, on_edit, on_reaction, Reconcile
│   ├── admin.py             # /bot status|export|nutzer, /review offen|test|neu_verarbeiten, Wartung: Jobs/Abgleich
│   ├── user_settings.py     # /usersetting language / blacklist / shop_list
│   ├── notifications.py     # /notification /delete_notifications /history /testnotification
│   ├── price_tracking.py    # /track_price /my_price_tracking /untrack_price + Preis-Check Task (Logik/UI in utils/)
│   ├── price_history.py     # /price_history: Preisverlauf-Chart (matplotlib) + Bestpreis-Marker
│   ├── price_targets.py     # /set_target: Zielpreis-Alerts (pro Tracking wählbar)
│   ├── stats.py             # /bot stats, /bot system, /help
│   ├── shop_admin.py        # /shopmapping /shopurl /ch_delivery, Wartung: Shop-Daten
│   ├── shop_mapping.py      # /shopmap: Review-CSV Shop-Text → URL (löst 🟡)
│   ├── tasks.py             # Alle Hintergrundaufgaben
│   ├── ai_chat.py           # KI-Chat-Bot: on_message, /ai_status, /ai_reset, /ai_prompt
│   ├── inat_tracker.py      # iNat-Statistik: /inat_verknuepfen /inat_statistik /inat_trennen, Treppchen
│   ├── discount_codes.py    # Rabattcode-Tracker: Haiku-Parsing + /codes, /codes_admin, Wartung: Rabattcodes scannen
│   ├── digest.py            # /digest + wöchentlicher DM-Digest (Preisstürze, neue Arten/Shops)
│   ├── achievements.py      # /achievements + Erfolge-Freischaltung (Listener, DM-Ping)
│   ├── account.py           # /konto + PN-Verlauf-Hook + Konto-Einstellungen laden
│   ├── bewerten.py          # /bewerten: Bewertung nach Vorlage ausfüllen, Text zum Kopieren
│   ├── command_log.py       # Befehls-Nutzungsprotokoll (Mod-Kanal + DB)
│   ├── sells.py             # /sells: Preisvergleich einer Art/Gattung über alle Shops
│   ├── offers.py            # /offers: alle lagernden Angebote eines Shops
│   ├── custom_commands.py   # /info: benutzerdefinierte Text-Befehle (Info-Einträge)
│   ├── offer_alerts.py      # /offer_alert: Schlagwort-Alerts für den Angebote-Kanal
│   ├── chat_export.py       # /export_chat: Kanal als JSON exportieren (Admin)
│   ├── directory.py         # /art (Artensteckbrief) und /shop (Händlerseite)
│   ├── year_review.py       # /rueckblick + Community-Rückblick am 31.12. um 23 Uhr
│   ├── board.py             # Startet die Web-Oberfläche (web/) + minütlicher Health-Monitor
│   ├── map.py               # Halter-Karte: /map_join /map_tags /map_confirm /map_remove /event_add, /event_admin … (nur MAP_ENABLED)
│   ├── map_tasks.py         # Halter-Karte: Prune/Jahres-Bestätigung/Event-Cleanup (nur MAP_ENABLED)
│   └── admin_groups.py      # Admin-Gruppen /bot /review /codes_admin /info_admin /event_admin + /wartung (lädt als letztes)
│
├── utils/
│   ├── db.py                # SQLite-Helfer (execute_db, init_db, Schema)
│   ├── board_db.py          # Eigene SQLite fürs Feedback-Board (getrennt von der Haupt-DB)
│   ├── availability.py      # Verfügbarkeitsprüfung gegen shops_data.json
│   ├── currency.py          # Währungsumrechnung: Frankfurter (EZB) + fawazahmed0-Fallback (6h)
│   ├── sheet.py             # Google Sheets Cache (SheetCache) + Rating-Sync
│   ├── shop.py              # Shop-Auflösung + CSV-Mapping (Review-Bot)
│   ├── ai_parser.py         # Claude Haiku Parser (Review-Bot)
│   ├── discount_parser.py   # Claude Haiku Parser (Rabattcodes)
│   ├── link_resolver.py     # Kurzlinks auflösen + Tracking-Parameter entfernen
│   ├── species_catalog.py   # AntCat-Artenliste: Namensprüfung/Tippfehler/Synonyme
│   ├── geo.py               # Halter-Karte: Offline-Geocoding (PLZ→Region/Koordinate) + Fuzzing
│   ├── map_tags.py          # Halter-Karte: fester Tag-Katalog (de/en/eo)
│   ├── map_geodata.py       # Halter-Karte: Geodaten laden (geoBoundaries + GeoNames)
│   ├── paths.py             # Datenordner-Migration (Root → data/)
│   ├── ai_chat.py           # KI-Chat-Backend: Budget, History, API-Call
│   ├── sheets_shop_data.py  # Shop-Daten aus Google Sheets für KI-System-Prompt
│   ├── tracking.py          # Review-Tracking (Discord-ID → Sheet-Zeile)
│   ├── achievements.py      # Erfolge-Registry + Auswertung (evaluate, gather_stats)
│   ├── countries.py         # Ländercode → Flaggen-Emoji + lokalisierter Name (Babel/CLDR)
│   ├── embeds.py            # Embed-Bau + Chunking langer Antworten (send_embeds)
│   ├── text_chunks.py       # Text-Chunking-Helfer (lange Nachrichten aufteilen)
│   ├── timez.py             # Zeit-/Zeitzonen-Helfer (Berlin/UTC)
│   ├── localization.py      # Lokalisierungssystem (de/en/eo)
│   ├── logging_setup.py     # Rotating File Handler
│   ├── ai_compat.py         # Modell-Unterschiede der Claude-API (Thinking, max_tokens)
│   ├── ai_tools.py          # Werkzeuge des KI-Chats (Arten, Angebote, Preise, Shops, Codes)
│   ├── board_i18n.py        # Sprachhelfer der Web-Seiten; Texte in locales/board/*.json
│   ├── health.py            # Status-Kacheln, Systemmetriken, Vorfälle, Alarm-DMs (Board + /bot status)
│   ├── price_tracking.py    # Preis-Tracking: Preis-Historie, Produktsuche, Speichern (ohne Discord-UI)
│   ├── price_tracking_views.py  # Preis-Tracking: Discord-Auswahlmenüs/Buttons
│   ├── map_store.py         # Halter-Karte: Datenzugriff (Einträge, Regionen, Zusagen, Events)
│   ├── map_events.py        # Halter-Karte: Termin-Logik (RRULE, nächstes Vorkommen, Ende)
│   ├── backup.py            # tägliches SQLite-Backup (max. 7 Tage, ≥ 2 GB Reserve)
│   ├── shop_stats.py        # Auswertungen für die Statistik-Seite
│   ├── usage_stats.py       # Nutzungsstatistik (Monatssummen, ohne Admin-Befehle)
│   ├── retention.py         # Aufbewahrungsfristen (täglicher Aufräumjob)
│   ├── directory.py         # Daten für /art und /shop (Angebote, Bewertungen, Lieferzeit)
│   ├── species_profile.py   # Kurzsteckbrief: Wikipedia + GBIF (mit Cache)
│   ├── price_signal.py      # Preis-Ampel (Angebot vs. eigener 12-Monats-Preis)
│   ├── season.py            # Saison-Verfügbarkeit je Art
│   ├── year_review.py       # Zahlen für den Jahresrückblick + Zeitfenster
│   ├── ant_facts.py         # Ameisen-Fakten mit Quellen (Rückblick-Winterruhe)
│   ├── account.py           # Mein Konto: Einstellungen, Ruhezeit, PN-Verlauf, Export, Löschen
│   ├── intro.py             # Anlass-Intros: welcher Anlass gerade dran ist
│   └── inat.py              # iNat-Statistik: API, Verknüpfung, Zählung
│
├── locales/
│   ├── de.json              # Deutsch
│   ├── en.json              # English
│   ├── eo.json              # Esperanto
│   └── board/               # Texte der Web-Seiten: de.json, en.json, eo.json
│
├── web/                     # Web-Oberfläche (aiohttp im Bot-Prozess), gestartet von cogs/board.py
│   ├── __init__.py          # build_app(bot): alle Routen
│   ├── core/                # security.py (Sitzungen, CSRF, Rate-Limits), render.py (Jinja2),
│   │                        #   static.py (/static, Favicon), partners.py (Partner-Daten)
│   ├── features/            # je Bereich ein Modul: feedback, status, stats, species, shops, rueckblick,
│   │                        #   chat, login, map, events, help, account (Mein Konto), swarm, legal
│   └── templates/           # Jinja2-Templates (*.html); Stylesheets liegen in static/board*.css
│
├── tests/                   # Prüf-Werkzeuge (siehe Abschnitt „Tests“)
│
├── tools/
│   ├── build_ant_species.py     # Artenliste aus AntCat neu aufbauen (gelegentlich)
│   └── env_sync.py          # eigene .env in Aufbau/Reihenfolge von .env.example bringen (Werte bleiben)
│
├── legal/                   # Rechtsseiten: nur *.example.* im Git, echte Dateien nur auf dem Server
│
└── static/                  # self-hosted Assets (kein CDN)
    ├── chart.umd.js, chartjs-chart-treemap.min.js  # Chart.js (siehe README_chartjs.txt)
    ├── stats.js, map_stats.js   # Statistik-Seite und Karten-Statistik
    ├── board.css            # Grundlayout aller Board-Seiten (+ board-map/-konto/-swarm/-help/-chat.css je Seite)
    ├── favicon.png, favicon.gif, apple-touch-icon.png
    ├── map.js               # Halter-Karte: Leaflet-Frontend (Choropleth/Pins/Liste/Events)
    ├── leaflet.js, leaflet.css          # vom Bot geladen (utils/map_geodata.py)
    └── *_bundeslaender.geojson, …       # GeoJSON-Umrisse (vom Bot geladen)
```

Die Karten-Geodaten besorgt der Bot selbst über **`utils/map_geodata.py`** (geoBoundaries-Umrisse + GeoNames-PLZ → `data/plz_dach.csv`), gesteuert vom Task in `cogs/map_tasks.py` bzw. manuell per `/wartung aktion:Karte`. Kein `tools/`-Script nötig.

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Tests

Für Umbauten gibt es Prüf-Werkzeuge, die **ohne Discord-Login, ohne Google Sheets und ohne Internet** laufen.
Die Test-Werkzeuge stehen in `requirements-dev.txt` (nicht in `requirements.txt` – der Auto-Deploy würde sie sonst auf den Server installieren):

```bash
pip install -r requirements-dev.txt
```

```bash
python tests/static_check.py && python -m pytest tests/
```

**Paket-Updates:** Weil `requirements.txt` feste Versionen enthält, schlägt **Dependabot** (`.github/dependabot.yml`) jeden Montag neue Versionen als Pull Request auf `beta` vor; die CI testet sie automatisch. Grün + gemergt → kommt mit dem nächsten Merge nach `main` auf den Server.

**Automatisch auf GitHub:** Der Workflow [`.github/workflows/tests.yml`](.github/workflows/tests.yml) führt beides bei jedem Push auf `beta`/`main` und bei jedem Pull Request aus (Python 3.13, exakt die gepinnten Versionen). **Roter Haken am Pull Request `beta` → `main` = nicht mergen**, sonst zieht der Auto-Deploy den kaputten Stand auf den Server.

- **`tests/static_check.py`** – pyflakes über den gesamten Code: Syntaxfehler, undefinierte Namen, unbenutzte Importe/Variablen. Einziger ignorierter Fehlalarm: Texte in py-cord-Optionen (`discord.Option(...)` als Parameter-Annotation).
- **`tests/test_*.py`** – pytest (486 Tests + 1 Prüfung mit echten Umrissen, nur wenn `data/static_gen/*.geojson` oder `static/*.geojson` vorhanden): alle Cogs laden, jede Board-Seite/-Aktion ohne Serverfehler, Templates, Übersetzungen; Kernlogik (Grabber-Artnamen, Arten-Matching, Termine, Sicherheit, Währungen, Texte); Benachrichtigungen (Verfügbarkeit nach Region/Gattung/Blacklist/CH, Grund von Preisänderungen, Bestand, Preis-Ampel); Rabattcode-Prüfung (KI-Antwort durch feste Antwort ersetzt); Preis-DMs (Vergleichsbasis, günstiger/teurer mit Grund, Zielpreis und Modus „ersetzt“, Ruhezeit, Varianten, gesperrte DMs → Server-Kanal, Arten-Beobachtung mit Varianten und Tages-Übersicht); Review-Bot (neue/geteilte/bearbeitete/gelöschte Bewertungen, 🟡-Fälle, Schutz vor Überschreiben fremder Zeilen, Abgleich beim Start; Discord, Sheet und KI durch Attrappen ersetzt); Angebots-Alarme („verkauft“-Erkennung, Puffer, Nachtruhe, Admin-⏸️, Ruhezeit, ✅/🔄, Rückblick); Verfügbarkeits-DMs (Regionen, gesehen, Rückfrage 👍/🔄/abgelaufen, gesperrte DMs); Schwarmflug (Meldungen lesen, Kommentar statt Meldung, Ort übernehmen, Alarm-PNs, Steckbrief) und Prognose (Tagesmerkmale, logistische Regression, AUC, Stufen, Flugfenster, Güteprüfung ohne Testjahre in der Saisonkurve, Vergleich ohne Wetter); Wochen-Digest; iNaturalist (Verknüpfen, Reaktionen, Zählregel, Rangliste; API durch feste Antworten ersetzt); Stichproben der Menüs (Preis-Tracking, Karte); KI-Werkzeuge (Art, Shop, Schwarmflug, Termine, Markt; Datenschutz: keine Orte/Namen); Gattungsname statt Art in `/art` und im KI-Werkzeug (Übersicht der Arten + „sp.“-Angebote, auch „Gattung sp.“; Arten ohne Eintrag in der Artenliste werden aus dem Shop-Artnamen gelesen, Handelswörter wie „colony“ oder „queens“ gelten nicht als Artname); KI-Chat abgesichert (Kosten auch bei Fehlern nach Werkzeug-Runden verbucht, Aus-Schalter bleibt bei gesperrter Datenbank aus, fremde Gespräche nicht fortsetzbar, keine Bilder im Verlauf, Gutschrift-PN wird bei vorübergehenden Fehlern wiederholt, globaler `/ai_reset` nur Betreiber ohne Monats-/Jahressumme zu verfälschen, Gutschriften in Datenauskunft und Löschung); Zustellung von Benachrichtigungen (Preis-, Angebots-, Verfügbarkeits- und Schwarmflug-PNs gelten erst nach Zustellung als erledigt, vorübergehende Fehler werden beim nächsten Lauf wiederholt, gesperrte DMs nicht endlos, Server-Hinweis höchstens einmal am Tag, Rückfrage nach Verfügbarkeits-PN blockiert den 5-Minuten-Check nicht, Schleifen laufen nach Fehlern weiter); Datenqualität bei Ausfällen (Grabber behält den letzten Stand nicht abrufbarer Shops, bricht bei mehr als der Hälfte Ausfällen ab und übernimmt bei Varianten-Ausfall die letzten Varianten ohne Preis-Tracking; Geodaten ersetzen eine vollständige Datei nicht durch eine lückenhafte; Backups werden erst nach einem erfolgreichen Backup rotiert); Auto-Deploy-Abbruch meldet sich einmal per DM; Board-Sicherheit (Schutz-Header gegen Einbetten und MIME-Raten, `X-Forwarded-For` nur hinter vertrautem Proxy, Abmelden entfernt beide Cookies, Captcha läuft nach 30 Minuten ab und gilt nur einmal, unbekannte Meldungs-Codes zeigen keinen fremden Text, `/chat/send` lehnt falsche JSON-Typen mit 400 ab, KI-Werkzeug-Ausgaben gekürzt und nur mit https-Links, Kurzlinks dürfen nicht ins interne Netz umleiten); Auto-Deploy mit echten Git-Repos (Rollback, abgelehnte Commits, DM); Stabilität (Sheet-Teilausfall behält alten Stand, KI-Fehler bei Rabattcodes werden bis zu 3-mal wiederholt, Angebots-Scanner überspringt eine dauerhaft fehlerhafte Nachricht, Mod-Log verliert bei Sendefehlern nichts, Board-Datenbank rollt bei Fehlern zurück, Wechselkurse mit Wartezeit nach Fehlern); Datenschutz (geheimer Standort-Versatz und einmalige Umstellung, Löschen je Bereich in einer Transaktion mit Nachlauf, Einstellungen überschreiben keine anderen Spalten, API-Schlüssel in Logs maskiert, Statusseite ohne rohe Fehlertexte); Sicherheit (Formeln in Sheet-Zellen entschärft, kein @everyone/@here, CSRF-Token wird bei „überall abmelden“ ungültig, Upvotes je IP, ICS ohne eingeschleuste Zeilen, CH-Vorschläge erst nach Freigabe); Aufbewahrungsfristen und Lockfile-Prüfung; stille Fehler (🟢-Fehler ist kein Bewertungsfehler, Sheet-Löschung wird nachgeholt, Bewertungsdatum in Berliner Zeit, echte Zeilennummer aus der Sheets-Antwort, Digest merkt Neuheiten erst nach dem Versand, iNat-404 bei Sammelabfragen ist ein Fehler, Rückblick blendet fehlende Werte aus, leere `shops_data.json` ersetzt nicht den letzten Stand, `/run_jobs` zeigt geloggte Fehler); Prognose ohne Wetter-Nutzen höchstens „gut“; ECC-Korrekturen 5.3.12 (`/history`-Preisübersicht, Wetter-Serverfehler nur vorübergehend, weitere Schlüsselformate in Logs geschwärzt, eingeschleuste Links aus KI-Werkzeug-Texten entfernt, Rabattcodes geprüft, Abmelden überall aber nicht von fremden Seiten, Upvotes nur vom Board, Captcha bei `/submit`, nicht-numerische IDs ergeben 404, Schwarmflug-Speichern atomar mit erhaltenem Wetter, verwaiste Merker werden aufgeräumt, anonyme Pins ohne Kontakt-Link, Kartendateien außerhalb von `static/` ohne Code-Dateien zu überdecken, Log-Filter schwärzt jede Meldung ohne normale Wörter zu treffen, Abmelden von fremden Seiten bewirkt nichts, Rabattcodes auch bei gelöschtem Discord-Konto anonymisiert, Domain-Codes abgelehnt, Teil-PN markiert nur Zugestelltes als gesehen, Lockfile-Prüfung mit Extras und ohne fremden Index, Transaktion mit Lesen, KI-Schalter ohne veraltete Werte, Prognose-Slot läuft nach Neustart oder verspätetem Lauf weiter, Präfix-Namen wie `DISCORD_TOKEN`, Cookies und Dicts in Logs geschwärzt, Lockfile-Zeilen nur `name==version` mit `--hash=sha256`, Domains nur mit bekannter Endung, Leaflet-Download mit falschem SHA-256 abgelehnt, überlanger erster Eintrag einer Teil-PN wird nicht endlos wiederholt, Schwärzung bleibt auch bei sehr langen Zeilen schnell, einfache Umgebungsmarker im Lockfile erlaubt, Codes wie `SAVE.IT` bleiben gültig, Kartendateien ohne festen Hash werden nicht übernommen, Rabattcode-Löschung wird wiederholt, wenn der Discord-Name fehlt)); `/sells` mit Regionsfilter (leeres Ergebnis nennt die Region und zählt lagernde Angebote ohne Filter, Angebote ohne Preis zählen nicht).
- **`tests/deploy_check.py`** – die Vorabprüfung, die `update.py` auf dem Server vor jedem Neustart ausführt (nur Laufzeit-Pakete nötig).
- **`tests/board_snapshot.py`** – ruft alle Board-Seiten (Gast/Mitglied/Admin × de/en/eo) und rund 50 Formular-Aktionen auf und speichert Antworten + Datenbankinhalt. Zwei Snapshots (vor/nach einer Änderung) vergleicht `--compare`; „0 Unterschiede“ heißt: sichtbares Verhalten unverändert.
- **`tests/command_tree_snapshot.py`** – schreibt alle Slash-Befehle (Optionen, Choices, Übersetzungen), Listener und Task-Loops als JSON – zum Vergleich vor/nach einer Änderung.

Mit echten Shop-Bewertungen/Warnungen testen: Excel-Export des Google Sheets angeben – er wird **nur gelesen** und gehört **nicht** ins Repo (`*.xlsx` ist in `.gitignore`):

```bash
BOARD_TEST_SHEET_XLSX=/pfad/zum/export.xlsx python tests/board_snapshot.py /tmp/snap_neu
```

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Lokalisierung

Der Bot ist vollständig dreisprachig (**de** / **en** / **eo**). Die eingestellte Sprache gilt für **alle** User-sichtbaren Ausgaben: Slash-Command-Antworten, DMs (Verfügbarkeit, Preis-Tracking, Feedback), KI-Chat-Antworten und die Rabattcode-Ausgaben.

Zusätzlich sind im Discord-Befehlsmenü für **de/en** lokalisiert: die **Befehls- und Gruppenbeschreibungen** selbst (Basistext Englisch als Fallback für andere Client-Sprachen, `de` als deutsche Anzeige), die **Parameterbeschreibungen** sowie die wichtigsten **Auswahl-Optionen** (Choices, z. B. bei `/set_target`, `/digest`, `/codes_admin setzen`). Diese Texte richten sich nach der **Discord-App-Sprache** des Users – nicht nach `/usersetting language`, da Discord sie selbst rendert. Esperanto ist als Discord-Client-Sprache nicht verfügbar; die eigentlichen Bot-Ausgaben bleiben aber vollständig auch auf eo.

**Sprachauflösung** (in dieser Reihenfolge):

1. Persönliche Einstellung des Users (`/usersetting language`)
2. Server-Einstellung (`/startup`)
3. Fallback `en`

Für Bot-initiierte Kanal-Nachrichten ohne direkten User-Kontext wird die Server-Sprache verwendet.

**Befehls-Attribution:** Über der **öffentlichen** Ausgabe jedes Slash-Befehls steht eine dezente Kopfzeile (Discord-Kleinschrift), die zeigt, **wer** den Befehl ausgeführt hat und **welcher Befehl** es war (ohne Parameter, in Server-Sprache), z. B. „angefragt von Jonas · `/sells`". Umgesetzt zentral über einen `on_application_command_completion`-Listener (`cogs/command_log.py`), der die erste Antwortnachricht ergänzt; ephemere (nur-für-dich) Antworten und Fehlerfälle bleiben unberührt.

**Technik:**

- Alle Texte liegen als JSON in `locales/de.json`, `locales/en.json` und `locales/eo.json` – in allen Dateien dieselbe Key-Menge.
- Geladen beim Start über die `Localization`-Klasse (`utils/localization.py`); Zugriff im Code via `l10n.get("key", lang, **platzhalter)`.
- Fehlt ein Key in der Zielsprache, wird automatisch auf `en` zurückgegriffen, danach auf den Key-Namen selbst (`[key]`) – es fällt also nie eine Ausgabe komplett aus.
- Platzhalter wie `{species}`, `{shop}` oder `{date}` werden zur Laufzeit eingesetzt.

**Neue Sprache hinzufügen** (drei Schritte):

1. **Texte:** eine weitere `locales/<code>.json` mit denselben Keys anlegen – sie wird beim Start automatisch eingelesen.
2. **Auswählbar machen:** die `choices`-Listen von `/usersetting language` (in `cogs/user_settings.py`) und `/startup` (in `cogs/server_settings.py`) um den neuen Sprachcode ergänzen – aktuell stehen dort `de`, `en` und `eo`.
3. **KI-Chat:** einen System-Prompt in der neuen Sprache als `ai_chat_system_prompt_<code>.txt` anlegen **und** den Sprachcode in `config.py` in die Lade-Schleife von `AI_CHAT_SYSTEM_PROMPTS` (aktuell `for _lang in ("de", "en", "eo")`) aufnehmen. Fehlt einer der beiden Schritte, wird der Prompt nicht geladen und die KI antwortet in dieser Sprache über den englischen Fallback-Prompt (`ai_chat_system_prompt_en.txt`). Der Platzhalter `{model}` im Prompt wird automatisch durch das konfigurierte Modell ersetzt.

Die übrigen Bot-Ausgaben (Slash-Commands, DMs, Rabattcodes) funktionieren dagegen sofort über die neue `locales/<code>.json` – nur der KI-Chat braucht zusätzlich die eigene Prompt-Datei.

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Feedback-Board

Ein **optionales, öffentlich einsehbares Ideen- und Bug-Board** für den Bot. Jede/r kann – auch **ohne Account, anonym** – Fehler melden, Feature-Wünsche und Ideen einreichen und bestehende Einträge **hochvoten**. Der Betreiber (Owner) verwaltet alles über ein Admin-Backend.

Technisch läuft das Board als **eigener Webdienst im selben Prozess wie der Bot** (aiohttp, kein zweiter Dienst) mit einer **eigenen, getrennten Datenbank** (`BOARD_DB_FILE`, nicht die Haupt-Bot-DB). Es ist **standardmäßig deaktiviert** und startet erst, wenn es per `.env` eingerichtet wird.

**Mehrsprachig (de/en/eo):** Alle leserseitigen Board-Texte sind in **Deutsch, Englisch und Esperanto** verfügbar. Oben rechts im Header schaltet ein **Flaggen-Umschalter** (kleine Inline-SVG-Flaggen, kein Emoji – rendert plattformübergreifend gleich) die Sprache um; technisch geschieht das ausschließlich über den URL-Parameter `?lang=de|en|eo` (**kein Cookie**), der auf jeder Seite mitgeführt wird. Ohne Parameter wird die **Browser-Sprache** (`Accept-Language`) genutzt, sonst Deutsch. Der Sprachkatalog liegt in `utils/board_i18n.py`. Bewusst **nicht** übersetzt sind die einzelnen Kacheln des Status-Dashboards (Name + Detailtext): Der Kachelname dient zugleich als **stabiler Schlüssel** für die Vorfall-Historie (`board_incidents.check_key`) und die Kachel-Links (`/status/check/<key>`) – lokalisiert werden dort nur Gesamt-Ampel, Sektions-Titel und die übrigen Seitentexte.

**Statistik-Seite (`/stats`):** Öffentliche Auswertungen zu Shops und Produkten aus den Grabber-Daten (`utils/shop_stats.py`), live aggregiert mit 15-min-In-Memory-Cache und angezeigtem Datenstand. Eine lange Scroll-Seite mit Sprungnavigation über mehrere Blöcke (Marktüberblick, Arten & Gattungen, Shop-Vergleich, Preise, Verfügbarkeit, Datenqualität, Zeitverläufe). Diagramme über **self-hosted Chart.js** (vendored unter `static/`, ausgeliefert via `/static/…`, **kein CDN**; die Diagramm-Logik liegt in `static/stats.js`). Fremdwährungen werden für Preisauswertungen über `utils/currency.py` (EZB/Frankfurter + Fallback) nach EUR umgerechnet. Merch/Zubehör wird für die Lebendtier-Kennzahlen mit derselben Wortliste wie im Bot herausgefiltert (`utils/availability.is_merch_product`), Ländernamen werden über Babel/CLDR lokalisiert.

Umgesetzt sind bislang:

- **Block 1 „Marktüberblick"**: KPI-Kacheln (Shops, Shops mit Produkten, Ameisen-Angebote, Merch, Arten, Gattungen, Lagerquote, Länder), ein Balkendiagramm „Shops pro Land" (Top 12 + übrige) und ein Verfügbarkeits-Donut (lagernd vs. nicht lagernd).
- **Block 2 „Arten & Gattungen"**: Top-Gattungen als **Treemap** (self-hosted Plugin `chartjs-chart-treemap`), beliebteste Arten nach Shop-Reichweite, Raritäten (Arten in nur 1 Shop – Anzahl + Auszug) und eine Long-Tail-Verteilung (Arten je Shop-Reichweite).
- **Block 3 „Shop-Vergleich"**: Sortimentsgröße (Angebote je Shop), Sortimentsbreite (verschiedene Arten je Shop), Exklusiv-Arten (Shop ist einziger Anbieter) und ein Streudiagramm Breite vs. Tiefe (alle Shops).
- **Block 4 „Preise"** (alles in EUR): KPI-Kacheln (Median, Ø, p25/p75, Min/Max), Preis-Histogramm (bis 99. Perzentil, Rest gebündelt), Median-Preis je Top-Gattung und die größten Preisspannen je Art (günstigster–teuerster Anbieter). Preisbasis: niedrigster positiver Variantenpreis je Angebot; Umrechnung via `utils/currency.py` (EZB/Frankfurter + Fallback).
- **Block 5 „Verfügbarkeit"** (Snapshot-Lagerquoten): je Top-Gattung, je Land (ab 20 Angeboten), beste und niedrigste Shop-Verfügbarkeit (ab 20 Angeboten) sowie „am schwersten erhältlich" (breit gelistete, aber selten lagernde Arten, ab 5 Shops).
- **Block 6 „Datenqualität"** (canonical): KPIs (Abdeckung %, Angebote ohne canonical, Anteil angepasster Namen), Shops mit den meisten „ohne canonical"-Angeboten, Shops mit höchster Anpassungsquote (ab 20 Angeboten), Arten mit den meisten zusammengeführten Schreibweisen und eine Liste der häufigsten unaufgelösten Rohnamen. „Angepasst" = normalisierter Rohname ≠ canonical (echte Tippfehler-/Synonym-Korrektur, via `utils/availability.normalize_species_name`).
- **Block 7 „Zeitverläufe"** (aus `price_history.db`, Zeitraum-Umschalter **3 / 12 Monate / gesamt**): Preisentwicklung über Zeit (Median-Einstiegspreis je Monat, zwischen Änderungen fortgeschrieben, EUR zu aktuellen Kursen), Preisänderungen je Monat (Senkungen vs. Erhöhungen), aktuelle größte Preis-Senkungen/-Erhöhungen (aus der letzten Änderungs-Ursache) sowie **Verfügbarkeit über Zeit**. Letztere speist sich aus einer neuen, **änderungsbasierten Bestands-Historie**, die der Grabber ab jetzt mitschreibt (`product_stock_history` + `product_stock_snapshot`, Eintrag nur bei Wechsel lagernd↔nicht lagernd) — die Kurve füllt sich also mit der Zeit. Führende **datenlose Monate** (bevor Historie vorlag) werden abgeschnitten, statt als „0" gezeichnet zu werden; bei den Preisänderungen werden **unplausible Ausreißer** (|Änderung| > 500 %, z. B. Platzhalterpreise) und **Duplikate je Art** herausgefiltert. Leere Datenqualitäts-Diagramme (z. B. wenn alle Namen aufgelöst sind) werden ausgeblendet und durch einen Positiv-Hinweis ersetzt.

Ranglisten zeigen generell die **Top 10**; ein sinnvoller Rest wird als „übrige" zusammengefasst. Zeitstempel (Datenstand/Erzeugt) werden in Berliner Zeit mit MEZ/MESZ angezeigt.

Jede Statistik hat ein **Info-Symbol (ⓘ) mit Hover-Erklärung** (lokalisiert de/en/eo); die Sektions-Überschriften erklären den jeweiligen Block. Die self-hosted Assets (`chart.umd.js`, `chartjs-chart-treemap.min.js`, `stats.js`) werden mit **`?v=<Version>`** ausgeliefert (Cache-Busting), damit nach jedem Update sofort die neue Version geladen wird.

**Rechtsseiten:** Unter `/impressum` (§ 5 DDG) und `/datenschutz` (Art. 13 DSGVO), verlinkt im Footer. Der **Inhalt liegt in Dateien** unter `legal/`: die Vorlagen `legal/impressum.example.html` und `legal/datenschutz.example.html` sind im Git (deutscher, rechtlich maßgeblicher Text mit `[[…]]`-Platzhaltern). Für den Echtbetrieb die jeweilige Datei nach `legal/impressum.html` bzw. `legal/datenschutz.html` **kopieren, Platzhalter ausfüllen und rechtlich prüfen** – diese echten Dateien sind **gitignored** und werden vom Board **bevorzugt** geladen (sonst greift die `.example`-Vorlage mit „ENTWURF"-Banner). Auf der Impressum-Seite gibt es zusätzlich ein **Kontaktformular** (Pflichtfelder Name/E-Mail/Nachricht, Telefon optional), das die Nachricht als **Discord-Direktnachricht an den Owner** (`BOARD_OWNER_ID`) zustellt – mit deutlichem Discord-Hinweis, Honeypot, Rate-Limit und einer kleinen **Rechenaufgabe** (HMAC-signiert, 30 Minuten gültig, jede Aufgabe nur einmal lösbar) als Bot-Schutz. Dieselbe Rechenaufgabe hat seit 5.3.12 auch **„Etwas einreichen“** (`/submit`); bei falscher Lösung bleiben die Eingaben im Formular stehen. Das Formular erscheint nur, wenn `BOARD_OWNER_ID` gesetzt ist; die Discord-Übermittlung ist in der Datenschutzerklärung ausgewiesen. Alle Board-Antworten senden Schutz-Header (`X-Frame-Options: DENY`, `Content-Security-Policy: frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`). **Reverse-Proxy:** `impressum|datenschutz` in die Standort-Allowlist aufnehmen (zusätzlich zu `stats|static/`); die POST-Route `/impressum/contact` ist davon abgedeckt.

### Was ist das Board?

Ein leichtgewichtiges Kanban-artiges Board mit Karten in **fünf Status-Spalten**: `Offen/Backlog → Geplant → In Arbeit → Erledigt → Abgelehnt`. Jede Spalte ist **unabhängig scrollbar** (eigener Scroll-Container mit fester Maximalhöhe), sodass sich lange Spalten füllen lassen, ohne die ganze Seite scrollen zu müssen. Jede Karte hat einen **Typ** (Bug / Feature / Idee), optional **Komponente**, **Priorität** und – bei erledigten – die **Version**, in der sie umgesetzt wurde. So ist für alle transparent nachvollziehbar, was gewünscht ist, woran gearbeitet wird und was bereits erledigt wurde.

Ganz oben auf der Board-Seite steht ein **Status-Dashboard** mit einer Ampel-Übersicht (grün/gelb/rot) zu Bot und Server. Standardmäßig ist es **eingeklappt** und zeigt nur den Gesamtstatus; per Klick (natives `<details>`/`<summary>`, funktioniert auch ohne JavaScript) klappen die Detail-Kacheln auf. Es ist gegliedert in drei Sektionen:

- **🧩 Kern** – **Discord-Verbindung** (online + WebSocket-Latenz), **Haupt- und Board-Datenbank** (`SELECT 1`-Check) sowie **KI-Chat** (aktiv/deaktiviert).
- **⚙️ Hintergrund-Jobs im Bot** – die `discord.ext.tasks`-Loops des Bot-Prozesses mit Zustand (läuft / gestoppt / fehlerhaft), Intervall und – wo sinnvoll – nächstem Lauf in Berliner Zeit (MEZ/MESZ). Die voneinander abhängigen, datengetriebenen Schritte laufen als **eine stündliche „Daten-Pipeline"**: Shop-Cache-Reload → Preis-Tracking (Produkte) → Preis-Tracking (Arten) nacheinander auf frischen Daten (die Kachel zeigt je Schritt ✓/✗ des letzten Laufs). Separat mit eigenem Timer: Verfügbarkeits-Check (alle 5 min), Sammel-DM entfallener Varianten, Wochen-Digest, Shop-Bewertungs-Sync, Ablauf alter Benachrichtigungen, DB-Optimierung (VACUUM), Bot-Statusanzeige, Command-Log schreiben/aufräumen und die beiden KI-Chat-Wartungsloops.

Alle Intervall-Timer sind **an der Uhr ausgerichtet** statt an der zufälligen Bot-Startzeit: sie starten am nächsten Rasterpunkt (:00 der Stunde bzw. :00/:05/:10 … bei Minuten-Loops), die Daten-Pipeline gezielt um **:05** (kurz nach dem Grabber-Cron um :00). Mit `/wartung aktion:Hintergrund-Jobs` lassen sich alle Jobs bei Bedarf einmalig sofort anstoßen. Dazu gehört auch der **iNaturalist-Abgleich** (alle Beobachtungen der letzten 6 Monate neu abrufen; am 1. des Monats wird dabei das Treppchen gepostet, falls noch nicht geschehen, nie doppelt). **Kachel iNaturalist-API:** Der stündliche iNat-Job prüft direkt nach dem Start und danach spätestens alle 23 Stunden mit einem kleinen Abruf, ob iNat erreichbar ist, auch wenn es nichts zu zählen gibt. Die Kachel zeigt so immer grün (erreichbar) oder gelb (Fehler) statt grau.
- **⏰ Externe Cronjobs (als Nutzer `aam`)** – klar getrennt von den In-Bot-Jobs, da sie **nicht** im Bot-Prozess laufen, sondern per Cron. Es sind genau **zwei** Jobs → **zwei** Kacheln: **Grabber** (stündlich, erzeugt in **einem** Lauf sowohl `shops_data.json` als auch `price_history.db` → eine gemeinsame Kachel) und **Artenliste/AntCat-Build** (monatlich, optional). Der Grabber-Status richtet sich nach `shops_data.json` (wird jeden Lauf neu geschrieben, also verlässliches Frische-Signal); `price_history.db` wird nur bei tatsächlichen Preisänderungen fortgeschrieben, der Grabber `touch()`t die Datei aber nach jedem erfolgreichen Lauf – bleibt sie dennoch > 7 Tage zurück, deutet das auf einen Ausfall des Preis-Schritts hin (Kachel wird gelb).

Direkt in der (auch eingeklappt sichtbaren) Kopfzeile stehen neben der Bot-Version drei **Live-Systemmetriken**: **CPU-Load** (Load-Average 1/5/15 min relativ zu den Kernen – aussagekräftiger als ein Momentanwert), **RAM**- und **SSD**-Auslastung, jeweils farbig (grün/gelb/rot) und alle 5 s aktualisiert. Diese Metriken sind reine Anzeige (kein Vorfall-Logging, ohne Einfluss auf den Gesamtstatus). Der Gesamtstatus zeigt „Alles läuft", „Läuft mit Einschränkungen" (gelb) oder „Teilweise ausgefallen" (rot); optionale/deaktivierte Komponenten (grau) zählen nicht gegen den Gesamtstatus. Die Job-Daten stammen direkt aus den `tasks.loop`-Objekten der Cogs (`is_running`/`failed`/`next_iteration`), die Kern-Checks aus der Bot-Instanz bzw. `SELECT 1`-Abfragen.

Der Status-Bereich **aktualisiert sich alle 5 Sekunden von selbst** (JSON-Poll auf `/status.json`, nur der Status-Teil, und nur bei echter Änderung; oben steht der „Stand"-Zeitpunkt). Jede Kachel ist **anklickbar** und öffnet die **Vorfall-Historie** dieses Checks (`/status/check/<name>`): ein minütlicher Monitor-Loop zeichnet jede „nicht OK"-Phase (gelb/rot) mit Beginn und – nach Rückkehr auf OK – automatisch dem **Recovery-Zeitpunkt** auf (letzte 10 je Check). Der Owner kann je Vorfall eine **Notiz** hinterlegen.

### Einreichen (öffentlich, anonym)

1. Auf **„Einreichen"** klicken, **Art** wählen (Bug/Feature/Idee), **Titel** (Pflicht) und optional eine **Beschreibung** sowie einen **Namen** (freiwillig, unverifiziert) angeben.
2. Absenden → die Einreichung landet in der **Moderations-Queue** und ist **noch nicht öffentlich** sichtbar.
3. Der Owner bekommt eine **private Discord-DM** über die neue Einreichung.
4. Nach **Freigabe** durch den Owner erscheint die Karte öffentlich im Board.

**Upvotes:** Jede öffentliche Karte kann hochgevotet werden (ein Vote pro Browser/IP), um der Community-Priorisierung zu dienen. Ein Upvote ist kein Anspruch auf Umsetzung.

### Moderation (Owner)

Der Owner meldet sich unter `/admin/login` über **„Login mit Discord“** an. Zugang haben nur die Discord-IDs aus `BOARD_OWNER_ID` und `BOARD_ADMIN_IDS` (Cookie `board_admin`, 7 Tage, mit CSRF-Schutz). Danach kann er:

- **Queue abarbeiten:** Einreichungen **freigeben** (→ öffentlich), **ablehnen** oder **löschen**.
- In der Übersicht je Eintrag schnell **Status / Priorität / Komponente / Version** setzen.
- Über **✏️ Bearbeiten** (`/admin/<id>/edit`) einen Eintrag **voll bearbeiten** – Art, **Titel**, **Beschreibung**, Status, Priorität, Komponente, Version.
- **Kommentare** zu einem Eintrag erfassen (mit Autor). Sie erscheinen öffentlich auf der Detailseite der Karte – nützlich für Rückmeldungen an die Community – und lassen sich einzeln wieder löschen.
- **CSV-Import** der rückwirkenden Projekthistorie (Spalten: `type,title,body,status,component,priority,version,created_at,source`).

Eine **Prioritäten-Legende** (P0 = kritisch/Blocker · P1 = hoch · P2 = mittel · P3 = niedrig) steht sowohl im öffentlichen Board als auch im Admin-Bereich und auf der Editier-Seite.

Nichts wird ohne Freigabe öffentlich – das ist zugleich der wichtigste **Spam-Schutz**.

### Env-Variablen

| Variable | Zweck | Default / Hinweis |
|----------|-------|-------------------|
| `BOARD_ENABLED` | Board an/aus | `false` – erst auf `true` setzen, wenn eingerichtet |
| `BOARD_BIND` | Bind-Adresse | `127.0.0.1` (nur lokal; Reverse-Proxy davor) |
| `BOARD_PORT` | interner Port | `8080` |
| `BOARD_TRUSTED_PROXIES` | Reverse-Proxy-Adressen, deren `X-Forwarded-For` als Client-IP gilt | `127.0.0.1,::1`; andere Absender: Header wird ignoriert |
| `BOARD_PUBLIC_URL` | öffentliche URL (für Links/DM) | darf zunächst **leer** bleiben |
| `BOARD_ADMIN_IDS` | weitere Discord-IDs mit Admin-Rechten im Board | kommagetrennt; Login über Discord (`BOARD_OAUTH_*` nötig) |
| `BOARD_OWNER_ID` | Discord-User-ID für die Einreichungs-DM | leer/0 = DM wird übersprungen (nur Log) |
| `BOARD_DB_FILE` | eigene DB-Datei | Standard `board.db` im Projektordner |
| `BOARD_HASH_SALT` | Geheimer Schlüssel für alle Board-Signaturen (IP-Hashes, Admin-/Mitglieder-Cookies, CSRF, Captcha) | **Pflicht**, mind. 16 Zeichen – mit Platzhalter oder zu kurzem Wert startet das Board **nicht** (Fehler im Log). Erzeugen: `python3 -c "import secrets; print(secrets.token_hex(32))"` |
| `BOARD_OAUTH_CLIENT_ID` / `_SECRET` / `_REDIRECT_URI` | „Login mit Discord“ (Mitglieder und Admins) | ohne Werte kein Login |
| `BOARD_AI_CHAT` | KI-Chat-Fenster für eingeloggte Mitglieder | `true` |
| `BOARD_AI_CHAT_PER_MIN` / `_PER_HOUR` | Nachrichtenlimit je Mitglied | `5` / `40` |

### Starten / Deployen

Das Board läuft **im bestehenden `aam-bot`-Dienst** mit – kein zweiter Prozess, keine eigene Unit. Aktivierung ausschließlich über die `BOARD_*`-Variablen in der `.env` (siehe [Konfiguration](#konfiguration)).

```bash
# 1. In der .env setzen (Beispiel):
#    BOARD_ENABLED=true
#    BOARD_OAUTH_CLIENT_ID=… / BOARD_OAUTH_CLIENT_SECRET=… / BOARD_OAUTH_REDIRECT_URI=…
#    BOARD_HASH_SALT=<langes-zufälliges-salt>
#    BOARD_OWNER_ID=<deine-discord-user-id>      # optional, für die DM
#    BOARD_PUBLIC_URL=https://board.example.com  # optional
# 2. Reverse-Proxy (Caddy) für die öffentliche Domain → 127.0.0.1:8080, z.B.:
#    board.example.com {
#        reverse_proxy 127.0.0.1:8080
#    }
# 3. Deploy wie üblich (beta → main → update.py installiert aiohttp/Jinja2 mit).
sudo systemctl restart aam-bot   # bzw. der Auto-Deploy startet neu
```

Beim ersten aktivierten Start legt das Board seine Tabellen in `BOARD_DB_FILE` selbst an.

### Sicherheit & Datenschutz

- Bindet nur an `127.0.0.1` – **HTTPS und öffentliche Domain macht der Reverse-Proxy** (Caddy/nginx); der aiohttp-Server wird nie direkt exponiert.
- **Moderations-Queue** (nichts öffentlich ohne Freigabe), **Honeypot**, **Rechenaufgabe** und **Rate-Limits** gegen Spam (Board-Startseite 120, `/status.json` und Statusdetails 120, `/stats.json` 60 Abrufe pro Minute und IP, Produktsuche im Konto 30 pro Minute; Upvotes zählen nur, wenn sie vom Board selbst kommen), **CSRF-Schutz** auf Admin-Aktionen, **Jinja2-Autoescape** gegen XSS, Frontend **dark-mode-only**.
- **Mitglieder-Login:** „Login mit Discord“ prüft beim Anmelden, ob die Person auf dem AAM-Server ist. Alle Mitglieder-Bereiche (Karte mit Pins, Liste, Namen und Statistiken, Termin-Zusagen, Mein Konto, KI-Chat, persönlicher Rückblick, Bewertungsdetails, Stern) prüfen das zusätzlich **bei jedem Aufruf** live; wer den Server verlässt, sieht sofort nur noch die öffentliche Ansicht, auch wenn die Sitzung (30 Tage) noch läuft.
- **Cookies:** Alle Board-Cookies (Login, Mitglieds-/Admin-Sitzung, Votes, Intro) sind `HttpOnly` und `SameSite=Lax`; beginnt `BOARD_PUBLIC_URL` mit `https://`, zusätzlich `Secure` (nur über HTTPS gesendet). Das Rücksprungziel nach dem Login wird serverseitig gemerkt, nicht im Cookie.
- **Datenschutz:** Es wird **keine Roh-IP** gespeichert – nur ein aus der IP abgeleiteter **HMAC-SHA3-512-Hash** (mit geheimem `BOARD_HASH_SALT` als Schlüssel) zur Spam-Abwehr und Vote-Dedupe. Der optionale Name ist freiwillig und unverifiziert. Details und die **Nutzungsbedingungen fürs Board** stehen in [`NUTZUNGSBEDINGUNGEN.md`](NUTZUNGSBEDINGUNGEN.md).

### Arten-Finder, Stern und Hilfeseite

**Arten-Finder** (auf `/art`, aufklappbar über der Artenliste): filtert nach Gattung, Preisbereich in EUR (günstigstes passendes Angebot, Fremdwährungen umgerechnet), Shop-Land oder „liefert in die Schweiz“ (Shops aus CH plus `/ch_delivery`-Liste) und „nur lagernd“. Die Filter stehen in der URL (`/art?g=Lasius&pmax=30&land=de&stock=1`), Links lassen sich also teilen. Je Treffer: 🔔 öffnet „Mein Konto“ mit vorausgefülltem Benachrichtigungs-Formular (`/konto?nf=<Art>&nr=<Land>` bzw. `ns=1` für Schweiz), ☆ legt eine Arten-Beobachtung an (nur eingeloggt).

**Stern ☆ = Arten-Beobachtung:** Auf jeder Artenseite (und im Finder) legt ☆ sofort eine Arten-Beobachtung an (wie `/track_price` → „alle Shops beobachten“), wahlweise für die Art oder die ganze Gattung; danach steht dort „★ Wird beobachtet“ mit Link zu Mein Konto. Entfernen geht nur in Mein Konto (dort hinter „Löschen freischalten“). Ohne Login führt der Stern zum Discord-Login.

**Hilfeseite `/hilfe`:** alle User-Befehle aus denselben Texten wie `/help` (bleibt automatisch gleich) mit Beispielen, die Board-Funktionen als Kacheln und häufige Fragen, alles durchsuchbar und in de/en/eo. Eingeloggte Admins sehen zusätzlich die Admin-Befehle. Verlinkt im Header und im Footer.

**Reverse-Proxy:** `hilfe` in die Allowlist aufnehmen.

### Schwarmflug-Radar (`/schwarmflug`)

Liest den bestehenden Schwarmflug-Kanal (`SWARM_CHANNEL_ID`), es gibt kein neues Formular. Neue, bearbeitete und gelöschte Nachrichten werden laufend ausgewertet (`cogs/swarm.py`, `utils/swarm.py`):

- **Regeln zuerst (kostenlos):** die Vorlage 🐜 Art · 🕑 Datum u. Uhrzeit · 🌡️ Temperatur · 🌬️ Wind · 🗺️ Ort · 🌧️ Wetter, auch Freitext wie „Lasius niger in @Bayern, 19 Uhr, 26 °C“. Erkennt cf./sp./Gruppe/s. str., Untergattungen (Chthonolasius → Lasius), abgekürzte Gattungen (L. niger), „A/B“-Alternativen, Zimmer-/Becken-Flüge (zählen nicht zur Karte). Stehen „Datum:“ und „Zeit:“ in getrennten Zeilen, werden beide gelesen („30.03.“ + „12:00“). Füllwörter direkt hinter der Gattung („Lasius ist heute geflogen“, „Formica direkt“) werden nie als Artname genommen, Wörter mit Umlaut ebenso nicht.
- **Kommentare zur eigenen Meldung** zählen nicht doppelt: Nachricht ohne Vorlagenfelder, dieselbe Person, höchstens 3 Stunden nach ihrer Meldung derselben Gattung, ohne eigene Uhrzeit oder Temperatur und ohne genaueren Ort (nur „Deutschland“ oder dieselbe Region) gilt als Kommentar („Das ist mein erster Messor-Flug“). Am echten Kanalverlauf (2019 bis 2026, 3.223 Nachrichten mit Text) erkennen die Regeln in 3.036 Nachrichten eine Art.
- **KI nur als Rückfall** (`SWARM_PARSER_MODEL`) für Nachrichten ohne erkennbare Art; reine Gespräche werden nicht gezählt.
- **Region:** aus der erwähnten Regionsrolle, sonst aus dem Ortstext, sonst aus der Ortsauflösung. Nachträge ohne Ort („Ort: Köln“) bzw. Folge-Meldungen ohne Ort übernehmen den Ort der eigenen Meldung kurz davor.
- **Ortsauflösung** (`utils/geocode.py`): Cache → lokale PLZ-Liste (`data/plz_dach.csv`) → OpenStreetMap Nominatim (`SWARM_OSM_GEOCODING`). Nach der [Nutzungsrichtlinie](https://operations.osmfoundation.org/policies/nominatim/): höchstens 1 Anfrage pro Sekunde (global gesperrt, 1,1 s Abstand), eigener User-Agent, jedes Ergebnis wird gecacht (auch „nicht gefunden“), keine Autovervollständigung, Quellenangabe auf der Seite. Passt das Ergebnis nicht zur Regionsrolle, wird es verworfen.
- **Klärung (`utils/swarm_resolve.py`):** Arten werden mit der Artenliste (AntCat, `utils/species_catalog.py`) abgeglichen: Synonyme → aktueller Name, Tippfehler nur, wenn das Art-Epitheton allein mindestens 80 % ähnlich ist, gleich anfängt und mindestens 5 Buchstaben hat („flawus“ → *flavus*); ist das Epitheton in einer anderen Gattung gültig („Camponotus scutellaris“), wird nicht umgebogen, sondern die KI klärt mit Kontext; Unbekanntes zählt als „Gattung sp.“; der gemeldete Text steht in `raw_label` (für Mitglieder als ⓘ). Orte: Regionsrolle → Region im Text (auch Landschaften und Regierungsbezirke wie Oberlausitz, Unterfranken, Sylt, Kürzel BW/NRW/MV/OÖ, Tippfehler wie „Rehinland-Pfalz“) → Land außerhalb DACH → PLZ/Ortsliste (auch „LK Onsabrück“, „Nähe Schweinfurt“) → OpenStreetMap in DACH → OpenStreetMap weltweit (Treffer im Ausland = Auslandsmeldung) → „s. o.“ übernimmt den Ort der vorherigen eigenen Meldung → KI mit den zwei vorherigen Nachrichten der Person (Haiku, `SWARM_PARSER_MODEL`; ihr Artvorschlag zählt nur, wenn die Artenliste ihn bestätigt) → Heimatregion (nur ohne jede Ortsangabe, ≥ 3 Meldungen aus derselben Region, ≥ 60 %; nur Regionen, nie Punkt, „≈“). Neue Meldungen laufen die Kette sofort durch, alte im Hintergrund (`geo_loop` alle 5 Min., `resolve_loop` alle 10 Min. bis 30 Nachrichten). Beim ersten Start mit Artenliste werden gespeicherte Arten einmal abgeglichen (`swarm_meta.canon_v1`), nach den strengeren Regeln noch einmal aus dem Originaltext (`canon_v2`, ohne manuell korrigierte Meldungen und KI-Ergebnisse); neue Spalten legt die DB-Migration selbst an. Einmalig wird außerdem der Kanalverlauf nachgebessert (`fix_v1`): als Meldung gezählte Kommentare entfernt, Uhrzeiten aus getrennten Zeilen nachgetragen (Wetter dafür neu).
- **Admin `/admin/schwarmflug`:** unklare Orte (ohne Zimmerflüge) mit Stand und Korrekturformular (Region, Ort, Art; gilt bis zur Bearbeitung in Discord, `swarm_override`), Liste der Korrekturen und der abgeglichenen Artnamen mit Spalte „Sicherheit“: **sicher** (Synonym laut Artenliste, Füllwort entfernt, KI von der Artenliste bestätigt, von dir bestätigt oder korrigiert) und **vermutet** (Tippfehler, stehen oben). Vermutete mit ✓ bestätigen oder mit ✗ verwerfen (bleibt nur die Gattung), „Alle vermuteten bestätigen“ auf einmal; unbekannte und verworfene Namen über ein Feld korrigieren (nur Namen, die die Artenliste kennt). Gilt bis zur Bearbeitung der Nachricht in Discord.
- **Admin-Karten:** *Wetter-Abdeckung* (alle Meldungen mit Koordinate, umschaltbar nach Stand: zur Uhrzeit / geschätzte Stunde / offen / nicht abrufbar, oder nach Quelle: Historical Forecast / Vorhersage / Reanalyse, jeweils mit Anzahl; dazu die Zahl der Meldungen nur mit Region) und *Gelernt gegen gemeldet* (je Lernpunkt und Taxon: Tage mit „sehr gut“, davon mit Meldung im Umkreis von 15 km, verglichen mit dem Schnitt aller Tage am Punkt; Tabelle `fc_eval`).
- **Live-Fortschritt:** Kasten „Datensammlung“ auf /schwarmflug (Orte geprüft, Meldungen geklärt, Wetter, Lerndaten, Open-Meteo heute, Pause bei Limit) mit **Restzeit** („Lerndaten fertig in etwa 17 Tagen, um den 10.12.“; Tag für Tag mit dem Budget des jeweiligen Monats gerechnet, `forecast.learn_eta`), aktualisiert sich alle 10 s über `/schwarmflug/status.json`. Aufklappbar die **Lerndaten-Karte**: jeder Lernpunkt umso grüner, je mehr Jahre geladen sind (Popup mit Anzahl und feiner Quelle); Orte mit vielen Meldungen (◆) nur für Mitglieder.
- **Jahre:** neben 48 h / 7 Tage / Saison / Alle lässt sich jedes Jahr einzeln wählen (`?z=2023`).
- **Ausland und unklare Orte:** Ausgewertet (Karte, Steckbriefe, Saisonverlauf, Uhrzeit/Temperatur, Bestimmungshilfe, Jahresvergleich, Prognose, Alarm, Saisonstart) werden nur Meldungen mit Land in DE/AT/CH/LI. Nennt der Ortstext ein anderes Land oder eine bekannte Urlaubsregion (Ländernamen aus Babel/CLDR in de/en/eo plus z. B. Mallorca, Gardasee, Kreta, Dalmatien; „nähe Niederlande“ oder „Grenze zu Tschechien“ zählt nicht), speichert der Bot den Ländercode und fragt keine Ortssuche an. Solche Meldungen stehen in „Neueste Meldungen“ mit 🌍, im Kasten „Aus dem Urlaub“ und im Rückblick als „Meldungen aus dem Ausland“. Meldungen ohne Land und Region (unklarer Ort) sieht nur der Admin unter `/admin/schwarmflug`. Beim Start prüft der Bot vorhandene Meldungen automatisch nach (`reclassify_abroad`), eine Migration von Hand ist nicht nötig. Erfolge zählen weiterhin alle eigenen Meldungen.
- **Board:** Karte (Regionen + für Mitglieder genaue Punkte je Gattung), Zeitraum 48 h / 7 Tage / Saison / alle, Gattungsfilter, „gerade unterwegs“, Saisonverlauf je Kalenderwoche, Uhrzeit- und Temperaturverteilung, Steckbriefe ab 3 Meldungen, neueste Meldungen. Öffentlich ohne Ort, Namen werden nie gezeigt. Auf jeder Artenseite ein Kasten „Schwarmflüge in der Community“.
- **Schwarmflug-Alarm:** in „Mein Konto“ Art oder Gattung + Land/Region wählen (max. 20); alle 5 Minuten PN bei neuen Meldungen der letzten 12 Stunden, Ruhezeiten werden beachtet, eigene Meldungen lösen nichts aus.
- **Was fliegt hier gerade?** (Board, Abschnitt „Bestimmungshilfe“): Tag, Uhrzeit, Region und optional Temperatur eingeben, heraus kommt eine Rangliste der Arten. Gezählt werden nur bis zur Art bestimmte Meldungen (ab 5 je Art) 7 Tage vor und nach dem Kalendertag aus allen Jahren, die gewählte Region dreifach, dann gewichtet nach Uhrzeit (±2 h) und Temperatur (±3 °C). Ausdrücklich nur eine Wahrscheinlichkeit, keine Bestimmung.
- **Wetter zur Flugzeit** (`utils/weather.py`, `SWARM_WEATHER`): alle 20 Minuten für jede Meldung im Freien **mit Koordinate** (auflösbarer Ort), auch wenn eine Temperatur angegeben ist. Gespeichert in eigenen Spalten (`w_temp`, `w_hum`, `w_press`, `w_wind`, `w_cloud`, `w_rain24`), die Angabe aus der Meldung wird nie überschrieben. Fehlt die Temperatur in der Meldung, zählt der Wetterwert in Steckbrief, Diagramm und Bestimmungshilfe als „geschätzt“ (≈). Ohne Uhrzeit gilt die typische Flugzeit der Art (Median, sonst 17 Uhr), gemittelt über ±2 Stunden. Meldungen nur mit Regionsrolle bekommen kein Wetter (ein Bundesland ist zu groß). Quelle [Open-Meteo](https://open-meteo.com/en/license) (Code AGPLv3, Daten CC BY 4.0, Quellenangabe auf der Seite); übertragen werden nur die auf 0,1° gerundete Koordinate (≈ 10 km) und das Datum, je Ort und Tag einmal, höchstens 100 Abfragen je Lauf mit 1,1 s Abstand, jede Zeile im Log (`🌦️ Wetter-Takt`). Laut Open-Meteo gelten für die freie API 10.000 Aufrufe/Tag, 5.000/Stunde und 600/Minute. Quellen: die letzten 7 Tage Forecast API, ab 2023 die [Historical Forecast API](https://open-meteo.com/en/docs/historical-forecast-api) (archivierte hochauflösende Vorhersagemodelle, dieselben wie die Prognose), davor die [Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api) (Standard ECMWF IFS 9 km ab 2017). Außerhalb der Saison (November bis Februar) werden Meldungen ab 2023, die noch mit einer gröberen Quelle nachgetragen wurden, mit der feineren neu abgefragt (Spalte `w_src`). Auch über `/bot jobs` („Schwarmflug · Wetter nachtragen“) startbar. Das Board zeigt je Art bzw. Gattung die mittlere Hälfte von Luftfeuchte, Luftdruck, Wind, Bewölkung und den Anteil mit Regen (ab 1 mm) in den 24 Stunden davor.
- **Jahresvergleich:** mittlerer Flugtag (Median) je Jahr für die Arten mit mindestens 3 Meldungen in mindestens 3 Jahren.
- **Zwei Jahre vergleichen:** Jahr A gegen Jahr B, alle Arten, eine Art oder eine ganze Gattung (ab 10 Meldungen). Saisonkurve als **Anteil der Jahresmeldungen** je Woche (die Community ist gewachsen, absolute Zahlen wären nicht vergleichbar), Tabelle mit erster und letzter Meldung, Höhepunkt, Meldungen und mittlerer Temperatur, dazu ein Satz wie „flog 2025 im Mittel 5 Tage früher als 2019“ (Median, bis 2 Tage gilt als gleich, Aussage erst ab 5 Meldungen je Jahr).
- **Wetter beim Flug je Region:** Karte der Regionen, wählbar Temperatur, Regen in den 24 h davor (Anteil ab 1 mm), Luftfeuchte, Luftdruck, Wind (jeweils Median); der Gattungsfilter der Seite gilt mit. Regionen mit weniger als 3 Meldungen bleiben grau.
- **Flugwetter-Kalender** (sobald Modelle gelernt sind): je Lernpunkt und Kalenderwoche der Anteil der Tage seit 2019 mit gutem Flugwetter für die gewählte Art (Prognose-Stufe gut oder sehr gut), mit ▶-Zeitraffer. Mittel über alle Jahre, keine Vorhersage. Orte mit vielen Meldungen nur für Mitglieder. Berechnet nach jedem Lernlauf in Tabelle `fc_climate` (`forecast.build_maps`, vektorisiert, liefert dieselben Stufen wie die Prognose).
- **Zeitraffer:** ▶ unter der Karte spielt die Saison Woche für Woche ab (Regionen und für Mitglieder die Punkte), mit Schieberegler.
- **Saisonstart** (`swarm_season`): zählt nur, wenn **alles** zutrifft: neue Nachricht (ab dem Einschalten, `swarm_meta.ach_since`, eingelesene alte Posts zählen nicht), im Freien, Region in DE/AT/CH/LI, ab dem **1. März**, nach Regeln erkannt (nicht per KI) und **bestätigt**: eine zweite Person meldet dieselbe Gattung innerhalb von 7 Tagen. Saisonstart ist dann die frühere Meldung. Admins sehen ihn mit `/wartung aktion:saisonstart` und verwerfen einen falschen mit `/swarm_season_reset verwerfen:true` (die Meldung zählt danach nicht mehr, der nächste bestätigte Kandidat wird gesucht). Der Saisonstart zeigt 14 Tage lang einen Hinweis oben auf allen Board-Seiten und einmal ein Intro (`swarmstart<Jahr>`). In „Mein Konto“ lässt sich eine PN zum Saisonstart einschalten (`swarm_alerts.taxon='*'`, höchstens 3 Tage nach dem Start, Ruhezeiten werden beachtet). Meldungen aus dem Urlaub oder ohne Region eröffnen keine Saison.
- **Erfolge:** 🪽 Erster Schwarm (1 Meldung), 🪽 Schwarmbeobachter (10), 🧭 Artenkenner (5 Arten), versteckt 🎉 Saisoneröffnung. Es zählen **nur neue Meldungen ab dem Einschalten** (`swarm_meta.ach_since`), alte Posts bleiben Statistik. Werden direkt nach einer erkannten Meldung geprüft.
- **Schwarmflug-Prognose** (`utils/forecast.py`, `SWARM_FORECAST`):
  - **Punkte:** 35-km-Gitter über DACH (nur innerhalb der Regions-Umrisse aus `data/static_gen/*.geojson`) plus Fundort-Hotspots (0,1°-Zellen mit mindestens 3 Meldungen, Zellmitte). Wöchentlich neu (Montag 4 Uhr).
  - **Vorhersage:** März bis Oktober um 6, 9, 12, 15 und 18 Uhr für heute und morgen über die Forecast API (11 Variablen, `past_days=3`), in Paketen zu 100 Orten mit 12 s Pause (Minutengrenze 600). Je Taxon nur an Punkten in Regionen, in denen es schon gemeldet wurde. Zeitfenster = typische Flugstunden der Art, in denen es warm genug und trocken ist.
  - **Lernen:** Wetter ganzer Saisons (1.3. bis 31.10.) für alle Punkte und Jahre, Hotspots und neueste Jahre zuerst. Ab 2023 aus der Historical Forecast API (gleiche Modelle wie die Prognose), davor aus der Historical Weather API; ältere Quelle wird später durch die feinere ersetzt. Merkmale um 17 Uhr: Temperatur (auch quadratisch), Luftfeuchte, Taupunkt, Regen 24/48/72 h, Luftdruckänderung 12 h, Wind, Bewölkung, Sonnenstrahlung 10 bis 16 Uhr, Bodentemperatur, Bodenfeuchte, Tageshöchstwert, Saisonkurve und Meldeaktivität der Zelle. Flugtag = Meldung des Taxons im Umkreis von 15 km. Je Gattung/Art mit mindestens 40 Flugtagen: logistische Regression mit numpy (L2), übrige Tage als gewichtete Stichprobe (150.000). Sonst Regel aus den Steckbriefen, die höchstens „gut“ erreicht. Gelernt wird im Winter ganztags, in der Saison nur nachts; wöchentlich neu (Montag 3 Uhr) und sobald alle Lerndaten da sind.
  - **Trefferquote:** die letzten zwei Jahre werden beim Lernen zurückgehalten und nachgerechnet: Trennschärfe (AUC) und „so viel häufiger gab es an Tagen mit sehr guter Chance eine Meldung als im Schnitt“. Für diese Prüfung wird auch die Saisonkurve nur aus den Lernjahren gebaut, damit die Testjahre nicht durchsickern. Zum Vergleich stehen darunter die Trennschärfe **ohne Wetter** (nur Jahreszeit) und nur in der **Hauptflugzeit** (Wochen mit mindestens einem Viertel der Spitzenwoche), der Treffer-Anteil absolut („0,2 % statt 0,018 %“, kleine Werte mit zwei gültigen Stellen) und die Zahl der Flugtage in den Testjahren (⚠️ unter 20: Kennzahlen unsicher). Gezählt werden Meldungen im Umkreis, nicht jeder echte Flug. Auf dem Board unter „Wie gut ist die Prognose?“, mit der Vorversion zum Vergleich (`fc_model_hist`; „–“, solange es noch keine gibt). **„nur Saison“:** Bringt das Wetter bei einer Art nachweislich nichts (Trennschärfe weniger als 0,02 über „ohne Wetter“ oder in der Hauptflugzeit unter 0,65), bekommt sie höchstens „gut“ und nie „sehr gut“ (also auch keinen Kanal-Post); die Tabelle markiert sie mit „nur Saison“. Modelle ohne diese Vergleichswerte bleiben unverändert.
  - **Stufen:** möglich / gut / sehr gut = 70/85/95-%-Quantil der Modellwerte in der Saison.
  - **Board:** Karte Heute/Morgen (Regionen öffentlich, Gitterpunkte nur für Mitglieder), Art-Auswahl, Liste mit Regionen, Zeitfenster und Temperatur.
  - **Prognose-Läufe** gelten erst als erledigt, wenn Punkte Wetterdaten bekommen haben; sonst alle 10 Minuten erneut, höchstens 6-mal (dann bleibt die alte Prognose und es steht ein Fehler im Log). Der jüngste fällige Lauf wird auch nach seiner Stunde weiter versucht (Neustart, verspäteter Lauf); ältere offene Läufe gelten als überholt und stehen als Warnung im Log. Bekommen weniger als die Hälfte der Punkte Wetter, steht eine Warnung im Log. Wird der 18-Uhr-Lauf aufgegeben (`bot_flags.fc_failed_18`) oder erst nach 21 Uhr fertig, entfallen Abend-PNs und Post an diesem Tag, mit Warnung im Log. Klappt ein späterer Versuch vor 21 Uhr doch, wird der Vermerk aufgehoben und die PNs gehen raus.
  - **PN am Vorabend** (nach dem 18-Uhr-Lauf bis 21 Uhr) an alle mit Schwarmflug-Alarm, passend zu Art und Region. Stufe in „Mein Konto“: Aus, Selten (sehr gut, Standard), Normal (gut), Oft (möglich). Ruhezeiten werden beachtet, höchstens eine PN pro Tag.
  - **Post im Schwarmflug-Kanal** am Vorabend nur bei „sehr gut“ (nur gelernte Modelle), höchstens einmal pro Tag (`SWARM_FORECAST_POST`; wird vor dem Senden vorgemerkt, damit es keinen Doppelpost gibt; fehlen dem Bot die Rechte im Kanal, entfällt der Post an diesem Tag; bei anderen Fehlern wird die Vormerkung zurückgenommen und bis 21 Uhr erneut versucht).
  - **Budget:** gemeinsamer Tageszähler `om_budget` (vorsichtig gezählt: Orte × ⌈Tage/7⌉ × max(1, Variablen/10)): Prognose 5.000, Wetter-Nachtrag 1.500, Lernen 2.000 in der Saison (nur nachts), im Februar 5.000 und von **November bis Januar** `SWARM_OM_DAILY` minus 300 (300 bleiben für den Wetter-Nachtrag), insgesamt höchstens `SWARM_OM_DAILY` (Standard 8.500, die freie API erlaubt unter 10.000). Zusätzlich gemeinsamer Takt je Minute und Stunde (480 bzw. 4.500, davon 900 je Stunde fürs Lernen gesperrt, damit Wetter und Prognose Luft haben). Bei HTTP 429 15 Minuten Pause (Antwort im Log), erst beim dritten 429 am Tag ruht alles bis Mitternacht. Lerndaten laden vor dem Modelltraining; ohne Modelle wird höchstens einmal am Tag neu trainiert; jede Runde schreibt eine Zeile ins Log (`🔮 Prognose-Takt`). Board-Seiten lösen nie eine Abfrage aus. Das erste Lernen aller Punkte und Jahre dauert je nach Punktzahl einige Wochen; bis dahin laufen Regeln bzw. Modelle aus den schon geladenen Daten. Speicherbedarf der Lerndaten: etwa 100 bis 200 MB.
  - **Admin:** `/wartung aktion:prognose` baut Punkte, lädt ein Stück Lerndaten, lernt neu und rechnet sofort (Budget gilt).
- **Jahresrückblick:** Abschnitt Schwarmflüge (Meldungen, Arten, Mitglieder, Saisonstart, häufigste Art, Höhepunkt) auf dem Board und im Discord-Post, persönlich die eigenen Meldungen.
- **Discord:** `/schwarmflug` (was in den letzten 48 Stunden, der letzten Woche oder dem letzten Monat geflogen ist, nur im Bot-Kanal). `/schwarmflug_vorlage` füllt die angepinnte Vorlage des Kanals aus wie `/bewerten`: Art und Region im Befehl, der Rest in zwei Formularen mit Vorschau, danach Hinweis und reine Vorlage als zwei Nachrichten (am Handy kopiert „Text kopieren“ immer die ganze Nachricht). Admin: `/wartung aktion:schwarmflug` liest den ganzen Kanalverlauf ein (bereits Gelesenes wird übersprungen; direkt über `swarm_rescan alle:true ki:true` auch neu bzw. mit KI).
- **Nach dem Deploy:** `SWARM_CHANNEL_ID` setzen, Bot neu starten, einmal `/wartung aktion:schwarmflug`, danach einmal `/wartung aktion:prognose`. Der Bot braucht im Kanal „Nachrichtenverlauf lesen“ und „Reaktionen hinzufügen“ (✅ auf erkannte neue Meldungen).
- **Reverse-Proxy:** `schwarmflug` in die Allowlist aufnehmen, z. B. `…|konto|intro\.json|hilfe|schwarmflug|chat/|map(/|$)`.

### Mein Konto (`/konto`)

Eine Seite nur für eingeloggte Mitglieder des AAM-Servers (Login mit Discord wie bei Karte und Rückblick). In Discord führt `/konto` per Link dorthin. Alles gilt sofort, auch in Discord. Daten: `utils/account.py`, Seite: `cogs/board.py`, Bot-Teil: `cogs/account.py`.

| Bereich | Inhalt |
|---|---|
| Übersicht | Kacheln (aktive Benachrichtigungen, Produkte, Arten-Beobachtungen, Schlagworte, Termine, Erfolge mit Rang, iNat-Arten und Bewertungen im Jahr) und der eigene KI-Chat-Verbrauch heute in Prozent |
| Benachrichtigungen | Liste mit Status, **pausieren** (`status='paused'`, wird nicht geprüft), wieder aktivieren, löschen; **neu anlegen** mit gleichen Regeln wie `/notification` (Art/Gattung, Namensvorschläge, Länder inkl. „ganze EU“, nur Schweiz, Ausschlüsse, „trotzdem anlegen“) |
| Preise | beobachtete Produkte mit **Zielpreis** (zusätzlich / nur Ziel / leer = aus), entfernen; **Produkte suchen und beobachten** (Produkt-Ebene, Varianten weiter per `/track_price`); Arten-Beobachtungen anlegen und entfernen |
| Einstellungen | Sprache (oder wie der Server), Wochen-Digest, Termin-Erinnerung an/aus, **Ruhezeit**, Shop-Blacklist, Angebots-Schlagworte (inkl. Rückblick wie `/offer_alert add`) |
| Meine Termine | zugesagte Termine mit Absagen und .ics; **persönlicher Kalender-Feed** `/konto/kalender/<id>/<geheim>.ics` nur mit den eigenen Zusagen (neu erzeugen = alter Link ungültig) |
| Karte | eigener Eintrag, Tags ändern, Eintrag löschen (Ort und Sichtbarkeit weiter per `/map_join`) |
| iNaturalist | verknüpfen (Code in der Bio, wie `/inat_verknuepfen`), prüfen, trennen, Statistik und alle gefundenen Arten |
| Erfolge | alle Erfolge mit Fortschritt, versteckte bleiben verdeckt |
| Meine Bewertungen | zugeordnete Bewertungen mit Link zur Nachricht (nur für die Person selbst) |
| PN-Verlauf | Vorschau der PNs, die der Bot von sich aus geschickt hat (Hook auf `Messageable.send`, nur PNs an eine Person, keine Antworten in PN-Gesprächen wie dem KI-Chat) |
| Datenschutz | **alle Daten als JSON** (`/konto/daten.json`, gleicher Umfang wie `/bot export user_id:`), **Löschen je Bereich oder alles**, **überall abmelden** |

**Nicht mehr auf dem Server:** Wer noch eine gültige Sitzung hat, aber den AAM-Server verlassen hat, sieht auf `/konto` nur noch zwei Möglichkeiten: **wieder beitreten** (Button mit `DISCORD_INVITE_URL`, falls gesetzt) oder **alle Daten löschen** (mit Bestätigungs-Haken; danach wird abgemeldet). Alle anderen Aktionen lehnt der Server ab.

**Löschen freischalten:** Alle Lösch-Aktionen (🗑️ bei Benachrichtigungen und Produkten, ✕ bei Beobachtungen, Blacklist und Schlagworten, Termin absagen, Karteneintrag löschen, der ganze Bereich „Daten löschen“) sind ausgeblendet, bis oben der Schalter „Löschen freischalten“ bestätigt wird (Hinweis auf endgültigen Datenverlust). Der Schalter gilt nur bis zum Neuladen der Seite. Der Server prüft das zusätzlich: ohne den Schalter (`unlock=1` im Formular) wird jede Lösch-Aktion abgelehnt.

**Ruhezeit:** In der gewählten Zeit (volle Stunden, deutsche Zeit) werden Verfügbarkeits-, Preis-, Arten- und Angebots-PNs zurückgehalten und danach zugestellt: Verfügbarkeit und Preise beim nächsten regulären Lauf (Vergleichsbasis bleibt unverändert), Angebote über `quiet_offer_queue` (nur wenn noch offen und das Schlagwort noch existiert), die Sammel-PN entfallener Varianten im nächsten stündlichen Lauf. Wochen-Digest (Montag 9 Uhr) und Termin-Erinnerung (18 Uhr) kommen zur festen Zeit.

**Überall abmelden:** Die Board-Cookies sind zustandslos signiert. Gespeichert wird deshalb nur der Zeitpunkt; Sitzungen (Mitglied und Admin), die davor begonnen haben, gelten nicht mehr. Seit 5.3.12 meldet auch jedes normale **Abmelden** (Karte, Board, Admin) überall ab. Ein Abmelde-Link, der von einer fremden Seite aus aufgerufen wird (z. B. als verstecktes Bild), bewirkt nichts: keine Cookies gelöscht, nur Weiterleitung. Alte Browser ohne `Sec-Fetch-Site` müssen dafür einen Referer der eigenen Seite (oder von `BOARD_PUBLIC_URL`) senden.

**Nicht über die Seite löschbar:** Befehlsprotokoll (Moderation, Löschung nach `COMMAND_LOG_RETENTION_DAYS`), das heutige KI-Tagesbudget (Missbrauchsschutz) und eingereichte Termine (öffentlich; die Discord-ID wird beim Löschen entfernt).

**Schutz:** nur eigene Daten (Discord-ID aus der Sitzung), CSRF-Token in jedem Formular, Rate-Limit (40 Aktionen / 5 min, Export 5 / 5 min), `Cache-Control: private, no-store`.

**Reverse-Proxy:** `konto` in die Allowlist aufnehmen (deckt `/konto`, `/konto/<aktion>`, `/konto/daten.json` und `/konto/kalender/…` ab), z. B. `…|rueckblick|inat|konto|intro\.json|hilfe|chat/|map(/|$)`.

### Anlass-Intros

Beim Öffnen einer Board-Seite fragt `static/intro.js` die Route `/intro.json`, ob gerade ein Anlass ansteht, und spielt dann eine kurze Szene (2 bis 3 s, eigene SVG-Ameisen, reines CSS, keine Bibliothek, kein Ton) als Ebene über der Seite. Klick oder Esc überspringt. Bei „Bewegung reduzieren“ im System erscheint nur ein kleines Banner.

| Anlass | Zeitraum (Berlin) |
|---|---|
| persönlich (nur eingeloggt): Jahrestag des Server-Beitritts, neuer Erfolg seit dem letzten Intro, Meilensteine 10/25/50 iNat-Arten und 100 Bewertungen | Jahrestag + 2 Tage; sonst beim nächsten Besuch |
| Neujahr | 31.12. bis 1.1. |
| Weihnachten | 1. bis 26.12. |
| Ostern | Karfreitag bis Ostermontag (berechnet) |
| Halloween + AAM-Server-Geburtstag (seit 31.10.2017) | 31.10. bis 2.11. |
| Bot-Geburtstag (seit 22.06.2026) | 22. bis 24.6., ab 2027 |
| Jahresrückblick | 1.11. bis 31.1. (mit Link) |
| Schwarmflug-Saison | 1.7. bis 31.8. (Quellen: [AntWiki, Lasius niger](https://www.antwiki.org/wiki/Lasius_niger), [Natural History Museum](https://www.nhm.ac.uk/discover/when-why-winged-ants-swarm-nuptial-flight.html)) |
| Frühlingsanfang | 20.3. bis 10.4. |

**Regeln:** Vorrang persönlich vor Feiertag vor Saison. Jeder Anlass kommt je Jahr nur einmal und höchstens ein Intro pro Tag (Cookie `board_intro`: Tag des letzten Intros und gesehene Anlässe, 1 Jahr). Beim ersten Besuch wird bei Erfolgen und Meilensteinen nur der Ist-Stand gemerkt, Altes wird nicht nachgefeiert (`user_prefs.ach_seen_at`, `user_prefs.milestones`). Abschalten in „Mein Konto“ (`user_prefs.intros`). Admins testen jede Szene mit `?intro=<szene>` an einer beliebigen Seite (`newyear`, `xmas`, `easter`, `aam`, `botbday`, `yearreview`, `swarm`, `spring`, `join`, `ach`, `inat`, `reviews`). Auswahl: `utils/intro.py`.

**Reverse-Proxy:** `intro.json` in die Allowlist aufnehmen; `static/intro.js` deckt `static/` schon ab.

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Halter-Karte

Optionale, **datenschutzfreundliche** Karte, auf der sich Community-Mitglieder freiwillig eintragen können, um ungefähr zu sehen, wer in der Nähe ist – plus eine öffentliche Termin-/Event-Ebene (Börsen/Treffen). Standardmäßig **aus** (`MAP_ENABLED=false`).

**Datenschutz-Prinzipien:** Opt-in; nur **grober** Standort (Land + aus der PLZ abgeleitete, **zufällig verschobene** Näherungs-Koordinate, kein genauer Ort/Adresse); der **Discord-Name wird nicht gespeichert**, sondern live aus der ID aufgelöst (euer **Server-Anzeigename**/Nick), auf Wunsch ganz **ausblendbar**; optional nur ein **Vorname** (kein Nachname); **Kontakt** nur, wenn aktiv erlaubt und der Name sichtbar ist (Standard: aus; dann sehen eingeloggte Mitglieder einen Link auf das Discord-Profil, der die Discord-User-ID enthält; anonyme Pins haben nie einen Kontakt-Link); optional nur **grobes PLZ-Gebiet** (letzte zwei Ziffern weg, Pin in der Gebietsmitte, eigene Pin-Farbe; die vollständige PLZ wird auch hier eingegeben, aber nur geprüft und **nicht gespeichert**). Gespeichert werden generell nie die volle PLZ, sondern nur Bundesland/Kanton, die ersten zwei PLZ-Ziffern und die verschobene Koordinate. Der Versatz ist je Person fest (sonst ließe sich durch mehrmaliges Speichern der Mittelpunkt ermitteln) und wird mit einem geheimen Zufallsschlüssel berechnet (HMAC-SHA256, Schlüssel `data/geo_fuzz.key`, 32 Byte, einmalig erzeugt, nicht im Repo); ohne den Schlüssel lässt er sich auch mit bekannter Discord-ID nicht zurückrechnen. Bestehende Pins wurden mit 5.3.11 einmalig umgestellt. Unbekannte PLZ werden abgelehnt. Alle Nutzertexte werden auf der Kartenseite HTML-maskiert, Event-Links nur mit `http(s)://`. Öffentlich sind nur **aggregierte Zahlen** je Region/Land – einzelne Pins und die Halter-Liste sehen nur über **„Login mit Discord"** angemeldete Server-Mitglieder. **Unter 18** → keine Einzel-Anzeige, aber **anonyme Mitzählung** in den Regionszahlen. **Auto-Löschung bei Server-Austritt**, jederzeit selbst löschbar (`/map_remove`) und **jährliche Bestätigung** (ohne Reaktion Löschung im nächsten Zyklus).

**Geografie:** Karte nur für **DACH** (DE/AT/CH/LI, GeoJSON-Choropleth, umschaltbar Bundesland ⇄ PLZ-Gebiet); wer außerhalb lebt, erscheint in einer **Liste** neben der Karte. Karte rein als Vektor/GeoJSON mit **Leaflet** (self-hosted, keine externen Tiles).

**Befehle:** `/map_join` (geführt per Auswahlmenüs und Formular: Land, 18+, Namensanzeige, Kontakt, Einwilligung per Button, dann PLZ/Vorname, Tags und optional **„Auch aktiv in“**), `/map_tags` (Schlagworte), `/map_confirm`, `/map_remove`. Events: `/event_add` (geführt per Formular und Auswahlmenüs; alle dürfen einreichen → Betreiber bekommt eine **PN** zur Freigabe), Admin: `/event_admin offen` · `/event_admin freigeben` · `/event_admin ablehnen` · `/event_admin bearbeiten` (beliebige Felder anpassen) · `/event_admin absagen` (einzelnen Serientermin absagen); `/wartung aktion:Karte` lädt die Geodaten sofort neu. **Freigabe per PN:** Die Betreiber-PN zu jedem Vorschlag hat die Buttons **Freigeben**, **Ablehnen** (mit optionalem Grund) und **Bearbeiten** (Titel, Datum, Uhrzeit, Ende, Ort); sie funktionieren auch nach einem Bot-Neustart. Die einreichende Person bekommt bei Freigabe/Ablehnung automatisch eine PN. **„Auch aktiv in“ (Pendler):** Im letzten Schritt von `/map_join` (nur 18+) lassen sich bis zu **2 weitere Bundesländer/Kantone** wählen (Land wählen → Region; CH in zwei Menüs, da Discord max. 25 Einträge pro Menü erlaubt). Gespeichert wird nur die Region (Tabelle `map_entry_regions`), kein Ort und kein zweiter Pin. Angemeldete Mitglieder sehen es im Pin-Popup und in der Liste („auch aktiv in …“, auch per Suche findbar) sowie im Regions-Popup („+ N auch hier aktiv“). Halter-Zahlen und Färbung zählen nur den Wohnort (keine Doppelzählung); öffentlich wird davon nichts angezeigt. Wechsel auf „unter 18“ und `/map_remove` bzw. Server-Austritt löschen die Regionen mit. **Erneutes `/map_join`** füllt Land, Alter, Optionen, Vorname, Tags und Zusatzregionen aus dem bestehenden Eintrag vor (die PLZ muss erneut eingegeben werden, da sie nie gespeichert wird). **Städte zur Orientierung:** Orte ab 50.000 Einwohnern plus Haupt- und Landeshauptstädte in DE/AT/CH/LI als nicht anklickbare Punkte mit Namen (unter den Pins). Je weiter hineingezoomt, desto mehr Orte; überlappende Namen werden ausgeblendet (nur Punkt). Ein-/Ausschalter „🏙️ Städte“ (wird im Browser gemerkt). Quelle: GeoNames-Länderdumps (CC BY 4.0), erzeugt `data/static_gen/map_cities.json` per `/wartung aktion:Karte` bzw. `MAP_GEODATA_AUTO`; deutsche Schreibweise der Namen über die PLZ-Daten. Ohne Datei läuft die Karte ohne Städte. **Farben & Barrierefreiheit:** Umschalter „🎨 Farben“ mit *Standard*, *Farbsehschwäche* (Okabe-Ito-Palette für Kategorien, viridis für Mengen) und *Hoher Kontrast* (Okabe-Ito + cividis, weiße Ränder, größere Marker). Die Wahl wird nur im Browser gespeichert (`localStorage`), per Link wählbar mit `/map?colors=standard|cvd|contrast`; meldet der Browser `prefers-contrast: more`, startet die Karte im Kontrast-Modus. Unabhängig vom Modus unterscheiden sich Marker auch über die Form (WCAG 1.4.1): Halter = gefüllter Kreis, grobes PLZ-Gebiet = Ring, Termin = Quadrat mit Symbol je Art; eine Legende zeigt die Regionsstufen. **Kartenseite:** Tag-Filter (UND-Verknüpfung, wirkt auf Pins und Liste), Pin-Clustering mit Leaflet.markercluster (MIT; wird wie Leaflet per `/wartung aktion:Karte` bzw. `MAP_GEODATA_AUTO` nach `data/static_gen/` geladen, ohne Datei ungeclustert), je Termin **„In Kalender“** (Einzeltermin als .ics) und **„Ich gehe hin“** (Teilnahme am nächsten Vorkommen, nur eingeloggt; am Vortag um 18 Uhr kommt eine **Erinnerungs-PN**; Anzahl und Namen sehen nur eingeloggte Mitglieder, Tabelle `map_event_rsvp`, Löschung 30 Tage nach dem Termin und beim Server-Austritt). Termine zusätzlich als **abonnierbarer ICS-Feed** `/map/events.ics` (RFC 5545: Zeitzone Europe/Berlin, ganztägige und mehrtägige Termine, Wiederholungen via RRULE/EXDATE, Abruf-Empfehlung 12 h). Auf der Kartenseite (Ansicht „Termine“) gibt es den Bereich **„Termine abonnieren“** mit `webcal://`-Button und kopierbarem Link (z. B. für Google Kalender: „Weitere Kalender hinzufügen → Per URL“). Für einen korrekten Link muss `BOARD_PUBLIC_URL` gesetzt sein. Mit Endzeit wird das echte Ende ausgeliefert; ist nur ein Enddatum angegeben, endet der Termin im Feed um 23:59 des letzten Tages. **Statistiken (`/map/stats.json`, `static/map_stats.js`):** ausklappbarer Kasten „📊 Statistiken“ – am Desktop unter der Karte, mobil zwischen Karte und Liste; Daten werden erst beim Aufklappen geladen, der Auf/Zu-Zustand wird nur im Browser gemerkt. *Öffentlich:* Kennzahlen (Halter, Länder, Regionen, kommende Termine), Top-5-Regionen, neue Einträge pro Monat (aktuelle Einträge nach Eintragsmonat, 12 Monate), Ländervergleich DE/AT/CH/LI/International, kommende Termine je Art und nächster Termin. *Mitglieder zusätzlich:* beliebteste Tags (Anteil der sichtbaren Einträge), Halter im Umkreis von 25/50/100 km um den eigenen (verschobenen) Pin, Kontaktbereitschaft gesamt und in der eigenen Region, beliebteste Termine nach Zusagen, eigene Zusagen und Regionen ohne Halter. **Datenschutz:** Ohne Login werden Zahlen unter 3 (`MAP_PUBLIC_MIN`) als „< 3“ angezeigt – in den Statistiken (auch Anzahl Länder und Regionen), in den Regions-/PLZ-Popups (`/map/regions.json`) und in der öffentlichen Länderliste. Neue Einträge pro Monat erscheinen öffentlich erst ab 3, sonst als 0; Mitglieder sehen alles genau. Bei Zusagen zu Terminen erscheinen anonyme Personen als „anonym“. Unter-18-Einträge zählen nur in den Gesamtzahlen, nie in Tag-, Umkreis- oder Kontakt-Statistiken. **Rechte Spalte (unter Liste/Terminen):** Kasten **„🙌 Mitmachen“** (Kurzanleitung `/map_join`, `/map_tags`, `/event_add`, „Ich gehe hin“; optional Button „Discord-Server beitreten“ über `DISCORD_INVITE_URL`) und Kasten **„🤝 Partner“**. Partner kommen aus `legal/partners.json` (Vorlage `legal/partners.example.json`, max. 6 Einträge: `name`, `url` (nur https), `text` (max. 140 Zeichen), `logo`). Logos werden **selbst gehostet** aus `legal/partners/` ausgeliefert (`/partner-logo/<datei>`, nur PNG/JPG/WebP, nur in der Liste eingetragene Dateien) – es werden keine fremden Server geladen. Sobald Partner eingetragen sind, ist der Kasten mit **„Anzeige“** gekennzeichnet (§ 6 DDG) und die Links tragen `rel="sponsored"`. Ohne Datei erscheint auf der Karte ein Platzhalter mit Link zum Kontaktformular im Impressum (`/impressum#kontakt`). Sind Partner eingetragen, zeigen **alle anderen Board-Seiten** zusätzlich eine schmale, als „Anzeige“ gekennzeichnete **Partner-Leiste über dem Footer** (ohne Partner keine Leiste; auf der Karte keine doppelte Leiste). Beide sind gitignored. **Partner-Arten:** Feld `art` in `partners.json`: `verein` (Vereine/Projekte, gegenseitige Verlinkung, **ohne** „Anzeige“) oder `shop` (Standard; Shops/Hersteller gegen Community-Vorteil, **mit** „Anzeige“ je Eintrag und `rel="sponsored"`), optional `code` (Community-Rabattcode, nur bei `shop`). **Seiten `/partner` („Partner werden“: Regeln, nur Partnerschaften ohne Geld) und `/gewinnspiel` (Teilnahmebedingungen für Gewinnspiele auf dem AAM-Discord)** – Inhalt wie bei Impressum/Datenschutz aus `legal/partner.html` bzw. `legal/gewinnspiel.html` (gitignored), Vorlagen `legal/partner.example.html` / `legal/gewinnspiel.example.html`; verlinkt im Footer und im Partner-Kasten. Reverse-Proxy: `partner|gewinnspiel` in die Allowlist (deckt auch `/partner-logo/` ab).

**Konfiguration (.env):** `MAP_ENABLED`, `MAP_GUILD_ID`, `MAP_JITTER_METERS` (Standard 3000), `MAP_MAX_ZOOM` (10), `MAP_REMIND_MONTHS` (12), `MAP_DELETE_MONTHS` (24), `MAP_GEODATA_AUTO` (Geodaten selbst laden) + `MAP_GEODATA_REFRESH_DAYS` (30) sowie für den Mitglieder-Login `BOARD_OAUTH_CLIENT_ID` / `BOARD_OAUTH_CLIENT_SECRET` / `BOARD_OAUTH_REDIRECT_URI` (Discord-OAuth2, nur Scope `identify`; Secrets **nicht** committen). Die Einreichungs-PN nutzt `BOARD_OWNER_ID`.

**Externe Geodaten:** Der Bot besorgt sie **vollautomatisch** (`MAP_GEODATA_AUTO=true`, Intervall `MAP_GEODATA_REFRESH_DAYS`, oder manuell `/wartung aktion:Karte`) über `utils/map_geodata.py` – alles stabile, offen lizenzierte Direkt-Quellen, **ohne** amtliche ZIPs oder Konvertierung: **Leaflet** (BSD-2; Leaflet und Leaflet.markercluster mit festem SHA-256 in `PINNED_SHA256`, für Leaflet die offiziellen SRI-Werte von leafletjs.com – eine abweichende Datei und jede neue .js/.css-Datei ohne festen Hash werden nicht übernommen und stehen als Fehler im Log; eine vorhandene alte Datei bleibt dann in Gebrauch; ob eine Datei unverändert ist, entscheidet der Inhalt, nicht die Größe), **geoBoundaries** (GeoJSON-Umrisse DE/AT/CH-Bundesländer/Kantone + LI; Lizenz je Land laut geoBoundaries-Metadaten: DE BKG dl-de/by-2-0, AT BEV CC BY-SA 2.0, CH swisstopo, LI OpenStreetMap ODbL – Tabelle `BOUNDARY_CREDITS` in `utils/map_geodata.py`, beim Laden mit den Metadaten abgeglichen) und die **GeoNames-PLZ-Dumps** (CC BY 4.0 → `data/plz_dach.csv` mit PLZ, Ort, Bundesland/Kanton, Koordinaten). Ohne den PLZ-Datensatz (z. B. vor dem ersten Download) läuft ein grober PLZ-Leitziffer-Fallback; sobald er geladen ist, werden unbekannte PLZ abgelehnt. **Pflicht-Attribution** (je Land Bereitsteller, Lizenz mit Link, Hinweis „vereinfacht“ · GeoNames · Leaflet) steht auf der Karten- und der Schwarmflug-Seite.

**Server:** nginx-Allowlist um `/map`, `/map/login`, `/map/callback`, `/map/regions.json`, `/map/pins.json`, `/map/list.json`, `/map/events.json`, `/map/stats.json`, `/map/events.ics`, das Präfix `/partner-logo/` sowie das Präfix `/map/events/` (Einzeltermin-Download `/map/events/<id>.ics`, Teilnahme `POST /map/events/<id>/rsvp`) erweitern; im Discord Developer Portal die Redirect-URI eintragen.

> Hinweis: Vor Go-Live Datenschutzerklärung/Impressum rechtlich prüfen lassen (die Texte sind bereits um die Karte ergänzt).

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)

---

## Credits & Danksagung

Dieser Bot steht auf den Schultern anderer – vielen Dank an:

- **[Antony-Bot](https://github.com/deso85/Antony) von deso85** – ein großartiger Community-Bot für die Ameisenhaltung. Die Idee, Shop-Angebote **pro Variante** aufzuschlüsseln (`/sells`, `/offers`) und variantengenau zu tracken, ist von seinem `!sells`/`!offers` inspiriert. Dickes Lob und Danke dafür! 🐜👑
- **[antcheck.info](https://antcheck.info)** – Datenquelle für Shops, Produkte, Varianten und Preise (Grabber + Preis-Tracking).
- **[Frankfurter API](https://www.frankfurter.app)** – kostenlose Währungsumrechnung (EUR-Hinweise, EZB-Kurse).
- **[fawazahmed0/exchange-api](https://github.com/fawazahmed0/exchange-api)** – offene, key-lose Wechselkurse als Fallback (150+ Währungen inkl. TWD).
- **[iNaturalist](https://www.inaturalist.org)** – öffentliche API für die iNat-Statistik (Bestimmung, Besitzer, Datum der Beobachtungen).
- **[AntCat](https://antcat.org)** – World Catalog of Ants (REST-API `antcat.org/v1`) als **maßgebliche** Datenquelle für die Ameisen-Artenliste (Namensprüfung, Tippfehler-Vorschläge, Synonym-Auflösung, `canonical_species`). Danke an Brian Fisher & das AntCat-Team.
- **[Anthropic Claude](https://www.anthropic.com)** – KI (Claude Haiku) für den Review- und Rabattcode-Parser sowie den optionalen KI-Chat.
- **[Google Sheets / gspread](https://github.com/burnash/gspread)** – Ablage der Shopbewertungen.
- **[Wikipedia](https://www.wikipedia.org)** (CC BY-SA 4.0) und **[GBIF](https://www.gbif.org)** – Kurzbeschreibung und Verbreitung der Arten auf den Artseiten.
- **[Leaflet](https://leafletjs.com)**, **[geoBoundaries](https://www.geoboundaries.org)** und **[GeoNames](https://www.geonames.org)** – Halter-Karte (Karte, Umrisse, PLZ und Städte).
- **[py-cord](https://pycord.dev)** – Discord-Bibliothek (Slash Commands, Interaktionen).
- **[Babel](https://babel.pocoo.org) (CLDR)** – lokalisierte Länder-/Sprachnamen.
- **[matplotlib](https://matplotlib.org)** – lokal gerenderte Preisverlauf- und Ranking-Diagramme.
- **[aiohttp](https://docs.aiohttp.org)** + **[Jinja2](https://jinja.palletsprojects.com)** – Webserver und Templates des Feedback-Boards.

> Alle genannten Dienste/Bibliotheken gehören ihren jeweiligen Rechteinhabern; die Nennung erfolgt als Dank und Quellennachweis, nicht als Anspruch auf eine Zugehörigkeit.

[↑ Zum Inhaltsverzeichnis](#inhaltsverzeichnis)
