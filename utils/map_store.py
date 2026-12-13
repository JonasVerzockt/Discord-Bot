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
utils/map_store.py – Datenzugriff der Halter-Karte (Einträge, Zusatzregionen, Zusagen, Events).

Gemeinsam genutzt von cogs/map.py (Befehle) und cogs/map_tasks.py (Austritt, Ablauf,
Aufräumen) – vorher importierte map_tasks diese Funktionen direkt aus dem Map-Cog.

Hinweis: Die vollständige Löschung über „Mein Konto“ (utils/account.py, AREAS["map"]) entfernt
zusätzlich Erinnerungs-Merker (map_rsvp_reminded) und anonymisiert eingereichte Events.
"""
import logging

from utils import geo
from utils.db import execute_db, execute_tx

logger = logging.getLogger(__name__)


MAX_EXTRA_REGIONS = 2


async def _load_extra_regions(bot, uid) -> list[tuple[str, str]]:
    rows = await execute_db(bot, "SELECT country, region_code FROM map_entry_regions WHERE user_id=?",
                            (str(uid),), fetch=True) or []
    return [(r["country"], r["region_code"]) for r in rows]


async def _save_extra_regions(bot, uid, pairs) -> None:
    uid = str(uid)
    await execute_db(bot, "DELETE FROM map_entry_regions WHERE user_id=?", (uid,), commit=True)
    valid = geo.all_regions()
    for cc, code in list(pairs)[:MAX_EXTRA_REGIONS]:
        if code in valid.get(cc, {}):
            await execute_db(bot,
                "INSERT OR IGNORE INTO map_entry_regions (user_id, country, region_code) VALUES (?,?,?)",
                (uid, cc, code), commit=True)


def _region_label(cc: str, code: str) -> str:
    return geo.all_regions().get(cc, {}).get(code, code)


_ENTRY_DELETE = ("DELETE FROM map_entry_tags WHERE user_id=?",
                 "DELETE FROM map_entry_regions WHERE user_id=?",
                 "DELETE FROM map_entries WHERE user_id=?")


async def _delete_entry(bot, uid, *, with_rsvps: bool = False):
    """Karteneintrag (und optional Zusagen) in EINER Transaktion löschen – kein halber Eintrag."""
    uid = str(uid)
    stmts = [(q, (uid,)) for q in _ENTRY_DELETE]
    if with_rsvps:
        stmts.append(("DELETE FROM map_event_rsvp WHERE user_id=?", (uid,)))
    await execute_tx(bot, stmts)


async def migrate_fuzz(bot, meters: int) -> int:
    """Einmalig: alle Pins vom alten, berechenbaren Versatz auf den geheimen HMAC-Versatz
    umstellen (alten Versatz abziehen → PLZ-Mitte → neuen addieren). Läuft in EINER
    Transaktion zusammen mit der Markierung in bot_flags – kein halber Zwischenstand."""
    done = await execute_db(bot, "SELECT 1 FROM bot_flags WHERE key='geo_fuzz_v' AND value='2'", fetch=True)
    if done:
        return 0
    rows = await execute_db(bot, "SELECT user_id, lat_fuzzed, lon_fuzzed FROM map_entries "
                                 "WHERE lat_fuzzed IS NOT NULL AND lon_fuzzed IS NOT NULL", fetch=True) or []
    stmts = []
    for r in rows:
        lat0, lon0 = geo.unfuzz_legacy(r["lat_fuzzed"], r["lon_fuzzed"], r["user_id"], meters)
        nlat, nlon = geo.fuzz(lat0, lon0, r["user_id"], meters)
        stmts.append(("UPDATE map_entries SET lat_fuzzed=?, lon_fuzzed=? WHERE user_id=?",
                      (nlat, nlon, r["user_id"])))
    stmts.append(("INSERT INTO bot_flags (key, value, updated_by) VALUES ('geo_fuzz_v', '2', 'migration') "
                  "ON CONFLICT(key) DO UPDATE SET value='2', updated_at=datetime('now')", ()))
    await execute_tx(bot, stmts)
    logger.info("🗺️ Standort-Versatz umgestellt: %d Pins", len(rows))
    return len(rows)


async def _delete_rsvps(bot, uid):
    """Alle Teilnahme-Angaben einer Person löschen (z. B. beim Server-Austritt)."""
    await execute_db(bot, "DELETE FROM map_event_rsvp WHERE user_id=?", (str(uid),), commit=True)


async def _event_row(bot, eid):
    rows = await execute_db(bot, "SELECT * FROM map_events WHERE id=?", (int(eid),), fetch=True)
    return rows[0] if rows else None
