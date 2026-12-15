# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Jonas Beier
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.

"""
utils/ai_chat.py – Backend-Logik für den KI-Chat-Bot.

Verwaltet:
  - Budget-Tracking (global + per User, täglich um 00:00 UTC zurückgesetzt)
  - Konversations-Historie (für Thread-Antworten via Discord-Reply)
  - Eingabe-Validierung und Kostenabschaetzung (Pre-Check)
  - 3-stufige Shop-Daten-Vorqualifizierung (Keyword → Haiku → Sonnet)
  - Anthropic-API-Call (ohne Prompt Caching)

SHOP-DATEN-VORQUALIFIZIERUNG (3 Stufen):
  Stage 1 – Keyword-Check (kostenlos, sofort):
    Enthält die Nachricht shop-relevante Woerter? → Ja: Shop-Daten rein,
    fertig. Nein: weiter zu Stage 2.
  Stage 2 – Haiku-Klassifikation (~$0.00025, ~200ms):
    Haiku bewertet ob die Nachricht indirekt shop-relevant ist
    (z.B. "wo kaufe ich günstig?"). Nur bei "JA" werden Shop-Daten geladen.
    Kosten werden immer zum Gesamtbetrag addiert und im Disclaimer angezeigt.
  Stage 3 – Sonnet-Hauptaufruf:
    Mit oder ohne Shop-Daten im System-Prompt je nach Stage-1/2-Ergebnis.

WARUM KEIN PROMPT CACHING:
  Claude Haiku 4.5 erfordert mindestens 4.096 Tokens um einen Cache-Eintrag
  anzulegen. Ein typischer System-Prompt hat ~50-200 Tokens – das Minimum wird
  nie erreicht. cache_control wird von der API kommentarlos ignoriert, kostet
  aber dennoch den 1.25x Cache-Write-Preis sobald die Schwelle erreichbar waere.
  Für diesen Use Case (sporadischer Chat, kurzer System-Prompt) ist kein
  Caching die ehrlichste und guenstigste Loesung.

HINWEIS zur Batch API:
  Die Anthropic Batch API bietet 50 % Rabatt, hat aber eine Latenz von bis
  zu 24 Stunden. Sie ist damit für interaktive Discord-Bots NICHT geeignet.

Quellen Preise:
  https://platform.claude.com/docs/en/about-claude/pricing
"""

import asyncio
import json
import logging
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Optional

import anthropic

import config as cfg
from utils.localization import l10n
from utils.ai_compat import thinking_off, max_tokens_for, text_of

logger = logging.getLogger(__name__)

# ── Preise pro Modell (Stand: Oktober 2026) ───────────────────────────────────
# Quelle: https://platform.claude.com/docs/en/about-claude/pricing
#         https://platform.claude.com/docs/en/models/overview
# Format: (input_usd_per_token, output_usd_per_token)
_M = 1_000_000
_MODEL_PRICES: dict[str, tuple[float, float]] = {
    # ── Aktuelle Generation ──
    "claude-haiku-5-5":          (0.10 / _M,  0.50 / _M),   # bis 100k Prompt-Tokens (s. u.)
    "claude-sonnet-5-5":         (2.00 / _M, 10.00 / _M),
    "claude-opus-5-5":           (4.00 / _M, 20.00 / _M),
    "claude-fable-5-1":          (10.00 / _M, 50.00 / _M),
    # ── Vorgaenger (falls noch per .env gesetzt) ──
    "claude-haiku-4-5-20251001": (1.00 / _M,  5.00 / _M),
    "claude-haiku-4-5":          (1.00 / _M,  5.00 / _M),
    "claude-sonnet-4-5":         (3.00 / _M, 15.00 / _M),
    "claude-sonnet-4-6":         (3.00 / _M, 15.00 / _M),
    "claude-sonnet-5":           (2.00 / _M, 10.00 / _M),
    "claude-opus-4-5":           (5.00 / _M, 25.00 / _M),
    "claude-opus-4-6":           (5.00 / _M, 25.00 / _M),
    "claude-opus-4-7":           (5.00 / _M, 25.00 / _M),
    "claude-opus-4-8":           (5.00 / _M, 25.00 / _M),
    "claude-fable-5":            (10.00 / _M, 50.00 / _M),
    "claude-opus-4-1":           (15.00 / _M, 75.00 / _M),
    "claude-opus-4":             (15.00 / _M, 75.00 / _M),
}

# Haiku 5.5: Prompts ueber 100.000 Tokens kosten mehr ($0.50 / $2.50 pro Mio.).
_LONG_PROMPT_THRESHOLD = 100_000
_LONG_PROMPT_PRICES: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.50 / _M, 2.50 / _M),
}

# Cache-Read-Faktor (Anteil des Input-Preises). Standard 0.10; neuere Modelle guenstiger.
_CACHE_READ_FACTOR: dict[str, float] = {
    "claude-fable-5-1":  0.025,
    "claude-opus-5-5":   0.05,
    "claude-sonnet-5-5": 0.05,
}


def prices_for(model: str, prompt_tokens: int = 0) -> tuple[float, float]:
    """Preis (Input, Output) pro Token für ein Modell. ``prompt_tokens`` = gesamte
    Prompt-Laenge (fuer Modelle mit Long-Prompt-Aufschlag, z. B. Haiku 5.5).
    Fallback ueber Namensfamilie (konservativ = teureres Niveau), damit der
    Budget-Check nie zu niedrig schaetzt."""
    m = (model or "").lower()
    if prompt_tokens > _LONG_PROMPT_THRESHOLD and m in _LONG_PROMPT_PRICES:
        return _LONG_PROMPT_PRICES[m]
    if m in _MODEL_PRICES:
        return _MODEL_PRICES[m]
    if "fable" in m or "mythos" in m:
        return (10.00 / _M, 50.00 / _M)
    if "opus" in m:
        return (5.00 / _M, 25.00 / _M)
    if "sonnet" in m:
        return (3.00 / _M, 15.00 / _M)
    return (1.00 / _M, 5.00 / _M)


def cache_read_factor(model: str) -> float:
    return _CACHE_READ_FACTOR.get((model or "").lower(), 0.10)


# Preis des in der .env konfigurierten Standardmodells (Default, wenn kein Modell
# explizit uebergeben wird). Pro-Anfrage wird immer prices_for(model) genutzt.
PRICE_INPUT,  PRICE_OUTPUT = prices_for(cfg.AI_CHAT_MODEL)

# ── Anthropic-Client (Singleton) ──────────────────────────────────────────────
_client: Optional[anthropic.AsyncAnthropic] = None


