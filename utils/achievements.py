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
utils/achievements.py – Erfolge-System (Registry + Auswertung).

Alles wird bei Abfrage frisch aus vorhandenen Tabellen + user_events berechnet.
Freischaltungen werden in `achievements` persistiert (Datum + versteckte bleiben
aufgedeckt). Titel/Beschreibungen liegen als l10n-Keys vor: ach_<id>_t / ach_<id>_d.
"""
import logging

from utils.db import execute_db
from utils.localization import l10n
from utils.embeds import send_embeds_to

logger = logging.getLogger(__name__)


class Ach:
    __slots__ = ("id", "emoji", "hidden", "cat", "check")

    def __init__(self, id, emoji, hidden, cat, check):
        self.id = id
        self.emoji = emoji
        self.hidden = hidden
        self.cat = cat          # "avail" | "price" | "community" | "hidden"
        self.check = check      # stats -> (current, target)


# Funktionsbereiche der User-Befehle (für 'Werkzeugkasten' / 'Komplettist').
_USER_CMD_AREAS = {
    "avail":     {"notification", "history", "testnotification", "delete_notifications"},
    "price":     {"track_price", "my_price_tracking", "untrack_price", "price_history", "set_target"},
    "browse":    {"sells", "offers"},
    "community": {"codes", "digest", "achievements"},
}
# Halter-Karte zählt nur mit, wenn das Feature aktiv ist (sonst wäre der Erfolg unerreichbar).
try:
    from config import MAP_ENABLED as _MAP_ENABLED
except ImportError:
    _MAP_ENABLED = False
if _MAP_ENABLED:
    _USER_CMD_AREAS["map"] = {"map_join", "map_tags", "event_add"}
_USER_COMMANDS = set().union(*_USER_CMD_AREAS.values())
_TOOLBOX_TARGET = len(_USER_CMD_AREAS)                    # alle Bereiche (4 bzw. 5)
_COMPLETIONIST_TARGET = len(_USER_COMMANDS) - 2           # 12 von 14 bzw. 15 von 17


# Reihenfolge = Anzeige-Reihenfolge
ACHIEVEMENTS = [
    Ach("first_notif", "🔔", False, "avail",     lambda s: (min(s["notif"], 1), 1)),
    Ach("collector",   "📋", False, "avail",     lambda s: (s["notif"], 10)),
    Ach("bought",      "🛒", False, "avail",     lambda s: (min(s["notif_completed"], 1), 1)),
    Ach("variety",     "🌈", False, "avail",     lambda s: (s["notif_species"], 10)),
    Ach("price_first", "📉", False, "price",     lambda s: (min(s["tracked"], 1), 1)),
    Ach("price_pro",   "📊", False, "price",     lambda s: (s["tracked"], 10)),
    Ach("target_first","🎯", False, "price",     lambda s: (min(s["targets"], 1), 1)),
    Ach("watch_first", "🔭", False, "price",     lambda s: (min(s["watches"], 1), 1)),
    Ach("digest_sub",  "📬", False, "community", lambda s: (min(s["digest"], 1), 1)),
    Ach("code_bringer_1","🏷️", False, "community", lambda s: (min(s["codes"], 1), 1)),
    Ach("code_bringer_2","🏷️", False, "community", lambda s: (s["codes"], 5)),
    Ach("code_bringer_3","🏷️", False, "community", lambda s: (s["codes"], 15)),
    Ach("ai_first",    "🤖", False, "community", lambda s: (min(s["ai_used"], 1), 1)),
    Ach("inat_10",     "🔬", False, "community", lambda s: (s["inat_species"], 10)),
    Ach("inat_25",     "🔬", False, "community", lambda s: (s["inat_species"], 25)),
    Ach("inat_50",     "🔬", False, "community", lambda s: (s["inat_species"], 50)),
    Ach("swarm_first", "🪽", False, "community", lambda s: (min(s["swarm_reports"], 1), 1)),
    Ach("swarm_10",    "🪽", False, "community", lambda s: (s["swarm_reports"], 10)),
    Ach("swarm_taxa",  "🧭", False, "community", lambda s: (s["swarm_taxa"], 5)),
    # Aktivität / Nutzung
    Ach("regular",      "📅", False, "usage", lambda s: (s["distinct_days"], 7)),
    Ach("marathon",     "🏃", False, "usage", lambda s: (s["max_per_day"], 15)),
    Ach("power_user",   "💪", False, "usage", lambda s: (s["cmd_total"], 100)),
    Ach("toolbox",      "🧰", False, "usage", lambda s: (s["cmd_areas"], _TOOLBOX_TARGET)),
    Ach("completionist","🏆", False, "usage", lambda s: (s["cmd_user_done"], _COMPLETIONIST_TARGET)),
    # Versteckte
    Ach("night_owl",   "🦉", True,  "hidden",    lambda s: (1 if s["night"] else 0, 1)),
    Ach("explorer",    "🧭", True,  "hidden",    lambda s: (s["distinct_cmds"], 8)),
    Ach("bargain",     "⚡", True,  "hidden",    lambda s: (1 if s["target_hit"] else 0, 1)),
    Ach("genus_hunter","🧬", True,  "hidden",    lambda s: (min(s["watch_genus"], 1), 1)),
    Ach("early_bird",  "🌅", True,  "hidden",    lambda s: (1 if s["early"] else 0, 1)),
    Ach("helpseeker",  "🆘", True,  "hidden",    lambda s: (1 if s["help_used"] else 0, 1)),
    Ach("oops",        "🙈", True,  "hidden",    lambda s: (1 if s["had_error"] else 0, 1)),
    Ach("swarm_opener","🎉", True,  "hidden",    lambda s: (min(s["swarm_opener"], 1), 1)),
    # Meta (wird gesondert berechnet, check bekommt s["_visible_unlocked"]/s["_visible_total"])
    Ach("all_visible", "🐜", True,  "hidden",    lambda s: (s["_visible_unlocked"], s["_visible_total"])),
]

_VISIBLE_TOTAL = sum(1 for a in ACHIEVEMENTS if not a.hidden)


# Metamorphose-Ränge nach Anzahl freigeschalteter Erfolge (Ei → Königin).
RANKS = [
    (0,  "egg",     "🥚"),
    (1,  "larva",   "🐛"),
    (6,  "pupa",    "⚪"),
    (12, "worker",  "🐜"),
    (18, "soldier", "🪖"),
    (24, "queen",   "👑"),
]


def rank_for(unlocked: int):
    """(index, key, emoji) für die Anzahl freigeschalteter Erfolge."""
    idx = 0
    for i, (thr, _k, _e) in enumerate(RANKS):
        if unlocked >= thr:
            idx = i
    _thr, key, emoji = RANKS[idx]
    return idx, key, emoji


def next_rank_threshold(unlocked: int):
    """Schwelle des nächsten Rangs – oder None beim Maximalrang."""
    for thr, _k, _e in RANKS:
        if unlocked < thr:
            return thr
    return None


async def _count(bot, sql, params) -> int:
    rows = await execute_db(bot, sql, params, fetch=True)
    if not rows:
        return 0
    val = rows[0][0]
    return int(val) if val is not None else 0


async def gather_stats(bot, user_id: str, username: str | None = None) -> dict:
    """Sammelt alle für die Erfolge nötigen Kennzahlen eines Users."""
    uid = str(user_id)
    s = {}
    s["notif"]           = await _count(bot, "SELECT COUNT(*) FROM notifications WHERE user_id=?", (uid,))
    s["notif_completed"] = await _count(bot, "SELECT COUNT(*) FROM notifications WHERE user_id=? AND status='completed'", (uid,))
    s["notif_species"]   = await _count(bot, "SELECT COUNT(DISTINCT species) FROM notifications WHERE user_id=?", (uid,))
    s["tracked"]         = await _count(bot, "SELECT COUNT(*) FROM user_price_tracking WHERE user_id=?", (uid,))
    s["targets"]         = await _count(bot, "SELECT COUNT(*) FROM user_price_tracking WHERE user_id=? AND target_price IS NOT NULL", (uid,))
    s["watches"]         = await _count(bot, "SELECT COUNT(*) FROM user_species_watch WHERE user_id=?", (uid,))
    s["watch_genus"]     = await _count(bot, "SELECT COUNT(*) FROM user_species_watch WHERE user_id=? AND is_genus=1", (uid,))
    s["digest"]          = await _count(bot, "SELECT COUNT(*) FROM digest_subscribers WHERE user_id=?", (uid,))
    s["codes"]           = await _count(bot, "SELECT COUNT(*) FROM discount_codes WHERE author_id=? "
                                             "OR (author_id IS NULL AND author=? AND author<>'')", (uid, username or ""))
    s["ai_used"]         = await _count(bot, "SELECT COUNT(*) FROM ai_chat_budget WHERE user_id=?", (uid,))
    try:                                     # iNat: gefundene Arten insgesamt (nur verknüpft + eigene)
        from utils.inat import user_stats as _inat_stats
        s["inat_species"] = (await _inat_stats(bot, uid))["species"]
    except Exception:
        s["inat_species"] = 0

    # Schwarmflug-Kanal (utils/swarm.py): eigene Meldungen, verschiedene Arten, Saison eröffnet.
    # Gezählt werden nur Meldungen ab dem Einschalten (swarm_meta.ach_since), keine alten Posts.
    try:
        since = "(SELECT value FROM swarm_meta WHERE key='ach_since')"
        s["swarm_reports"] = await _count(bot, "SELECT COUNT(DISTINCT message_id) FROM swarm_reports "
                                               f"WHERE author_id=? AND indoor=0 AND posted_at >= {since}", (uid,))
        s["swarm_taxa"] = await _count(bot, "SELECT COUNT(DISTINCT genus || ' ' || species) FROM swarm_reports "
                                            "WHERE author_id=? AND species IS NOT NULL AND indoor=0 "
                                            f"AND posted_at >= {since}", (uid,))
        s["swarm_opener"] = await _count(bot, "SELECT COUNT(*) FROM swarm_season WHERE author_id=?", (uid,))
    except Exception:
        s["swarm_reports"] = s["swarm_taxa"] = s["swarm_opener"] = 0

    ev_rows = await execute_db(bot, "SELECT event, ts FROM user_events WHERE user_id=?", (uid,), fetch=True) or []
    cmd_set, night, early, target_hit = set(), False, False, False
    cmd_total = 0
    per_day: dict[str, int] = {}
    for r in ev_rows:
        ev = r["event"] if not isinstance(r, (tuple, list)) else r[0]
        ts = r["ts"]    if not isinstance(r, (tuple, list)) else r[1]
        if ev == "target_hit":
            target_hit = True
        elif ev.startswith("cmd:"):
            cmd_set.add(ev[4:])
            cmd_total += 1
            day = str(ts)[:10]
            if len(day) == 10:
                per_day[day] = per_day.get(day, 0) + 1
        # ts-Format: 'YYYY-MM-DD HH:MM:SS' (UTC von SQLite)
        try:
            hour = int(str(ts)[11:13])
            if hour in (2, 3):
                night = True
            if hour in (5, 6):
                early = True
        except (ValueError, IndexError):
            pass
    # Ältere Ereignisse (> 1 Jahr) liegen nur noch zusammengefasst vor (utils/retention.py)
    try:
        summ = await execute_db(bot, "SELECT * FROM user_event_summary WHERE user_id=?", (uid,), fetch=True)
    except Exception:
        summ = None
    if summ:
        o = summ[0]
        cmd_set |= set(filter(None, (o["cmds"] or "").split(",")))
        cmd_total += o["cmd_total"] or 0
        night, early = night or bool(o["night"]), early or bool(o["early"])
        target_hit = target_hit or bool(o["target_hit"])
    s["distinct_cmds"] = len(cmd_set)
    s["cmd_set"]       = cmd_set
    s["cmd_total"]     = cmd_total
    s["distinct_days"] = len(per_day) + ((summ[0]["days"] or 0) if summ else 0)
    s["max_per_day"]   = max(max(per_day.values()) if per_day else 0,
                             (summ[0]["max_per_day"] or 0) if summ else 0)
    s["night"]         = night
    s["early"]         = early
    s["target_hit"]    = target_hit
    s["help_used"]     = "help" in cmd_set
    s["cmd_areas"]     = sum(1 for cmds in _USER_CMD_AREAS.values() if cmd_set & cmds)
    s["cmd_user_done"] = len(cmd_set & _USER_COMMANDS)

    # Fehlversuche kennt nur command_log (user_events speichert keine Fehler) – 'Ups!'
    try:
        s["had_error"] = (await _count(
            bot,
            "SELECT COUNT(*) FROM command_log WHERE user_id=? AND status LIKE 'error%'",
            (uid,),
        )) > 0
    except Exception:
        s["had_error"] = False
    return s


def evaluate(stats: dict) -> list:
    """
    Wertet alle Erfolge aus.
    Rückgabe: [(ach, current, target, unlocked_bool), …] in Anzeige-Reihenfolge.
    """
    results = []
    visible_unlocked = 0
    # erst alle außer Meta
    for a in ACHIEVEMENTS:
        if a.id == "all_visible":
            continue
        cur, tgt = a.check(stats)
        cur = min(cur, tgt)
        unlocked = cur >= tgt
        if unlocked and not a.hidden:
            visible_unlocked += 1
        results.append([a, cur, tgt, unlocked])
    # Meta zuletzt
    stats["_visible_unlocked"] = visible_unlocked
    stats["_visible_total"]    = _VISIBLE_TOTAL
    meta = next(a for a in ACHIEVEMENTS if a.id == "all_visible")
    cur, tgt = meta.check(stats)
    results.append([meta, cur, tgt, cur >= tgt])
    # Reihenfolge wie ACHIEVEMENTS
    order = {a.id: i for i, a in enumerate(ACHIEVEMENTS)}
    results.sort(key=lambda r: order[r[0].id])
    return results


async def log_event(bot, user_id, event: str) -> None:
    """Schreibt ein leichtes Event (z.B. 'cmd:track_price', 'target_hit')."""
    try:
        await execute_db(
            bot, "INSERT INTO user_events (user_id, event) VALUES (?, ?)",
            (str(user_id), event), commit=True,
        )
    except Exception as e:
        logger.debug("log_event failed: %s", e)


async def check_and_grant(bot, user, lang: str = "en") -> list:
    """
    Wertet aus, persistiert NEU freigeschaltete Erfolge und schickt pro neuem
    Erfolg eine dezente DM. Gibt die Auswertung (für /achievements) zurück.
    """
    uid = str(user.id)
    stats   = await gather_stats(bot, uid, getattr(user, "name", None))
    results = evaluate(stats)

    rows = await execute_db(bot, "SELECT achievement_id FROM achievements WHERE user_id=?", (uid,), fetch=True) or []
    have = {r["achievement_id"] if not isinstance(r, (tuple, list)) else r[0] for r in rows}

    granted = 0
    for a, cur, tgt, unlocked in results:
        if unlocked and a.id not in have:
            n = await execute_db(
                bot, "INSERT OR IGNORE INTO achievements (user_id, achievement_id) VALUES (?, ?)",
                (uid, a.id), commit=True,
            )
            if not n:
                continue                  # parallel schon vergeben → keine zweite PN
            granted += 1
            try:
                title = l10n.get(f"ach_{a.id}_t", lang)
                desc  = l10n.get(f"ach_{a.id}_d", lang)
                await send_embeds_to(user, l10n.get("ach_new_dm", lang, emoji=a.emoji, title=title, desc=desc))
            except Exception:
                pass  # DMs gesperrt o.ä. – Freischaltung bleibt trotzdem

    # Metamorphose-Rang-Aufstieg (aus der Anzahl freigeschalteter Erfolge)
    if granted:
        new_count = sum(1 for r in results if r[3])
        old_idx = rank_for(new_count - granted)[0]
        new_idx, rkey, remoji = rank_for(new_count)
        if new_idx > old_idx:
            try:
                await send_embeds_to(
                    user,
                    l10n.get("ach_rank_up_dm", lang, emoji=remoji, rank=l10n.get(f"rank_{rkey}", lang)),
                )
            except Exception:
                pass
    return results
