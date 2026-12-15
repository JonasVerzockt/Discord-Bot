-- utils/schema.sql – Tabellen der Haupt-Datenbank (data/antcheckbot.db).
-- Wird beim Start von utils/db.py:init_db() per executescript ausgeführt; alle Befehle
-- sind idempotent (CREATE … IF NOT EXISTS). Spalten-Ergänzungen an bestehenden Tabellen
-- laufen als Migrationen in init_db(), nicht hier.

-- AntCheckBot-Tabellen
CREATE TABLE IF NOT EXISTS server_settings (
    server_id  INTEGER PRIMARY KEY,
    channel_id INTEGER,
    language   TEXT    DEFAULT 'en'
);

CREATE TABLE IF NOT EXISTS user_settings (
    user_id  INTEGER PRIMARY KEY,
    language TEXT    DEFAULT 'en'
);

CREATE TABLE IF NOT EXISTS shops (
    id             INTEGER PRIMARY KEY,
    name           TEXT,
    country        TEXT,
    url            TEXT,
    average_rating REAL,
    url_override   TEXT   DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id                TEXT    NOT NULL,
    species                TEXT    NOT NULL,
    regions                TEXT    NOT NULL,
    status                 TEXT    DEFAULT 'active',
    excluded_species       TEXT,
    server_id              INTEGER,
    created_at             TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    notified_at            TIMESTAMP,
    pending_feedback_until TIMESTAMP,
    UNIQUE(user_id, species, regions)
);

CREATE TABLE IF NOT EXISTS user_shop_blacklist (
    user_id TEXT NOT NULL,
    shop_id TEXT NOT NULL,
    PRIMARY KEY (user_id, shop_id)
);

CREATE TABLE IF NOT EXISTS shop_name_mappings (
    external_name TEXT    PRIMARY KEY,
    shop_id       INTEGER,
    FOREIGN KEY (shop_id) REFERENCES shops(id)
);

CREATE TABLE IF NOT EXISTS server_user_mappings (
    user_id   TEXT    NOT NULL,
    server_id INTEGER NOT NULL,
    PRIMARY KEY (user_id, server_id)
);

CREATE TABLE IF NOT EXISTS user_seen_products (
    user_id    TEXT NOT NULL,
    product_id TEXT NOT NULL,
    PRIMARY KEY (user_id, product_id)
);

CREATE TABLE IF NOT EXISTS global_stats (
    key   TEXT    PRIMARY KEY,
    value INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS server_info (
    server_id    INTEGER PRIMARY KEY,
    server_name  TEXT,
    member_count INTEGER,
    created_at   TEXT,
    icon_url     TEXT,
    splash_url   TEXT,
    banner_url   TEXT,
    description  TEXT
);

CREATE TABLE IF NOT EXISTS eu_countries (
    code TEXT PRIMARY KEY
);

-- Review-Bot-Tabellen
CREATE TABLE IF NOT EXISTS review_tracking (
    message_id TEXT    PRIMARY KEY,
    sheet_row  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS review_pending (
    message_id TEXT PRIMARY KEY,
    reason     TEXT NOT NULL,
    identifier TEXT DEFAULT ''
);

-- CH-Lieferliste (manuell hinzugefügte Shops)
CREATE TABLE IF NOT EXISTS ch_delivery_shops (
    shop_id   TEXT PRIMARY KEY,
    added_by  TEXT,
    added_at  TEXT DEFAULT (datetime('now')),
    approved  INTEGER NOT NULL DEFAULT 1        -- 0 = Vorschlag wartet auf Admin-Freigabe
);

-- Preis-Tracking: User -> beobachtete Produkte
CREATE TABLE IF NOT EXISTS user_price_tracking (
    user_id           TEXT    NOT NULL,
    product_id        INTEGER NOT NULL,
    variant_id        INTEGER NOT NULL DEFAULT 0,
    variant_title     TEXT    NOT NULL DEFAULT '',
    species           TEXT    NOT NULL DEFAULT '',
    product_title     TEXT    NOT NULL DEFAULT '',
    product_url       TEXT    NOT NULL DEFAULT '',
    shop_name         TEXT    NOT NULL DEFAULT '',
    shop_id           TEXT    NOT NULL DEFAULT '',
    currency_iso      TEXT    NOT NULL DEFAULT 'EUR',
    last_notified_min REAL,
    last_notified_max REAL,
    target_price      REAL,
    target_mode       TEXT,
    added_at          TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, product_id, variant_id)
);

-- Arten-Beobachtung (alle Shops) – vormals in price_tracking.py erzeugt
CREATE TABLE IF NOT EXISTS user_species_watch (
    user_id    TEXT    NOT NULL,
    species    TEXT    NOT NULL,
    is_genus   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, species)
);

CREATE TABLE IF NOT EXISTS user_species_watch_seen (
    user_id         TEXT    NOT NULL,
    watched_species TEXT    NOT NULL,
    product_id      INTEGER NOT NULL,
    last_min        REAL,
    last_max        REAL,
    currency        TEXT,
    PRIMARY KEY (user_id, watched_species, product_id)
);