def _get_client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        if not cfg.ANTHROPIC_API_KEY:
            raise RuntimeError("ANTHROPIC_API_KEY nicht gesetzt!")
        _client = anthropic.AsyncAnthropic(api_key=cfg.ANTHROPIC_API_KEY)
    return _client


# ── 3-stufige Shop-Daten-Vorqualifizierung ────────────────────────────────────

# Stage 1: Generische Shop-Begriffe (statisch, Shop-Namen kommen dynamisch aus Sheet)
_SHOP_KEYWORDS: frozenset[str] = frozenset({
    "shop", "händler", "haendler", "kaufen", "kauf", "bestellen", "bestellung",
    "warnung", "warnhinweis", "scam", "betrug", "abzocke",
    "bewertung", "bewertungen", "empfehlung", "empfehlen",
    "preis", "preise", "versand", "lieferung", "liefern",
    "erfahrung", "erfahrungen", "anbieter", "store", "webshop",
})


def _needs_shop_data(message: str) -> bool:
    """
    Stage 1: Schneller Keyword-Check ohne API-Kosten.
    Prüft statische generische Begriffe UND dynamisch geladene Shop-Namen
    aus dem Google Sheet (wird alle 6 Stunden aktualisiert).
    """
    from utils.sheets_shop_data import get_cached_shop_names
    msg = message.lower()
    return (
        any(kw in msg for kw in _SHOP_KEYWORDS)
        or any(name in msg for name in get_cached_shop_names())
    )


# Stage 2: Haiku-Klassifikation
_HAIKU_CLASSIFY_MODEL = cfg.AI_CHAT_CLASSIFY_MODEL
_HAIKU_PRICE_IN  = 1.00 / 1_000_000
_HAIKU_PRICE_OUT = 5.00 / 1_000_000

_CLASSIFY_SYSTEM = (
    "Du klassifizierst Discord-Nachrichten für einen Ameisen-Community-Bot. "
    "Antworte NUR mit 'JA' wenn die Nachricht eine Frage oder Aussage zu "
    "Ameisen-Shops, Haendlern, Kaufempfehlungen, Warnhinweisen, Scams oder "
    "Online-Bestellungen enthält. "
    "Antworte NUR mit 'NEIN' in allen anderen Faellen. Kein weiterer Text."
)


async def _classify_shop_haiku(message: str) -> dict:
    """
    Stage 2: Haiku klassifiziert ob Shop-Daten benötigt werden.
    Wird nur aufgerufen wenn Stage 1 (Keyword) keinen Treffer hatte.

    Returns:
        {"needs_shop": bool, "cost": float}
    Fehlerfall: Fallback auf needs_shop=True (sicherer als ohne Daten antworten).
    """
    try:
        client = _get_client()
        response = await client.messages.create(
            model=_HAIKU_CLASSIFY_MODEL,
            max_tokens=max_tokens_for(_HAIKU_CLASSIFY_MODEL, 5),
            system=_CLASSIFY_SYSTEM,
            messages=[{"role": "user", "content": message}],
            **thinking_off(_HAIKU_CLASSIFY_MODEL),   # sonst frisst Thinking die 5 Tokens -> leere Antwort
        )
        answer = text_of(response).strip().upper()
        p_in, p_out = prices_for(_HAIKU_CLASSIFY_MODEL, response.usage.input_tokens)
        cost = (
            response.usage.input_tokens  * p_in
            + response.usage.output_tokens * p_out
        )
        needs_shop = answer.startswith("JA")
        logger.debug(
            f"[AI-Chat] Stage 2 Haiku: '{answer}' → shop={needs_shop} "
            f"(in={response.usage.input_tokens}t out={response.usage.output_tokens}t "
            f"cost=${cost:.6f})"
        )
        return {"needs_shop": needs_shop, "cost": cost}

    except Exception as e:
        logger.warning(
            f"[AI-Chat] Stage 2 Haiku-Klassifikation fehlgeschlagen: {e} "
            f"– Fallback: shop=True"
        )
        return {"needs_shop": True, "cost": 0.0}


# ── DB-Initialisierung ────────────────────────────────────────────────────────
# Die Tabellen ai_chat_budget und ai_chat_history werden zentral in
# utils/db.py:init_db() angelegt (siehe dortiges _SCHEMA).


# ── Hilfsfunktionen ───────────────────────────────────────────────────────────

