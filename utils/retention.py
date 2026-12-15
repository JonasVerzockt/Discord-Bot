# SPDX-License-Identifier: AGPL-3.0-or-later
"""
utils/retention.py – Aufbewahrungsfristen (täglicher Aufräumjob, cogs/tasks.py).

  Daten                         Frist
  user_events (Befehle)         365 Tage – vorher in user_event_summary hineingerechnet
  offer_alert_seen              90 Tage
  discount_scanned              365 Tage (der Backfill liest nur die letzten 360 Tage)
  ai_chat_budget (Tageskosten)  2 Jahre (Jahressummen bleiben möglich)
  geocode_cache                 180 Tage
  board_incidents (Board-DB)    1 Jahr (nur abgeschlossene Vorfälle), board_alerts dazu
  offer_alert_msgs              180 Tage
  offer_deferred                30 Tage
  fc_runs (Prognose-Läufe)      30 Tage
  account_delete_retry          bleibt (offene Löschaufträge, von Hand erledigen)
  *_seen ohne Beobachtung       sofort (Waisen)
"""
import logging
from datetime import datetime, timedelta, timezone

from utils.db import execute_db, execute_tx

logger = logging.getLogger(__name__)

EVENTS_DAYS = 365

# (Name, DELETE-Statement mit SQLite-Datumsfunktion)
_RULES: list[tuple[str, str]] = [
    ("offer_alert_seen", "DELETE FROM offer_alert_seen WHERE created_at < datetime('now', '-90 days')"),
    ("discount_scanned", "DELETE FROM discount_scanned WHERE scanned_at < datetime('now', '-365 days')"),
    ("ai_chat_budget",   "DELETE FROM ai_chat_budget WHERE date < date('now', '-2 years')"),
    ("geocode_cache",    "DELETE FROM geocode_cache WHERE created_at < datetime('now', '-180 days')"),
    # Reaktions-Zuordnung zu Angebots-PNs: nach einem halben Jahr reagiert niemand mehr
    ("offer_alert_msgs", "DELETE FROM offer_alert_msgs WHERE created_at < datetime('now', '-180 days')"),
    # Prognose-Laufvermerke: werden nur für den laufenden Tag gelesen
    ("fc_runs",          "DELETE FROM fc_runs WHERE day < date('now', '-30 days')"),
    # Zurückgestellte Angebote (Nachtruhe/⏸️): nach 30 Tagen nicht mehr aktuell
    # (aufgegebene Konto-Löschungen in account_delete_retry bleiben bewusst stehen: sie sind der
    # Nachweis eines noch offenen Löschauftrags und werden von Hand erledigt)
    ("offer_deferred",   "DELETE FROM offer_deferred WHERE created_at < datetime('now', '-30 days')"),
    # „Schon gemeldet“-Zeilen von Personen ohne Beobachtung bzw. Benachrichtigung (Waisen)
    ("user_species_watch_seen",
     "DELETE FROM user_species_watch_seen WHERE user_id NOT IN (SELECT user_id FROM user_species_watch)"),
    ("user_species_watch_variant_seen",
     "DELETE FROM user_species_watch_variant_seen WHERE user_id NOT IN (SELECT user_id FROM user_species_watch)"),
    ("user_seen_products",
     "DELETE FROM user_seen_products WHERE user_id NOT IN (SELECT user_id FROM notifications)"),
]
# swarm_scanned bleibt bewusst: cogs/swarm.py liest damit, welche alten Nachrichten schon
# eingelesen sind – ohne die Zeilen würden sie (samt KI-Klärung) erneut verarbeitet.


def _cutoff_day() -> str:
    """Grenze auf Tagesbeginn (UTC), damit kein Tag teils archiviert, teils live ist."""
    d = (datetime.now(timezone.utc) - timedelta(days=EVENTS_DAYS)).date()
    return f"{d.isoformat()} 00:00:00"