-- Pro-Variante-Baseline für Arten-Beobachtungen: erlaubt dem Alert, ALLE
-- geänderten/neuen/entfallenen Varianten eines Produkts einzeln aufzulisten
-- (statt nur der aggregierten Min/Max-Spanne).
CREATE TABLE IF NOT EXISTS user_species_watch_variant_seen (
    user_id         TEXT    NOT NULL,
    watched_species TEXT    NOT NULL,
    product_id      INTEGER NOT NULL,
    variant_id      INTEGER NOT NULL,
    variant_title   TEXT,
    last_price      REAL,
    currency        TEXT,
    PRIMARY KEY (user_id, watched_species, product_id, variant_id)
);

-- Entfallene Varianten (Arten-Beobachtung) werden hier gesammelt und EINMAL
-- täglich zu fester Zeit als Übersicht verschickt (statt bei jedem Stundencheck).
CREATE TABLE IF NOT EXISTS pending_variant_removed (
    user_id         TEXT    NOT NULL,
    watched_species TEXT    NOT NULL,
    product_id      INTEGER NOT NULL,
    variant_id      INTEGER NOT NULL,
    variant_title   TEXT,
    last_price      REAL,
    currency        TEXT,
    product_title   TEXT,
    shop_name       TEXT,
    antcheck_url    TEXT,
    detected_at     TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, watched_species, product_id, variant_id)
);

-- KI-Chat: Tagesbudget (user_id = 0 -> global) – vormals in utils/ai_chat.py
CREATE TABLE IF NOT EXISTS ai_chat_budget (
    date     TEXT    NOT NULL,
    user_id  INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL    NOT NULL DEFAULT 0.0,
    PRIMARY KEY (date, user_id)
);

-- Schalter des Betreibers (z. B. ai_chat_enabled = '0' → KI-Chat in Discord und im Board aus)
CREATE TABLE IF NOT EXISTS bot_flags (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_by TEXT
);