def _today() -> str:
    """Gibt das aktuelle UTC-Datum als YYYY-MM-DD zurück."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class _Conn(sqlite3.Connection):
    """Wie sqlite3.Connection, schließt aber am Ende von ``with`` (commit/rollback + close)."""
    def __exit__(self, *exc):
        try:
            return super().__exit__(*exc)
        finally:
            self.close()


def _db() -> sqlite3.Connection:
    con = sqlite3.connect(str(cfg.DB_FILE), factory=_Conn)
    # Konsistent zu utils/db.py: bis zu 5s warten statt sofort "database is locked".
    con.execute("PRAGMA busy_timeout=5000")
    return con


def _missing_table(e: Exception) -> bool:
    """Nur „Tabelle fehlt“ (alter DB-Stand) ist ein harmloser Rückfall – „database is
    locked“, Plattenfehler usw. sind echte Fehler und werden geloggt."""
    return isinstance(e, sqlite3.OperationalError) and "no such table" in str(e)


def calculate_cost(usage, model: str | None = None) -> float:
    """
    Berechnet die tatsächlichen Kosten aus dem Anthropic-Usage-Objekt – inkl.
    Prompt-Caching-Preislogik: Cache-Write kostet 1,25× (5-Min-Cache), Cache-Read
    0,10× des Input-Preises. ``usage.input_tokens`` enthaelt bereits NUR die
    ungecachten Tokens (Cache-Write/Read werden separat gefuehrt).
    ``model`` bestimmt den Preis (Default: konfiguriertes Modell).
    """
    model = model or cfg.AI_CHAT_MODEL
    cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
    cache_read  = getattr(usage, "cache_read_input_tokens", 0) or 0
    regular_in  = getattr(usage, "input_tokens", 0) or 0
    price_in, price_out = prices_for(model, regular_in + cache_write + cache_read)
    return (
        regular_in   * price_in
        + cache_write * price_in * 1.25                      # 5-Min-Cache-Write-Aufschlag
        + cache_read  * price_in * cache_read_factor(model)  # Cache-Read (modellabhaengig)
        + usage.output_tokens * price_out
    )


def estimate_cost(input_chars: int, history_chars: int = 0, num_images: int = 0,
                  model: str | None = None) -> float:
    """
    Grobe Kostenschaetzung VOR dem API-Call.
    Wird für den Pre-Budget-Check verwendet (konservativ: 3.5 Zeichen = 1 Token).
    Kein Caching – System-Prompt wird als normaler Input gezaehlt.
    Bilder: ~1500 Token pro Bild (konservativer Schaetzwert).
    ``model`` bestimmt den Preis (Default: konfiguriertes Modell).
    """
    # Konservative Schaetzung: laengsten verfügbaren Prompt nehmen
    system_tokens = max((len(p) for p in cfg.AI_CHAT_SYSTEM_PROMPTS.values()), default=0) / 3.5
    input_tokens  = (input_chars + history_chars) / 3.5
    image_tokens  = num_images * 1500
    price_in, price_out = prices_for(model or cfg.AI_CHAT_MODEL,
                                     int(system_tokens + input_tokens + image_tokens))
    return (
        (system_tokens + input_tokens + image_tokens) * price_in
        + cfg.AI_CHAT_MAX_OUTPUT_TOKENS               * price_out
    )


async def count_input_tokens(model: str, system: str, messages: list) -> Optional[int]:
    """Exakte Input-Token-Anzahl via Anthropic count_tokens-Endpoint (kostenlos).
    Gibt None zurück, wenn der Aufruf fehlschlaegt (dann Heuristik als Fallback)."""
    try:
        client = _get_client()
        r = await client.messages.count_tokens(model=model, system=system, messages=messages)
        return int(r.input_tokens)
    except Exception as e:
        logger.debug(f"[AI-Chat] count_tokens fehlgeschlagen ({e}) – nutze Heuristik")
        return None


async def list_available_models() -> Optional[set[str]]:
    """Menge der fuer diesen API-Key verfuegbaren Modell-IDs (GET /v1/models).
    None bei Fehler -> Aufrufer soll 'fail open' behandeln (alle zeigen)."""
    try:
        client = _get_client()
        ids: set[str] = set()
        page = await client.models.list(limit=1000)
        for m in getattr(page, "data", []) or []:
            mid = getattr(m, "id", None)
            if mid:
                ids.add(mid)
        return ids or None
    except Exception as e:
        logger.warning(f"[AI-Chat] Modell-Liste konnte nicht geladen werden: {e}")
        return None


# ── Betreiber-Schalter: KI-Chat an/aus (Discord + Board) ──────────────────────

_CHAT_ENABLED_LAST = [True]
_CHAT_ENABLED_AT = [-1e9, None]            # monotonic Zeit des letzten DB-Lesens, DB-Datei
_CHAT_GEN = [0]                            # erhöht bei jedem Setzen: alte Lesungen verwerfen
_CHAT_LOCK = threading.Lock()


def chat_enabled() -> bool:
    """KI-Chat eingeschaltet? Standard an (auch wenn die Tabelle noch fehlt). Bei einem
    DB-Fehler (z. B. gesperrt) gilt der zuletzt gelesene Wert – ein Aus bleibt also aus.
    Höchstens alle 60 s aus der DB (wird auch im Event-Loop aufgerufen; geschrieben wird
    der Schalter nur über set_chat_enabled in diesem Prozess)."""
    import time as _t
    if _CHAT_ENABLED_AT[1] == str(cfg.DB_FILE) and _t.monotonic() - _CHAT_ENABLED_AT[0] < 60:
        return _CHAT_ENABLED_LAST[0]
    gen = _CHAT_GEN[0]
    try:
        with _db() as con:
            row = con.execute("SELECT value FROM bot_flags WHERE key='ai_chat_enabled'").fetchone()
        with _CHAT_LOCK:
            if _CHAT_GEN[0] == gen:     # inzwischen umgeschaltet? Dann gilt der neue Wert
                _CHAT_ENABLED_LAST[0] = row is None or row[0] != "0"
                _CHAT_ENABLED_AT[0], _CHAT_ENABLED_AT[1] = _t.monotonic(), str(cfg.DB_FILE)
    except sqlite3.Error as e:
        if _missing_table(e):
            return True
        logger.error("[AI-Chat] KI-Schalter nicht lesbar (%s) – letzter Stand gilt: %s",
                     e, "an" if _CHAT_ENABLED_LAST[0] else "aus")
    return _CHAT_ENABLED_LAST[0]


def set_chat_enabled(on: bool, by: str = "") -> None:
    with _db() as con:
        con.execute("INSERT INTO bot_flags (key, value, updated_at, updated_by) VALUES "
                    "('ai_chat_enabled', ?, datetime('now'), ?) ON CONFLICT(key) DO UPDATE SET "
                    "value=excluded.value, updated_at=excluded.updated_at, updated_by=excluded.updated_by",
                    ("1" if on else "0", str(by) or None))
    import time as _t
    with _CHAT_LOCK:
        _CHAT_GEN[0] += 1
        _CHAT_ENABLED_LAST[0] = bool(on)
        _CHAT_ENABLED_AT[0], _CHAT_ENABLED_AT[1] = _t.monotonic(), str(cfg.DB_FILE)
    logger.info("🤖 [AI-Chat] vom Betreiber %s", "eingeschaltet" if on else "ausgeschaltet")


# ── Budget-Tracking ───────────────────────────────────────────────────────────
# Limits (alle global außer dem Personen-Tageslimit), geprüft in dieser Reihenfolge:
#   Jahr  AI_CHAT_YEARLY_BUDGET_USD (+ Erhöhungen „year“), Reset 1. Januar 00:00 UTC
#   Monat AI_CHAT_MONTHLY_BUDGET_USD, 0 = aus (+ Erhöhungen „month“), Reset am 1. 00:00 UTC
#   Tag   AI_CHAT_DAILY_BUDGET_USD (+ Erhöhungen „day“)
#   Person AI_CHAT_USER_DAILY_BUDGET_USD, darüber hinaus nur mit Gutschrift (ai_chat_user_credit)
# Gezählt wird über die globale Zeile user_id=0 in ai_chat_budget (Tageswerte).

def _month() -> str:
    """Aktueller UTC-Monat als YYYY-MM."""
    return datetime.now(timezone.utc).strftime("%Y-%m")


def _year() -> str:
    return datetime.now(timezone.utc).strftime("%Y")


def _period_key(scope: str) -> str:
    return {"day": _today(), "month": _month(), "year": _year()}[scope]


def _sum_global(prefix: str) -> float:
    with _db() as con:
        row = con.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM ai_chat_budget WHERE user_id=0 AND date LIKE ?",
                          (prefix + "%",)).fetchone()
    return float(row[0] or 0.0)


def get_global_cost_today() -> float:
    """Gibt die bisherigen globalen Kosten für heute (UTC) zurück."""
    return _sum_global(_today())


def get_global_cost_month() -> float:
    """Globale Kosten des laufenden UTC-Monats (Summe der Tageswerte, user_id=0)."""
    return _sum_global(_month() + "-")


def get_global_cost_year() -> float:
    """Globale Kosten des laufenden UTC-Jahres."""
    return _sum_global(_year() + "-")


def budget_extra(scope: str, key: str | None = None) -> float:
    """Summe der einmaligen Erhöhungen eines globalen Limits für den (laufenden) Zeitraum."""
    try:
        with _db() as con:
            row = con.execute("SELECT COALESCE(SUM(amount_usd), 0) FROM ai_chat_budget_extra "
                              "WHERE scope=? AND period_key=?", (scope, key or _period_key(scope))).fetchone()
        return float(row[0] or 0.0)
    except sqlite3.Error as e:                # Tabelle fehlt (alter Stand) → 0; sonst loggen
        if not _missing_table(e):
            logger.error("[AI-Chat] Limit-Erhöhung %s nicht lesbar: %s – zählt als 0", scope, e)
        return 0.0


def add_budget_extra(scope: str, amount: float, note: str = "", by: str = "") -> str:
    """Erhöht ein globales Limit einmalig für den laufenden Zeitraum. Gibt den Zeitraum zurück."""
    if scope not in ("day", "month", "year"):
        raise ValueError(scope)
    key = _period_key(scope)
    with _db() as con:
        con.execute("INSERT INTO ai_chat_budget_extra (scope, period_key, amount_usd, note, granted_by) "
                    "VALUES (?,?,?,?,?)", (scope, key, float(amount), note or None, str(by) or None))
    return key


def daily_limit() -> float:
    return cfg.AI_CHAT_DAILY_BUDGET_USD + budget_extra("day")


def yearly_limit() -> float | None:
    """Jahreslimit inkl. Erhöhungen, None = kein Jahreslimit."""
    if cfg.AI_CHAT_YEARLY_BUDGET_USD <= 0:
        return None
    return cfg.AI_CHAT_YEARLY_BUDGET_USD + budget_extra("year")


def monthly_limit() -> float | None:
    """Wirksames Monatslimit inkl. Erhöhungen, None = kein Monatslimit (AI_CHAT_MONTHLY_BUDGET_USD=0)."""
    if cfg.AI_CHAT_MONTHLY_BUDGET_USD <= 0:
        return None
    return cfg.AI_CHAT_MONTHLY_BUDGET_USD + budget_extra("month")


def year_exhausted(estimated_cost: float = 0.0) -> bool:
    yl = yearly_limit()
    return bool(yl is not None and get_global_cost_year() + estimated_cost > yl)


def month_exhausted(estimated_cost: float = 0.0) -> bool:
    """Reicht das globale Monatsbudget nicht mehr? (False, wenn kein Monatslimit gilt)"""
    ml = monthly_limit()
    return bool(ml is not None and get_global_cost_month() + estimated_cost > ml)


def budget_scope(estimated_cost: float) -> str:
    """Welches globale Limit greift zuerst? year | month | day (Tag = auch persönlich)."""
    if year_exhausted(estimated_cost):
        return "year"
    if month_exhausted(estimated_cost):
        return "month"
    return "day"


def _berlin_reset(dt_utc: datetime) -> str:
    from utils.timez import BERLIN
    local = dt_utc.astimezone(BERLIN)
    tz = "MESZ" if local.dst() else "MEZ"
    return f"00:00 UTC / {local.strftime('%H:%M')} {tz} ({dt_utc.strftime('%d.%m.%Y')})"


def _month_reset_str() -> str:
    """Nächster Monatsreset (1. des Folgemonats, 00:00 UTC) mit Berliner Zeit."""
    now = datetime.now(timezone.utc)
    first = (now.replace(day=1, hour=0, minute=0, second=0, microsecond=0) + timedelta(days=32)).replace(day=1)
    return _berlin_reset(first)


def _year_reset_str() -> str:
    now = datetime.now(timezone.utc)
    return _berlin_reset(datetime(now.year + 1, 1, 1, tzinfo=timezone.utc))


def get_user_cost_today(user_id: int) -> float:
    """Gibt die bisherigen Kosten eines Users für heute (UTC) zurück."""
    with _db() as con:
        row = con.execute(
            "SELECT cost_usd FROM ai_chat_budget WHERE date=? AND user_id=?",
            (_today(), user_id)
        ).fetchone()
    return row[0] if row else 0.0


# ── Gutschriften (über das persönliche Tageslimit hinaus, bis verbraucht) ─────

def credit_remaining(user_id: int) -> float:
    try:
        with _db() as con:
            row = con.execute("SELECT COALESCE(SUM(remaining_usd), 0) FROM ai_chat_user_credit "
                              "WHERE user_id=? AND revoked=0 AND remaining_usd > 0", (int(user_id),)).fetchone()
        return float(row[0] or 0.0)
    except sqlite3.Error as e:
        if not _missing_table(e):
            logger.error("[AI-Chat] Gutschrift für %s nicht lesbar: %s – zählt als 0", user_id, e)
        return 0.0


def grant_credit(user_id: int, amount: float, note: str = "", by: str = "") -> int:
    with _db() as con:
        cur = con.execute("INSERT INTO ai_chat_user_credit (user_id, amount_usd, remaining_usd, note, granted_by) "
                          "VALUES (?,?,?,?,?)", (int(user_id), float(amount), float(amount), note or None,
                                                 str(by) or None))
        return int(cur.lastrowid)


def list_credits(open_only: bool = True) -> list[dict]:
    sql = ("SELECT id, user_id, amount_usd, remaining_usd, note, created_at, used_up_at, revoked "
           "FROM ai_chat_user_credit")
    if open_only:
        sql += " WHERE revoked=0 AND remaining_usd > 0"
    with _db() as con:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute(sql + " ORDER BY id DESC LIMIT 50").fetchall()]


def revoke_credit(credit_id: int) -> bool:
    with _db() as con:
        cur = con.execute("UPDATE ai_chat_user_credit SET revoked=1, notified=1 WHERE id=? AND revoked=0",
                          (int(credit_id),))
        return cur.rowcount > 0


def _consume_credit(con, user_id: int, used_before: float, cost: float) -> None:
    """Zieht den Teil der Kosten, der über dem persönlichen Tageslimit liegt, von Gutschriften ab
    (älteste zuerst). Leere Gutschriften bekommen used_up_at; die PN dazu verschickt der Cog."""
    limit = cfg.AI_CHAT_USER_DAILY_BUDGET_USD
    over = max(0.0, used_before + cost - limit) - max(0.0, used_before - limit)
    if over <= 0:
        return
    try:
        rows = con.execute("SELECT id, remaining_usd FROM ai_chat_user_credit WHERE user_id=? AND revoked=0 "
                           "AND remaining_usd > 0 ORDER BY id", (int(user_id),)).fetchall()
    except sqlite3.OperationalError as e:
        if _missing_table(e):
            return
        raise
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    for cid, rem in rows:
        if over <= 0:
            break
        take = min(rem, over)
        over -= take
        left = round(rem - take, 6)
        con.execute("UPDATE ai_chat_user_credit SET remaining_usd=?, used_up_at=? WHERE id=?",
                    (max(0.0, left), now if left <= 1e-6 else None, cid))


def credits_used_up_unnotified() -> list[dict]:
    """Verbrauchte Gutschriften, zu denen noch keine PN rausging."""
    try:
        with _db() as con:
            con.row_factory = sqlite3.Row
            return [dict(r) for r in con.execute(
                "SELECT id, user_id, amount_usd FROM ai_chat_user_credit WHERE used_up_at IS NOT NULL "
                "AND notified=0 AND revoked=0").fetchall()]
    except sqlite3.Error as e:
        if not _missing_table(e):
            logger.error("[AI-Chat] Verbrauchte Gutschriften nicht lesbar: %s – nächster Lauf", e)
        return []


def mark_credit_notified(credit_id: int) -> None:
    with _db() as con:
        con.execute("UPDATE ai_chat_user_credit SET notified=1 WHERE id=?", (int(credit_id),))


_COST_LOCK = threading.Lock()

def add_cost(user_id: int, cost: float) -> None:
    """
    Addiert Kosten zum globalen Budget (user_id=0) und zum User-Budget.
    Wird NACH dem API-Call mit den tatsächlichen Kosten aufgerufen.
    Liegt der User dabei über seinem Tageslimit, wird der Überhang von Gutschriften abgezogen.
    """
    with _COST_LOCK:                 # parallele Anfragen (Threads) dürfen Gutschriften nicht doppelt nutzen
        _add_cost_locked(user_id, cost)


def _add_cost_locked(user_id: int, cost: float) -> None:
    today = _today()
    now   = datetime.now(timezone.utc)
    used_before = get_user_cost_today(user_id) if user_id else 0.0
    with _db() as con:
        for uid in (0, user_id):
            con.execute(
                """INSERT INTO ai_chat_budget (date, user_id, cost_usd)
                   VALUES (?, ?, ?)
                   ON CONFLICT(date, user_id)
                   DO UPDATE SET cost_usd = cost_usd + excluded.cost_usd""",
                (today, uid, cost),
            )
        if user_id and user_id != 0:
            _consume_credit(con, user_id, used_before, cost)
        # Historisches Ausgaben-Ledger pro User (Tag/Woche/Monat/Jahr).
        # Nur echte User (nicht der globale Sammel-Eintrag user_id=0).
        if user_id and user_id != 0:
            periods = (
                ("day",   now.strftime("%Y-%m-%d")),
                ("week",  now.strftime("%G-W%V")),   # ISO-Jahr + ISO-Kalenderwoche
                ("month", now.strftime("%Y-%m")),
                ("year",  now.strftime("%Y")),
            )
            for ptype, pkey in periods:
                con.execute(
                    """INSERT INTO ai_chat_user_spend
                           (user_id, period_type, period_key, cost_usd, updated_at)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(user_id, period_type, period_key)
                       DO UPDATE SET cost_usd  = cost_usd + excluded.cost_usd,
                                     updated_at = excluded.updated_at""",
                    (user_id, ptype, pkey, cost, now.isoformat()),
                )


def _reset_time_str() -> str:
    """Gibt den nächsten Reset-Zeitpunkt als lesbaren String zurück.
    Zeigt UTC + MEZ (UTC+1) bzw. MESZ (UTC+2) je nach Jahreszeit."""
    import datetime as _dt
    now_utc = _dt.datetime.now(_dt.timezone.utc)
    # Naechster Reset = naechster Tag 00:00 UTC
    reset_utc = (now_utc + _dt.timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    # Sommerzeit: letzter Sonntag im Maerz bis letzter Sonntag im Oktober
    year = reset_utc.year
    # Letzter Sonntag im Maerz
    dst_start = max(
        _dt.datetime(year, 3, d, 2, tzinfo=_dt.timezone.utc)
        for d in range(25, 32)
        if _dt.datetime(year, 3, d).weekday() == 6
    )
    # Letzter Sonntag im Oktober
    dst_end = max(
        _dt.datetime(year, 10, d, 1, tzinfo=_dt.timezone.utc)
        for d in range(25, 32)
        if _dt.datetime(year, 10, d).weekday() == 6
    )
    if dst_start <= reset_utc < dst_end:
        offset, tz_name = 2, "MESZ"
    else:
        offset, tz_name = 1, "MEZ"
    reset_local = reset_utc + _dt.timedelta(hours=offset)
    return (
        f"00:00 UTC / {reset_local.strftime('%H:%M')} {tz_name} "
        f"({reset_utc.strftime('%d.%m.%Y')})"
    )


def check_budget(user_id: int, estimated_cost: float, lang: str = "en") -> tuple[bool, str]:
    """
    Prüft Jahres-, Monats-, globales Tages- und persönliches Budget (inkl. Gutschrift).

    Returns:
        (True, "")                falls Budget OK
        (False, Fehlermeldung)    falls Budget erschoepft
    """
    yl = yearly_limit()
    if yl is not None and get_global_cost_year() + estimated_cost > yl:
        return False, l10n.get("ai_budget_year_exhausted", lang, limit=yl,
                               remaining=max(0.0, yl - get_global_cost_year()),
                               estimated=estimated_cost, reset=_year_reset_str())
    ml = monthly_limit()
    if ml is not None and get_global_cost_month() + estimated_cost > ml:
        return False, l10n.get("ai_budget_month_exhausted", lang, limit=ml,
                               remaining=max(0.0, ml - get_global_cost_month()),
                               estimated=estimated_cost, reset=_month_reset_str())

    global_used = get_global_cost_today()
    user_used   = get_user_cost_today(user_id)
    reset_str   = _reset_time_str()
    dl = daily_limit()

    if global_used + estimated_cost > dl:
        remaining = max(0.0, dl - global_used)
        return False, l10n.get(
            "ai_budget_global_exhausted", lang,
            limit=dl, remaining=remaining,
            estimated=estimated_cost, reset=reset_str,
        )

    user_limit = cfg.AI_CHAT_USER_DAILY_BUDGET_USD
    if user_used + estimated_cost > user_limit:
        credit = credit_remaining(user_id)
        if user_used + estimated_cost - max(user_used, user_limit) <= credit:
            return True, ""                      # Gutschrift deckt den Überhang
        remaining = max(0.0, user_limit - user_used) + credit
        return False, l10n.get(
            "ai_budget_user_exhausted", lang,
            limit=user_limit, remaining=remaining,
            estimated=estimated_cost, reset=reset_str,
        )

    return True, ""


def get_budget_status(user_id: int) -> dict:
    """Gibt eine Zusammenfassung des aktuellen Budget-Status zurück."""
    global_used = get_global_cost_today()
    user_used   = get_user_cost_today(user_id)
    dl = daily_limit()
    ml = monthly_limit()
    yl = yearly_limit()
    m_used = get_global_cost_month() if ml is not None else 0.0
    y_used = get_global_cost_year() if yl is not None else 0.0
    return {
        "global_used":  global_used,
        "global_limit": dl,
        "global_pct":   (global_used / dl * 100) if dl else 0.0,
        "user_used":    user_used,
        "user_limit":   cfg.AI_CHAT_USER_DAILY_BUDGET_USD,
        "user_pct":     (user_used / cfg.AI_CHAT_USER_DAILY_BUDGET_USD * 100)
                         if cfg.AI_CHAT_USER_DAILY_BUDGET_USD else 0.0,
        "user_credit":  credit_remaining(user_id),
        "month_used":   m_used,
        "month_limit":  ml,
        "month_pct":    (m_used / ml * 100) if ml else 0.0,
        "month_reset":  _month_reset_str() if ml is not None else None,
        "year_used":    y_used,
        "year_limit":   yl,
        "year_pct":     (y_used / yl * 100) if yl else 0.0,
        "year_reset":   _year_reset_str() if yl is not None else None,
    }


# ── Konversations-Historie ────────────────────────────────────────────────────

def save_conversation(
    bot_message_id: int,
    user_id: int,
    channel_id: int,
    history: list,
    model: str = "",
) -> None:
    """
    Speichert die Konversations-Historie für eine Bot-Message-ID.
    Wird NACH dem Senden der Bot-Antwort aufgerufen (dann kennen wir die ID).
    ``model`` = das für diese Antwort genutzte Modell (fuer Reply-Fortsetzung).
    """
    expires = (
        datetime.now(timezone.utc)
        + timedelta(hours=cfg.AI_CHAT_CONVERSATION_TTL_HOURS)
    ).isoformat()
    with _db() as con:
        con.execute(
            """INSERT OR REPLACE INTO ai_chat_history
               (message_id, user_id, channel_id, history_json, created_at, expires_at, model)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                bot_message_id,
                user_id,
                channel_id,
                json.dumps(history, ensure_ascii=False),
                datetime.now(timezone.utc).isoformat(),
                expires,
                model or "",
            ),
        )