async def fold_old_events(bot) -> int:
    """Alte user_events je Person in user_event_summary einrechnen, dann löschen.
    Alles in EINER Transaktion – entweder vollständig übernommen oder gar nicht."""
    cut = _cutoff_day()
    rows = await execute_db(bot, "SELECT user_id, event, ts FROM user_events WHERE ts < ?", (cut,), fetch=True) or []
    if not rows:
        return 0
    per: dict[str, dict] = {}
    for r in rows:
        a = per.setdefault(r["user_id"], {"cmds": set(), "total": 0, "days": {}, "night": 0,
                                          "early": 0, "target": 0})
        ev, ts = r["event"], str(r["ts"])
        if ev == "target_hit":
            a["target"] = 1
        elif ev.startswith("cmd:"):
            a["cmds"].add(ev[4:])
            a["total"] += 1
            a["days"][ts[:10]] = a["days"].get(ts[:10], 0) + 1
        try:
            h = int(ts[11:13])
            a["night"] |= h in (2, 3)
            a["early"] |= h in (5, 6)
        except ValueError:
            pass
    old = {r["user_id"]: r for r in await execute_db(
        bot, "SELECT * FROM user_event_summary", fetch=True) or []}
    stmts = []
    for uid, a in per.items():
        o = old.get(uid)
        cmds = set(filter(None, (o["cmds"] if o else "").split(","))) | a["cmds"]
        stmts.append((
            "INSERT INTO user_event_summary (user_id, cmd_total, days, max_per_day, cmds, night, early, "
            "target_hit, updated_at) VALUES (?,?,?,?,?,?,?,?,datetime('now')) ON CONFLICT(user_id) DO UPDATE SET "
            "cmd_total=excluded.cmd_total, days=excluded.days, max_per_day=excluded.max_per_day, "
            "cmds=excluded.cmds, night=excluded.night, early=excluded.early, target_hit=excluded.target_hit, "
            "updated_at=excluded.updated_at",
            (uid, (o["cmd_total"] if o else 0) + a["total"], (o["days"] if o else 0) + len(a["days"]),
             max(o["max_per_day"] if o else 0, max(a["days"].values(), default=0)), ",".join(sorted(cmds)),
             int(bool(o and o["night"]) or a["night"]), int(bool(o and o["early"]) or a["early"]),
             int(bool(o and o["target_hit"]) or a["target"]))))
    stmts.append(("DELETE FROM user_events WHERE ts < ?", (cut,)))
    await execute_tx(bot, stmts)
    return len(rows)


async def run_retention(bot) -> dict[str, int]:
    """Alle Fristen anwenden. Ein Fehler in einer Regel stoppt die anderen nicht."""
    out: dict[str, int] = {}
    try:
        out["user_events"] = await fold_old_events(bot)
    except Exception:
        logger.error("🧹 Aufbewahrung user_events fehlgeschlagen", exc_info=True)
    for name, sql in _RULES:
        try:
            out[name] = max(0, await execute_db(bot, sql, commit=True) or 0)
        except Exception:
            logger.error("🧹 Aufbewahrung %s fehlgeschlagen", name, exc_info=True)
    try:
        from utils.board_db import board_exec
        out["board_incidents"] = max(0, await board_exec(
            "DELETE FROM board_incidents WHERE ended_at IS NOT NULL AND ended_at < datetime('now', '-1 year')") or 0)
    except Exception:
        logger.error("🧹 Aufbewahrung board_incidents fehlgeschlagen", exc_info=True)
    try:
        from utils.board_db import board_exec
        out["board_alerts"] = max(0, await board_exec(
            "DELETE FROM board_alerts WHERE incident_id NOT IN (SELECT id FROM board_incidents)") or 0)
    except Exception:
        logger.error("🧹 Aufbewahrung board_alerts fehlgeschlagen", exc_info=True)
    if out.get("offer_deferred"):
        logger.warning("🧹 %d pausierte Angebots-Alarme (⏸️) nach 30 Tagen ohne Freigabe gelöscht",
                       out["offer_deferred"])
    if any(out.values()):
        logger.info("🧹 Aufbewahrungsfristen: %s", ", ".join(f"{k} {v}" for k, v in out.items() if v))
    return out