-- KI-Chat: einmalige Erhöhung der GLOBALEN Limits für den laufenden Zeitraum
-- (scope day|month|year, period_key = YYYY-MM-DD | YYYY-MM | YYYY). Verfällt mit dem Zeitraum.
CREATE TABLE IF NOT EXISTS ai_chat_budget_extra (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    scope      TEXT    NOT NULL,
    period_key TEXT    NOT NULL,
    amount_usd REAL    NOT NULL,
    note       TEXT,
    granted_by TEXT,
    created_at TEXT    NOT NULL DEFAULT (datetime('now'))
);
-- KI-Chat: Gutschrift für eine Person über ihr persönliches Tageslimit hinaus, gilt bis verbraucht.
CREATE TABLE IF NOT EXISTS ai_chat_user_credit (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    amount_usd    REAL    NOT NULL,
    remaining_usd REAL    NOT NULL,
    note          TEXT,
    granted_by    TEXT,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now')),
    used_up_at    TEXT,
    notified      INTEGER NOT NULL DEFAULT 0,
    revoked       INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_ai_credit_user ON ai_chat_user_credit (user_id);

-- KI-Chat: Konversations-Historie (Key: Discord-Message-ID der Bot-Antwort)
CREATE TABLE IF NOT EXISTS ai_chat_history (
    message_id   INTEGER PRIMARY KEY,
    user_id      INTEGER NOT NULL,
    channel_id   INTEGER NOT NULL,
    history_json TEXT    NOT NULL,
    created_at   TEXT    NOT NULL,
    expires_at   TEXT    NOT NULL,
    model        TEXT    DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_ai_history_expires
    ON ai_chat_history (expires_at);

-- KI-Chat: zuletzt gewaehltes Modell pro User (fuer Vorauswahl im Dropdown)
CREATE TABLE IF NOT EXISTS ai_chat_user_model (
    user_id    INTEGER PRIMARY KEY,
    model      TEXT    NOT NULL,
    updated_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- KI-Chat: kumulierte Ausgaben pro User je Zeitraum (Tag/Woche/Monat/Jahr).
-- Reines Ledger fuer den DSGVO-Datenexport – KEINE Abfrage-Befehle darauf.
-- period_type: 'day'|'week'|'month'|'year'; period_key z.B. 2026-07-23 / 2026-W30 / 2026-07 / 2026
CREATE TABLE IF NOT EXISTS ai_chat_user_spend (
    user_id     INTEGER NOT NULL,
    period_type TEXT    NOT NULL,
    period_key  TEXT    NOT NULL,
    cost_usd    REAL    NOT NULL DEFAULT 0,
    updated_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, period_type, period_key)
);

-- Rabattcode-Tracker: bereits an Haiku geschickte Nachrichten (nur einmal parsen)
CREATE TABLE IF NOT EXISTS discount_scanned (
    message_id TEXT PRIMARY KEY,
    scanned_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Rabattcode-Tracker: extrahierte Codes (mehrere pro Nachricht möglich)
-- status_override: NULL = automatisch (Datumslogik), 'valid' = manuell gültig,
--                  'invalid' = manuell deaktiviert
CREATE TABLE IF NOT EXISTS discount_codes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id      TEXT    NOT NULL,
    shop            TEXT    NOT NULL DEFAULT '',
    shop_url        TEXT    NOT NULL DEFAULT '',
    code            TEXT    NOT NULL,
    discount        TEXT    NOT NULL DEFAULT '',
    valid_from      TEXT,
    valid_until     TEXT,
    is_permanent    INTEGER NOT NULL DEFAULT 0,
    min_order       TEXT,
    message_date    TEXT,
    author          TEXT,
    author_id       TEXT,                 -- Discord-ID (Zuordnung für Auskunft/Löschung)
    status_override TEXT,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    UNIQUE(message_id, code, shop)
);

CREATE INDEX IF NOT EXISTS idx_discount_until
    ON discount_codes (valid_until);

-- Wochen-Digest: Opt-in-Abonnenten (nur diese bekommen die DM)
CREATE TABLE IF NOT EXISTS digest_subscribers (
    user_id       TEXT    PRIMARY KEY,
    subscribed_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- Baseline für "neue Arten" im Wochen-Digest (Diff gegen aktuelles shops_data)
CREATE TABLE IF NOT EXISTS known_species (
    species    TEXT    PRIMARY KEY,
    first_seen TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- Baseline für "neue Shops" im Wochen-Digest
CREATE TABLE IF NOT EXISTS known_shops (
    shop_id    TEXT    PRIMARY KEY,
    name       TEXT,
    first_seen TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- Erfolge (Achievements): freigeschaltete Erfolge pro User
CREATE TABLE IF NOT EXISTS achievements (
    user_id        TEXT    NOT NULL,
    achievement_id TEXT    NOT NULL,
    unlocked_at    TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, achievement_id)
);

-- Leichtes Event-Log für Aktions-/Versteckt-Erfolge (z.B. Befehlsnutzung, Zielpreis-Treffer)
CREATE TABLE IF NOT EXISTS user_events (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT    NOT NULL,
    event   TEXT    NOT NULL,
    ts      TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_user_events_user ON user_events (user_id);

-- Befehls-Nutzungsprotokoll (Moderation); Kanal-Posts separat, DB-Retention per Cleanup
-- Lieferzeit je Bewertung (Kalendertage Bestellung → Ankunft), aus dem Review-Text.
-- shop = Domain wie in der Bewertungstabelle (clean_shop_name).
CREATE TABLE IF NOT EXISTS review_delivery (
    message_id   TEXT PRIMARY KEY,
    shop         TEXT NOT NULL,
    days         INTEGER,             -- NULL = keine Angabe (bereits ausgewertet)
    review_date  TEXT,                -- YYYY-MM-DD
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_review_delivery_shop ON review_delivery (shop);

-- Wer hat welche Bewertung geschrieben – NUR für den persönlichen Rückblick (/rueckblick,
-- nur für die Person selbst sichtbar). Die Bewertungstabelle (Sheet) bleibt anonym.
-- rating NULL = Bewertung keiner Tabellenzeile zugeordnet.
CREATE TABLE IF NOT EXISTS review_authors (
    message_id   TEXT PRIMARY KEY,
    user_id      TEXT NOT NULL,
    review_date  TEXT NOT NULL,       -- YYYY-MM-DD
    shop         TEXT NOT NULL DEFAULT '',
    rating       REAL
);
CREATE INDEX IF NOT EXISTS idx_review_authors_user ON review_authors (user_id, review_date);

-- iNaturalist-Statistik (ersetzt den früheren Wettbewerb mit Google-Tabelle).
-- Bestätigte Verknüpfung Discord-Konto ↔ iNat-Konto (/inat_verknuepfen, Code im iNat-Profil).
CREATE TABLE IF NOT EXISTS inat_accounts (
    discord_id    TEXT PRIMARY KEY,
    inat_user_id  INTEGER NOT NULL UNIQUE,
    inat_login    TEXT NOT NULL,
    verified_at   TEXT NOT NULL
);
-- Offene Verknüpfungs-Codes (1 Stunde gültig).
CREATE TABLE IF NOT EXISTS inat_link_codes (
    discord_id  TEXT PRIMARY KEY,
    inat_login  TEXT NOT NULL,
    code        TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
-- Gepostete Beobachtungen. Gezählt wird nur, wenn inat_user_id zum verknüpften Konto passt.
CREATE TABLE IF NOT EXISTS inat_obs (
    obs_id        INTEGER PRIMARY KEY,
    discord_id    TEXT NOT NULL,
    message_id    TEXT,
    posted_at     TEXT NOT NULL,          -- UTC
    inat_user_id  INTEGER,
    observed_on   TEXT,                   -- YYYY-MM-DD laut iNat
    taxon_id      INTEGER,
    taxon_name    TEXT,
    taxon_rank    TEXT,
    ancestors     TEXT,                   -- JSON-Liste der Vorfahren-IDs
    is_ant        INTEGER NOT NULL DEFAULT 0,
    missing       INTEGER NOT NULL DEFAULT 0,   -- 1 = bei iNat gelöscht/nicht gefunden
    checked_at    TEXT                    -- NULL = noch nicht von der API geprüft
);
CREATE INDEX IF NOT EXISTS idx_inat_obs_user ON inat_obs (discord_id);
CREATE TABLE IF NOT EXISTS inat_posted_months (
    month      TEXT PRIMARY KEY,          -- YYYY-MM, verhindert Doppel-Posts
    posted_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Saison-Verfügbarkeit: je Tag und Art die Zahl der Shops mit lagerndem Angebot
-- (Maximum über die stündlichen Läufe des Tages). species_key '*' markiert, dass der
-- Tag erfasst wurde (fehlende Art an so einem Tag = 0 Shops).
CREATE TABLE IF NOT EXISTS species_stock_daily (
    day          TEXT NOT NULL,       -- YYYY-MM-DD (Berlin)
    species_key  TEXT NOT NULL,       -- kanonischer Artname, klein
    shops        INTEGER NOT NULL,
    PRIMARY KEY (day, species_key)
);
CREATE INDEX IF NOT EXISTS idx_species_stock_key ON species_stock_daily (species_key, day);

-- Jahresrückblick: bereits gepostete Jahre (verhindert Doppel-Posts nach Neustart).
CREATE TABLE IF NOT EXISTS year_review_posted (
    year       INTEGER PRIMARY KEY,
    posted_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Öffentliche Nutzungsstatistik: Monatssummen (überdauern die Command-Log-Retention).
-- metric: 'calls' | 'users' | 'cmd:<befehl>'; nur Befehle für alle (keine Admin-Befehle).
CREATE TABLE IF NOT EXISTS usage_monthly (
    month   TEXT    NOT NULL,      -- YYYY-MM
    metric  TEXT    NOT NULL,
    value   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (month, metric)
);

CREATE TABLE IF NOT EXISTS command_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     TEXT,
    user_name   TEXT,
    command     TEXT,
    params      TEXT,
    channel_id  TEXT,
    server_id   TEXT,
    status      TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_command_log_created ON command_log (created_at);
CREATE INDEX IF NOT EXISTS idx_command_log_user ON command_log (user_id);

-- Benutzerdefinierte Text-Befehle ("Tags"): von Admins angelegt, per /tag abrufbar.
-- content = Rohtext inkl. Markdown; admin_only = nur Admins dürfen abrufen;
-- as_embed = als Embed statt Klartext posten.
CREATE TABLE IF NOT EXISTS custom_commands (
    name        TEXT    PRIMARY KEY,   -- kleingeschrieben, eindeutig
    content     TEXT    NOT NULL,
    description TEXT    DEFAULT '',     -- Kurzbeschreibung (in der /info-Autocomplete)
    admin_only  INTEGER NOT NULL DEFAULT 0,
    as_embed    INTEGER NOT NULL DEFAULT 0,
    created_by  TEXT,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT,
    uses        INTEGER NOT NULL DEFAULT 0
);

-- Schlagwort-Alerts für den Angebote-Kanal (/offer_alert)
CREATE TABLE IF NOT EXISTS offer_keywords (
    user_id     TEXT NOT NULL,
    keyword     TEXT NOT NULL,          -- normalisiert (klein, getrimmt)
    keyword_raw TEXT,                    -- Originaleingabe für die Anzeige
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, keyword)
);
-- Bereits gemeldete Treffer (Dedup: kein Doppel-Alert je User+Nachricht+Schlagwort)
CREATE TABLE IF NOT EXISTS offer_alert_seen (
    user_id    TEXT NOT NULL,
    message_id TEXT NOT NULL,
    keyword    TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, message_id, keyword)
);
-- Fortschritt des Vorwärts-Scanners (zuletzt verarbeitete Nachricht)
CREATE TABLE IF NOT EXISTS offer_cursor (
    id              INTEGER PRIMARY KEY CHECK (id = 1),
    last_message_id TEXT
);
-- Zuordnung Alert-PN → (User, Schlagwort) für den Reaktions-Lebenszyklus (✅/🔄)
CREATE TABLE IF NOT EXISTS offer_alert_msgs (
    message_id TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL,
    keyword    TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
-- Zurückgestellte Angebote (Nachtruhe 23–9 bzw. Admin-⏸️): werden nicht sofort
-- gemeldet, sondern jeden Scan neu geprüft und nach Wegfall des Grundes nachgeliefert.
CREATE TABLE IF NOT EXISTS offer_deferred (
    message_id TEXT PRIMARY KEY,
    reason     TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ── Halter-Karte (Map) ──────────────────────────────────────────────────────
-- Opt-in-Einträge. Der Discord-Name wird NICHT gespeichert (live über user_id
-- aufgelöst); nur ein optionaler Vorname. Koordinaten ausschließlich gefuzzt
-- (PLZ-Zentroid + fester, user-ID-geseedeter Jitter); für Nicht-DACH NULL
-- (dann nur Listeneintrag). show_entry=0 => nur anonyme Zählung (z.B. U18),
-- kein Pin / keine Listenzeile.
CREATE TABLE IF NOT EXISTS map_entries (
    user_id           TEXT PRIMARY KEY,
    country           TEXT NOT NULL DEFAULT '',   -- ISO-2 (de/at/ch/li/…)
    region_code       TEXT,                       -- Bundesland/Kanton-Code (DACH)
    region_name       TEXT,                       -- Anzeigename der Region
    plz_prefix        TEXT,                       -- für PLZ-Gebiet-Choropleth
    lat_fuzzed        REAL,                       -- NULL für Nicht-DACH
    lon_fuzzed        REAL,
    first_name        TEXT,                       -- optional, nur Vorname
    show_entry        INTEGER NOT NULL DEFAULT 0, -- 1 = Pin/Listenzeile sichtbar (18+)
    show_name         INTEGER NOT NULL DEFAULT 1, -- 0 = Name/Vorname ausblenden (anonym)
    coarse            INTEGER NOT NULL DEFAULT 0, -- 1 = Pin auf Mitte des groben PLZ-Gebiets (letzte 2 Ziffern weg)
    age_ok            INTEGER NOT NULL DEFAULT 0,
    contact_ok        INTEGER NOT NULL DEFAULT 0, -- Opt-in: 1 nur wenn aktiv zugestimmt ("Kontakt über Discord")
    consent_at        TEXT,
    last_confirmed_at TEXT,
    reminder_sent_at  TEXT,
    updated_at        TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Selbst zugewiesene Tags (Mehrfachauswahl, fester Katalog in utils/map_tags.py).
CREATE TABLE IF NOT EXISTS map_entry_tags (
    user_id  TEXT NOT NULL,
    tag_code TEXT NOT NULL,
    PRIMARY KEY (user_id, tag_code)
);

-- „Auch aktiv in“: bis zu 2 weitere Regionen (nur Bundesland/Kanton, kein Ort), z. B. für Pendler.
-- Nur für 18+-Einträge; wird mit dem Karteneintrag gelöscht.
CREATE TABLE IF NOT EXISTS map_entry_regions (
    user_id     TEXT NOT NULL,
    country     TEXT NOT NULL,
    region_code TEXT NOT NULL,
    PRIMARY KEY (user_id, country, region_code)
);

-- Events / Messen / Treffpunkte: ÖFFENTLICH, nicht personenbezogen.
-- status: pending | approved | rejected. rrule = iCal-RRULE (optional, für Serien).
CREATE TABLE IF NOT EXISTS map_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    title        TEXT NOT NULL,
    type         TEXT NOT NULL DEFAULT 'other',
    country      TEXT,
    lat          REAL,
    lon          REAL,
    venue        TEXT,
    plz          TEXT,
    start_at     TEXT NOT NULL,                  -- ISO (Berliner Zeit)
    end_at       TEXT,
    all_day      INTEGER NOT NULL DEFAULT 0,
    rrule        TEXT,                           -- iCal RRULE (optional)
    exdates      TEXT,                           -- ausgefallene Serien-Termine (ISO, kommagetrennt)
    url          TEXT,
    description  TEXT,
    submitted_by TEXT,
    status       TEXT NOT NULL DEFAULT 'pending',
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Teilnahme an Events ("Ich gehe hin", über Discord-Login auf der Karte). Pro Vorkommen
-- (occ_date = Datum des Termins, bei Serien das jeweilige Vorkommen). Wird 30 Tage nach dem
-- Termin, beim Server-Austritt und beim Löschen des Events entfernt.
CREATE TABLE IF NOT EXISTS map_event_rsvp (
    event_id   INTEGER NOT NULL,
    occ_date   TEXT    NOT NULL,              -- JJJJ-MM-TT (Berliner Zeit)
    user_id    TEXT    NOT NULL,
    created_at TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (event_id, occ_date, user_id)
);

-- Termin-Erinnerung: bereits verschickte Erinnerungen (je Vorkommen und Person nur einmal).
CREATE TABLE IF NOT EXISTS map_rsvp_reminded (
    event_id  INTEGER NOT NULL,
    occ_date  TEXT    NOT NULL,
    user_id   TEXT    NOT NULL,
    sent_at   TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (event_id, occ_date, user_id)
);

-- ── Mein Konto (Board /konto) ────────────────────────────────────────────────
-- Persönliche Einstellungen, die nur das Konto betreffen. Fehlende Zeile = Standard.
-- quiet_start/quiet_end: Ruhezeit in vollen Stunden (Berlin), NULL = aus.
-- logout_before: Board-Sitzungen, die vor diesem Zeitpunkt (Unix) begonnen haben, sind ungültig.
-- ics_salt: Teil des geheimen Links zum persönlichen Kalender (neu erzeugen = alter Link ungültig).
CREATE TABLE IF NOT EXISTS user_prefs (
    user_id        TEXT PRIMARY KEY,
    rsvp_reminder  INTEGER NOT NULL DEFAULT 1,
    quiet_start    INTEGER,
    quiet_end      INTEGER,
    logout_before  INTEGER NOT NULL DEFAULT 0,
    ics_salt       TEXT,
    intros         INTEGER NOT NULL DEFAULT 1,   -- Intros beim Öffnen des Boards (1 = an)
    ach_seen_at    TEXT,                         -- Erfolge bis hier schon per Intro gefeiert (UTC)
    milestones     TEXT,                         -- schon gefeierte Meilensteine, z. B. "inat10,rev100"
    updated_at     TEXT NOT NULL DEFAULT (datetime('now'))
);
-- Verlauf: was der Bot dir zuletzt per PN geschickt hat (nur Vorschau, 30 Tage, max. 50 je Person).
CREATE TABLE IF NOT EXISTS dm_log (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id  TEXT NOT NULL,
    sent_at  TEXT NOT NULL DEFAULT (datetime('now')),
    preview  TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_dm_log_user ON dm_log (user_id, sent_at);
-- Angebots-Alerts, die während der persönlichen Ruhezeit anfielen (danach zugestellt).
CREATE TABLE IF NOT EXISTS quiet_offer_queue (
    user_id     TEXT NOT NULL,
    message_id  TEXT NOT NULL,
    keyword     TEXT NOT NULL,
    keyword_raw TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, message_id, keyword)
);

-- ── Schwarmflug-Radar (Meldungen aus dem Schwarmflug-Kanal, utils/swarm.py) ──
-- Je Meldung und Taxon eine Zeile. Öffentlich nur Taxon, Datum und Region; place/lat/lon
-- und author_id nur für eingeloggte Mitglieder bzw. Datenauskunft.
CREATE TABLE IF NOT EXISTS swarm_reports (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id   TEXT NOT NULL,
    author_id    TEXT,
    posted_at    TEXT NOT NULL,          -- UTC
    flight_date  TEXT NOT NULL,          -- YYYY-MM-DD (Berlin)
    flight_time  TEXT,                   -- HH:MM oder NULL
    genus        TEXT NOT NULL,
    species      TEXT,
    qualifier    TEXT NOT NULL DEFAULT '',
    label        TEXT NOT NULL,
    country      TEXT NOT NULL DEFAULT '',
    region       TEXT NOT NULL DEFAULT '',
    place        TEXT NOT NULL DEFAULT '',
    lat          REAL,
    lon          REAL,
    geo_src      TEXT,                   -- plz | osm | NULL
    temp_c       REAL,
    wind         TEXT,
    weather      TEXT,
    indoor       INTEGER NOT NULL DEFAULT 0,
    protected    TEXT,
    source       TEXT NOT NULL DEFAULT 'rule',   -- rule | ai | follow
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    -- Wetter zur Flugzeit (Open-Meteo, utils/weather.py); w_state: NULL offen, 1 ok, -1 nicht möglich
    w_temp       REAL,
    w_hum        REAL,                   -- relative Luftfeuchte %
    w_press      REAL,                   -- Luftdruck auf Meereshöhe hPa
    w_wind       REAL,                   -- Wind 10 m km/h
    w_cloud      REAL,                   -- Bewölkung %
    w_rain24     REAL,                   -- Niederschlag in den 24 h davor, mm
    w_state      INTEGER,
    w_src        TEXT,                   -- ifs | hf | fc (Quelle des nachgetragenen Wetters)
    raw_label    TEXT,                   -- Art wie gemeldet (vor Abgleich mit der Artenliste)
    taxon_check  TEXT,                   -- ok | fixed | unknown | ai | nolist
    UNIQUE (message_id, label)
);
CREATE INDEX IF NOT EXISTS idx_swarm_date ON swarm_reports (flight_date);
CREATE INDEX IF NOT EXISTS idx_swarm_genus ON swarm_reports (genus, species);
CREATE TABLE IF NOT EXISTS swarm_scanned (
    message_id TEXT PRIMARY KEY,
    status     TEXT NOT NULL,             -- ok | none
    scanned_at TEXT NOT NULL DEFAULT (datetime('now'))
);
-- Schwarmflug-Alarm (Mein Konto): Gattung oder Art, optional nur eine Region.
CREATE TABLE IF NOT EXISTS swarm_alerts (
    user_id    TEXT NOT NULL,
    taxon      TEXT NOT NULL,             -- "Lasius" oder "Lasius niger"
    country    TEXT NOT NULL DEFAULT '',
    region     TEXT NOT NULL DEFAULT '',  -- '' = überall
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, taxon, country, region)
);
CREATE TABLE IF NOT EXISTS swarm_alert_sent (
    user_id    TEXT NOT NULL,
    message_id TEXT NOT NULL,
    sent_at    TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, message_id)
);
-- Einstellungen des Schwarmflug-Radars (z. B. ach_since: ab wann Meldungen für Erfolge zählen).
CREATE TABLE IF NOT EXISTS swarm_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
-- Korrektur von Hand (Admin), gilt bis die Nachricht in Discord bearbeitet wird.
CREATE TABLE IF NOT EXISTS swarm_override (
    message_id TEXT PRIMARY KEY,
    place      TEXT NOT NULL DEFAULT '',
    country    TEXT NOT NULL DEFAULT '',
    region     TEXT NOT NULL DEFAULT '',
    taxa       TEXT NOT NULL DEFAULT '',
    set_by     TEXT,
    set_at     TEXT NOT NULL DEFAULT (datetime('now'))
);
-- Saisonstart je Jahr (erste Meldung im Freien), für Intro, Banner, PN und Erfolg.
CREATE TABLE IF NOT EXISTS swarm_season (
    year        INTEGER PRIMARY KEY,
    message_id  TEXT NOT NULL,
    author_id   TEXT,
    label       TEXT NOT NULL,
    country     TEXT NOT NULL DEFAULT '',
    region      TEXT NOT NULL DEFAULT '',
    flight_date TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
-- ── Schwarmflug-Prognose (utils/forecast.py, Wetter von Open-Meteo) ──────────
-- Tagesbudget je Zweck (forecast | weather | train), Einheit = Open-Meteo-Aufrufe (gewichtet).
CREATE TABLE IF NOT EXISTS om_budget (
    day     TEXT NOT NULL,
    purpose TEXT NOT NULL,
    used    REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (day, purpose)
);
-- Prognosepunkte: 35-km-Gitter über DACH + Fundort-Hotspots (0,1°-Zellen mit ≥ 3 Meldungen).
CREATE TABLE IF NOT EXISTS fc_points (
    key      TEXT PRIMARY KEY,           -- "lat,lon" auf 2 Nachkommastellen
    lat      REAL NOT NULL,
    lon      REAL NOT NULL,
    country  TEXT NOT NULL DEFAULT '',
    region   TEXT NOT NULL DEFAULT '',
    kind     TEXT NOT NULL,              -- grid | hot
    n        INTEGER NOT NULL DEFAULT 0, -- Meldungen in der Zelle (nur hot)
    train    INTEGER NOT NULL DEFAULT 0, -- 1 = Lernpunkt (Wetter ganzer Saisons)
    active   INTEGER NOT NULL DEFAULT 1
);
-- Lerndaten: Tageswerte je Lernpunkt (Wetter um 17 Uhr + Tageshöchstwert), alle Saisontage.
CREATE TABLE IF NOT EXISTS fc_train (
    key    TEXT NOT NULL,
    date   TEXT NOT NULL,
    temp REAL, hum REAL, dew REAL, rain24 REAL, rain48 REAL, rain72 REAL, dp12 REAL, wind REAL,
    cloud REAL, rad REAL, tmax REAL, soil_t REAL, soil_m REAL,
    src    TEXT NOT NULL DEFAULT 'ifs',   -- ifs (Historical Weather) | hf (Historical Forecast, feiner)
    PRIMARY KEY (key, date)
);
CREATE TABLE IF NOT EXISTS fc_train_done (
    key  TEXT NOT NULL,
    year INTEGER NOT NULL,
    src  TEXT NOT NULL DEFAULT 'ifs',
    PRIMARY KEY (key, year)
);
-- Verlauf der Trefferquote je Lernlauf (Vergleich mit dem Vorjahr auf dem Board)
CREATE TABLE IF NOT EXISTS fc_model_hist (
    taxon      TEXT NOT NULL,
    trained_at TEXT NOT NULL DEFAULT (datetime('now')),
    auc REAL, hit_hi REAL, hit_base REAL, n_pos INTEGER
);
-- Gelernte Modelle je Gattung/Art (oder Regel, solange zu wenig Daten).
CREATE TABLE IF NOT EXISTS fc_models (
    taxon      TEXT PRIMARY KEY,
    kind       TEXT NOT NULL,            -- model | rule
    params     TEXT NOT NULL,            -- JSON
    auc        REAL,
    hit_hi     REAL,                     -- Anteil Tage mit Meldung bei hoher Chance (Test-Jahre)
    hit_base   REAL,                     -- Anteil Tage mit Meldung insgesamt (Test-Jahre)
    n_pos      INTEGER,
    n_obs      INTEGER,
    trained_at TEXT NOT NULL DEFAULT (datetime('now'))
);
-- Karten aus den Lerndaten (nach jedem Lernlauf neu berechnet):
-- Flugwetter-Kalender: je Taxon, Lernpunkt und Kalenderwoche Zahl der Tage und davon „gutes Flugwetter“ (Stufe ≥ 2)
CREATE TABLE IF NOT EXISTS fc_climate (
    taxon TEXT NOT NULL,
    key   TEXT NOT NULL,
    week  INTEGER NOT NULL,
    days  INTEGER NOT NULL,
    good  INTEGER NOT NULL,
    PRIMARY KEY (taxon, key, week)
);
-- Gelernt gegen gemeldet: je Taxon und Lernpunkt Tage mit „sehr gut“, davon mit Meldung im Umkreis, Meldetage
CREATE TABLE IF NOT EXISTS fc_eval (
    taxon TEXT NOT NULL,
    key   TEXT NOT NULL,
    days  INTEGER NOT NULL,
    n_hi  INTEGER NOT NULL,
    n_hit INTEGER NOT NULL,
    n_rep INTEGER NOT NULL,
    PRIMARY KEY (taxon, key)
);
-- Vorhersage je Punkt, Tag und Taxon (nur Stufe ≥ 1). level: 1 möglich, 2 gut, 3 sehr gut.
CREATE TABLE IF NOT EXISTS fc_pred (
    key    TEXT NOT NULL,
    day    TEXT NOT NULL,
    taxon  TEXT NOT NULL,
    p      REAL NOT NULL,
    level  INTEGER NOT NULL,
    h_from INTEGER, h_to INTEGER,
    temp   REAL,
    run_at TEXT NOT NULL,
    PRIMARY KEY (key, day, taxon)
);
CREATE INDEX IF NOT EXISTS idx_fc_pred_day ON fc_pred (day, taxon);
CREATE TABLE IF NOT EXISTS fc_runs (
    day  TEXT NOT NULL,
    slot INTEGER NOT NULL,
    at   TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (day, slot)
);
-- Prognose-PN (Mein Konto): off | rare | normal | often (ohne Eintrag: rare)
CREATE TABLE IF NOT EXISTS fc_pref (
    user_id TEXT PRIMARY KEY,
    level   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fc_sent (
    user_id TEXT NOT NULL,
    day     TEXT NOT NULL,
    PRIMARY KEY (user_id, day)
);
CREATE TABLE IF NOT EXISTS fc_posts (
    day        TEXT PRIMARY KEY,
    message_id TEXT
);
-- Ortsauflösung (eigene PLZ-Daten bzw. OpenStreetMap Nominatim), auch Fehlschläge.
CREATE TABLE IF NOT EXISTS geocode_cache (
    query      TEXT PRIMARY KEY,
    lat        REAL,
    lon        REAL,
    country    TEXT,
    region     TEXT,
    src        TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Perf: heiße Abfragen ohne PK/UNIQUE-Abdeckung
CREATE INDEX IF NOT EXISTS idx_notifications_status   ON notifications (status);
CREATE INDEX IF NOT EXISTS idx_map_entries_country    ON map_entries (country);
CREATE INDEX IF NOT EXISTS idx_map_entry_tags_tag     ON map_entry_tags (tag_code);
CREATE INDEX IF NOT EXISTS idx_map_events_status      ON map_events (status);
CREATE INDEX IF NOT EXISTS idx_map_events_start       ON map_events (start_at);
CREATE INDEX IF NOT EXISTS idx_map_event_rsvp_user    ON map_event_rsvp (user_id);
CREATE INDEX IF NOT EXISTS idx_offer_keywords_user    ON offer_keywords (user_id);
CREATE INDEX IF NOT EXISTS idx_discount_codes_author  ON discount_codes (author);
CREATE INDEX IF NOT EXISTS idx_ai_chat_budget_user    ON ai_chat_budget (user_id);

-- Offene 👍/🔄-Rückfragen nach einer Verfügbarkeits-PN (überstehen Neustarts; Reaktion über die Nachrichten-ID)
CREATE TABLE IF NOT EXISTS notification_feedback (
    message_id  TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL,
    species     TEXT NOT NULL,
    regions     TEXT NOT NULL,
    product_ids TEXT NOT NULL DEFAULT '[]',   -- JSON: gesehene Produkte dieser Art (👍 setzt sie zurück)
    lang        TEXT,
    expires_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notif_feedback_user ON notification_feedback (user_id);

-- Konto-Löschung, die nicht sofort geklappt hat: wird automatisch erneut versucht
CREATE TABLE IF NOT EXISTS account_delete_retry (
    user_id   TEXT NOT NULL,
    area      TEXT NOT NULL,
    attempts  INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, area)
);

-- Zusammenfassung alter Befehls-Ereignisse (user_events > 365 Tage werden hier hineingerechnet
-- und dann gelöscht – Erfolge/Zähler bleiben so erhalten, die Einzelzeilen nicht)
CREATE TABLE IF NOT EXISTS user_event_summary (
    user_id       TEXT PRIMARY KEY,
    cmd_total     INTEGER NOT NULL DEFAULT 0,
    days          INTEGER NOT NULL DEFAULT 0,
    max_per_day   INTEGER NOT NULL DEFAULT 0,
    cmds          TEXT    NOT NULL DEFAULT '',   -- kommagetrennte Befehlsnamen
    night         INTEGER NOT NULL DEFAULT 0,
    early         INTEGER NOT NULL DEFAULT 0,
    target_hit    INTEGER NOT NULL DEFAULT 0,
    updated_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_user_events_user_event ON user_events (user_id, event);
CREATE INDEX IF NOT EXISTS idx_user_events_ts         ON user_events (ts);
CREATE INDEX IF NOT EXISTS idx_swarm_reports_author   ON swarm_reports (author_id, posted_at);
CREATE INDEX IF NOT EXISTS idx_swarm_reports_posted   ON swarm_reports (posted_at);

-- Gelöschte Bewertungen, deren Sheet-Zeile noch nicht geleert werden konnte (Reviews.delete_retry_loop)
CREATE TABLE IF NOT EXISTS review_delete_retry (
    message_id TEXT PRIMARY KEY,
    tries      INTEGER NOT NULL DEFAULT 1,
    last_try   TEXT    NOT NULL DEFAULT (datetime('now'))
);