def load_conversation(bot_message_id: int, user_id: Optional[int] = None) -> Optional[list]:
    """
    Lädt die gespeicherte Konversations-Historie für eine Bot-Message-ID.
    Gibt None zurück wenn keine oder abgelaufene Historie vorhanden.
    Mit ``user_id`` nur, wenn das Gespräch dieser Person gehört (fremde Antworten
    starten ein neues Gespräch, statt deren Verlauf mitzunehmen).
    """
    now = datetime.now(timezone.utc).isoformat()
    sql = "SELECT history_json FROM ai_chat_history WHERE message_id=? AND expires_at > ?"
    params: tuple = (bot_message_id, now)
    if user_id is not None:
        sql += " AND user_id=?"
        params += (int(user_id),)
    with _db() as con:
        row = con.execute(sql, params).fetchone()
    return json.loads(row[0]) if row else None


def load_conversation_model(bot_message_id: int) -> Optional[str]:
    """
    Gibt das für eine Bot-Antwort verwendete Modell zurück (fuer Reply-Fortsetzung
    mit demselben Modell). None, wenn keine/abgelaufene Historie oder kein Modell.
    """
    now = datetime.now(timezone.utc).isoformat()
    with _db() as con:
        row = con.execute(
            """SELECT model FROM ai_chat_history
               WHERE message_id=? AND expires_at > ?""",
            (bot_message_id, now),
        ).fetchone()
    return (row[0] or None) if row else None


def get_user_model(user_id: int) -> Optional[str]:
    """Zuletzt vom User gewaehltes Modell (fuer die Dropdown-Vorauswahl)."""
    with _db() as con:
        row = con.execute(
            "SELECT model FROM ai_chat_user_model WHERE user_id=?",
            (user_id,),
        ).fetchone()
    return (row[0] or None) if row else None


def set_user_model(user_id: int, model: str) -> None:
    """Merkt sich das zuletzt gewaehlte Modell eines Users."""
    with _db() as con:
        con.execute(
            """INSERT INTO ai_chat_user_model (user_id, model, updated_at)
               VALUES (?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET
                   model=excluded.model, updated_at=excluded.updated_at""",
            (user_id, model, datetime.now(timezone.utc).isoformat()),
        )


def cleanup_expired_conversations() -> int:
    """
    Loescht abgelaufene Konversationen aus der DB.
    Wird regelmaessig vom Cleanup-Task aufgerufen.
    """
    now = datetime.now(timezone.utc).isoformat()
    with _db() as con:
        cur = con.execute(
            "DELETE FROM ai_chat_history WHERE expires_at <= ?", (now,)
        )
        return cur.rowcount


# ── Eingabe-Validierung ───────────────────────────────────────────────────────

def validate_input(text: str) -> tuple[bool, str]:
    """
    Prüft den User-Input auf Inhalt.
    Längen-Check für getippte Nachrichten erfolgt bereits im Cog (vor Datei-Anhang).
    Hier wird nur noch auf leere Eingabe geprüft.
    """
    text = text.strip()
    if not text:
        return False, "❌ Leere Nachricht – bitte schreib etwas."
    return True, ""


def trim_history(history: list) -> list:
    """
    Begrenzt die Konversations-Historie auf AI_CHAT_MAX_HISTORY_TURNS Runden.
    Entfernt immer das aelteste user+assistant-Paar vom Anfang.
    Schuetzt vor ballonierendem Kontext (= teure Requests).
    """
    max_msgs = cfg.AI_CHAT_MAX_HISTORY_TURNS * 2  # je 1× user + 1× assistant
    while len(history) > max_msgs:
        history = history[2:]
    return history


def chunk_discord(text: str, max_len: int = 1990) -> list[str]:
    """
    Teilt langen Text in Discord-kompatible Stuecke (max. 2000 Zeichen).
    Versucht an Zeilenumbruechen zu trennen.
    """
    if len(text) <= max_len:
        return [text]
    chunks: list[str] = []
    while text:
        if len(text) <= max_len:
            chunks.append(text)
            break
        split_at = text.rfind("\n", 0, max_len)
        if split_at <= 0:
            split_at = max_len
        chunks.append(text[:split_at].rstrip())
        text = text[split_at:].lstrip("\n")
    return chunks


# ── Hauptfunktion: API-Call ───────────────────────────────────────────────────

def _failed(user_id: int, spent: float, answer: str) -> dict:
    """Fehlerantwort; bereits bezahlte Teile (Vorab-Klassifikation, frühere Werkzeug-Runden)
    werden trotzdem verbucht, sonst zählen die Limits zu wenig."""
    if spent > 0:
        try:
            add_cost(user_id, spent)
        except Exception as e:
            logger.error("[AI-Chat] Kosten $%.6f für user=%s NICHT verbucht: %s", spent, user_id, e)
    return {"ok": False, "answer": answer, "cost": spent, "history": [], "is_error": True}


def _without_images(messages: list) -> list:
    """Bilder nicht im gespeicherten Verlauf behalten: sonst würden sie bei jeder Folgefrage
    erneut mitgeschickt und bezahlt (und landen im Datenexport). Platzhalter „[Bild]“."""
    out = []
    for m in messages:
        c = m.get("content")
        if isinstance(c, list):
            c = [{"type": "text", "text": "[Bild]"} if isinstance(b, dict) and b.get("type") == "image" else b
                 for b in c]
            m = {**m, "content": c}
        out.append(m)
    return out


async def chat(
    user_id: int,
    user_message: str,
    prev_bot_message_id: Optional[int] = None,
    channel_id: int = 0,
    images: Optional[list[tuple[bytes, str]]] = None,
    user_lang: str = "en",
    model: Optional[str] = None,
) -> dict:
    """
    Sendet eine Nachricht an das konfigurierte Claude-Modell.
    Standard: AI_CHAT_MODEL (siehe .env / config.py).

    Ablauf:
      1. Eingabe validieren (Laenge)
      2. Konversations-Historie laden (falls Reply auf Bot-Nachricht)
      3. Pre-Budget-Check (Kostenschaetzung)
      4. API-Call (einfacher String-System-Prompt, kein Caching)
      5. Tatsächliche Kosten tracken
      6. Aktualisierte History zurückgeben (zum Speichern nach bot.reply)

    Args:
        user_id:             Discord User-ID (für Budget-Tracking)
        user_message:        Nachrichtentext vom User
        prev_bot_message_id: Discord-Message-ID der vorherigen Bot-Antwort
                             (für Konversations-Fortsetzung via Reply)
        channel_id:          Discord-Channel-ID (wird mit History gespeichert)

    Returns dict:
        ok       (bool)  – True = Antwort vorhanden
        answer   (str)   – Antworttext oder Fehlermeldung
        cost     (float) – Tatsächliche Kosten in USD (0.0 bei Fehler)
        history  (list)  – Aktualisierte History ([] bei Fehler)
        is_error (bool)  – True bei technischem Fehler (nicht Budget-Problem)
    """

    # 0. Modell bestimmen (Default: konfiguriertes .env-Modell)
    model = model or cfg.AI_CHAT_MODEL

    # Vom Betreiber abgeschaltet (z. B. wenig Guthaben): keine Anfrage, keine Kosten
    if not await asyncio.to_thread(chat_enabled):
        return {"ok": False, "answer": l10n.get("ai_chat_disabled", user_lang), "cost": 0.0,
                "history": [], "is_error": False, "disabled": True, "model": model}

    # 1. Eingabe validieren
    ok, _reason = validate_input(user_message)
    if not ok:
        return {"ok": False, "answer": l10n.get("ai_err_empty", user_lang), "cost": 0.0,
                "history": [], "is_error": False, "model": model}

    user_message = user_message.strip()

    # 2. Konversations-Historie laden
    history: list = []
    if prev_bot_message_id:
        loaded = load_conversation(prev_bot_message_id, user_id)
        if loaded:
            history = trim_history(loaded)
            logger.debug(
                f"[AI-Chat] History geladen für msg_id={prev_bot_message_id} "
                f"({len(history)} Einträge)"
            )

    history_chars = sum(len(m.get("content", "") if isinstance(m.get("content"), str) else "") for m in history)
    num_images    = len(images) if images else 0

    # 3. Nachrichten für API zusammenstellen
    import base64 as _b64
    if images:
        user_content: list = []
        for img_bytes, media_type in images:
            user_content.append({
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": media_type,
                    "data": _b64.b64encode(img_bytes).decode(),
                },
            })
        if user_message:
            user_content.append({"type": "text", "text": user_message})
        messages = history + [{"role": "user", "content": user_content}]
    else:
        messages = history + [{"role": "user", "content": user_message}]

    # 5. Shop-Daten 3-stufig bestimmen
    #    Stage 1: Keyword-Check (kostenlos)
    #    Stage 2: Haiku-Klassifikation (nur wenn kein Keyword gefunden)
    #    Stage 3: Shop-Block in System-Prompt einbetten (oder weglassen)
    from utils.sheets_shop_data import get_cached_block as _shop_block

    precheck_cost = 0.0
    if _needs_shop_data(user_message):
        shop_data = _shop_block()
        logger.debug("[AI-Chat] Stage 1: Keyword-Treffer → Shop-Daten eingeschlossen")
    else:
        classify    = await _classify_shop_haiku(user_message)
        precheck_cost = classify["cost"]
        shop_data   = _shop_block() if classify["needs_shop"] else None
        logger.debug(
            f"[AI-Chat] Stage 2: Haiku → shop={classify['needs_shop']} "
            f"(precheck_cost=${precheck_cost:.6f})"
        )

    # Sprachspezifischen System-Prompt auswaehlen (Fallback: User-Sprache → en)
    base_prompt = (
        cfg.AI_CHAT_SYSTEM_PROMPTS.get(user_lang)
        or cfg.AI_CHAT_SYSTEM_PROMPTS.get("en")
    )
    if not base_prompt:
        logger.error(
            "[AI-Chat] Kein System-Prompt verfügbar – ai_chat_system_prompt_en.txt fehlt"
        )
        return {
            "ok": False,
            "answer": l10n.get("ai_err_no_prompt", user_lang),
            "cost": 0.0, "history": [], "is_error": True,
        }
    system_prompt = (
        base_prompt + "\n\n" + shop_data
        if shop_data else
        base_prompt
    )
    tools = None
    if cfg.AI_CHAT_TOOLS:
        from utils.ai_tools import TOOLS, SYSTEM_HINT
        tools = TOOLS
        system_prompt += "\n\n" + SYSTEM_HINT

    # 5. Pre-Budget-Check mit EXAKTER Token-Zählung (count_tokens); Fallback auf
    #    die Zeichen-Heuristik, falls der Endpoint nicht erreichbar ist. Output
    #    wird konservativ mit dem Maximum angesetzt.
    # Output realistisch ansetzen (Antworten liegen meist unter dem Maximum) statt
    # immer das Maximum -> vermeidet stark ueberhoehte Schaetzungen / Fehl-Blocks.
    est_output_tokens = cfg.AI_CHAT_MAX_OUTPUT_TOKENS * cfg.AI_CHAT_BUDGET_OUTPUT_RATIO
    input_tokens = await count_input_tokens(model, system_prompt, messages)
    if input_tokens is not None:
        price_in, price_out = prices_for(model, input_tokens)
        estimated = input_tokens * price_in + est_output_tokens * price_out + precheck_cost
    else:
        estimated = estimate_cost(len(user_message), history_chars, num_images, model) + precheck_cost
    budget_ok, budget_msg = await asyncio.to_thread(check_budget, user_id, estimated, user_lang)
    if not budget_ok:
        if precheck_cost:
            await asyncio.to_thread(add_cost, user_id, precheck_cost)   # bereits verbrauchte Haiku-Vorklassifikation abrechnen
        return {"ok": False, "answer": budget_msg, "cost": precheck_cost,
                "history": [], "is_error": False,
                "budget_exceeded": True, "budget_scope": budget_scope(estimated),
                "estimated": estimated, "model": model}

    # 6. API-Call. Prompt-Caching NUR bei Reply-Fortsetzung (aktives Gespraech):
    #    dann kommen weitere Turns schnell und mit identischem System+Shop-Praefix
    #    -> Folge-Turns lesen den 5-Min-Cache (0,1x) statt ihn voll zu bezahlen.
    #    Kalte Einzelfragen bleiben ungecacht (kein Write-Aufschlag ohne Nutzen).
    #    Ist der Praefix unter der Modell-Mindestlaenge, ignoriert Anthropic das
    #    cache_control kostenneutral.
    use_cache = cfg.AI_CHAT_PROMPT_CACHE and bool(prev_bot_message_id)
    if use_cache:
        system_param = [{
            "type": "text",
            "text": system_prompt,
            "cache_control": {"type": "ephemeral"},   # 5-Min-Cache
        }]
    else:
        system_param = system_prompt
    tool_cost = 0.0
    tool_calls = 0
    try:
        client   = _get_client()
        call_messages = list(messages)
        extra = {"tools": tools} if tools else {}
        response = await client.messages.create(
            model=model,
            max_tokens=cfg.AI_CHAT_MAX_OUTPUT_TOKENS,
            system=system_param,
            messages=call_messages,
            **extra,
        )
        # Werkzeug-Runden: Modell fragt Daten an → ausführen → Ergebnis zurückgeben.
        rounds = 0
        while tools and response.stop_reason == "tool_use" and rounds <= cfg.AI_CHAT_TOOL_ROUNDS:
            from utils.ai_tools import run_tool
            round_cost = calculate_cost(response.usage, model)
            tool_cost += round_cost
            rounds += 1
            results = []
            for block in response.content:
                if getattr(block, "type", "") == "tool_use":
                    tool_calls += 1
                    out = await run_tool(block.name, dict(block.input or {}))
                    logger.info(f"[AI-Chat] Werkzeug {block.name}({block.input}) → {len(out)} Zeichen")
                    results.append({"type": "tool_result", "tool_use_id": block.id, "content": out})
            call_messages = call_messages + [
                {"role": "assistant",
                 "content": [b.model_dump(mode="json", exclude_none=True) for b in response.content]},
                {"role": "user", "content": results},
            ]
            last = rounds >= cfg.AI_CHAT_TOOL_ROUNDS
            if not last:
                ok_more, _ = await asyncio.to_thread(check_budget, user_id, round_cost + tool_cost, user_lang)
                last = not ok_more
            response = await client.messages.create(
                model=model,
                max_tokens=cfg.AI_CHAT_MAX_OUTPUT_TOKENS,
                system=system_param,
                messages=call_messages,
                tools=tools,
                **({"tool_choice": {"type": "none"}} if last else {}),
            )

    except anthropic.RateLimitError:
        logger.warning("[AI-Chat] Rate-Limit erreicht")
        return _failed(user_id, precheck_cost + tool_cost, l10n.get("ai_err_ratelimit", user_lang))
    except anthropic.APIStatusError as e:
        logger.error(f"[AI-Chat] API-Statusfehler {e.status_code}: {e.message}")
        return _failed(user_id, precheck_cost + tool_cost,
                       l10n.get("ai_err_api", user_lang, status=e.status_code))
    except Exception as e:
        logger.error(f"[AI-Chat] Unbekannter Fehler: {e}", exc_info=True)
        return _failed(user_id, precheck_cost + tool_cost, l10n.get("ai_err_unknown", user_lang))

    # 7. Antwort extrahieren
    answer = "".join(
        block.text for block in response.content if hasattr(block, "text")
    ) or l10n.get("ai_no_answer", user_lang)

    # 8. Tatsächliche Kosten tracken (gewaehltes Modell + Haiku-Precheck falls vorhanden)
    actual_cost = calculate_cost(response.usage, model) + precheck_cost + tool_cost
    try:
        await asyncio.to_thread(add_cost, user_id, actual_cost)
    except Exception as e:                      # Antwort trotzdem ausliefern, Fehler sichtbar loggen
        logger.error("[AI-Chat] Kosten $%.6f für user=%s NICHT verbucht: %s", actual_cost, user_id, e)

    logger.info(
        f"[AI-Chat] user={user_id} "
        f"in={response.usage.input_tokens}t "
        f"out={response.usage.output_tokens}t "
        f"cache_w={getattr(response.usage, 'cache_creation_input_tokens', 0)}t "
        f"cache_h={getattr(response.usage, 'cache_read_input_tokens', 0)}t "
        f"cost=${actual_cost:.6f}"
        + (f" (inkl. Haiku-Precheck ${precheck_cost:.6f})" if precheck_cost else "")
        + (f" · {tool_calls} Werkzeug-Aufrufe (${tool_cost:.6f})" if tool_calls else "")
    )

    # 9. Aktualisierte History (wird vom Cog nach bot.reply() gespeichert)
    new_history = trim_history(
        _without_images(messages) + [{"role": "assistant", "content": answer}]
    )

    return {
        "ok":       True,
        "answer":   answer,
        "cost":     actual_cost,
        "history":  new_history,
        "is_error": False,
        "model":    model,
    }
