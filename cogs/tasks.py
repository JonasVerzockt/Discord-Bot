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
cogs/tasks.py – Automatisierte Hintergrundaufgaben.

Alle Intervall-Timer sind an der UHR ausgerichtet (nicht an der zufälligen Bot-
Startzeit): via ``align_delay_seconds`` im jeweiligen ``before_loop`` starten sie am
nächsten Rasterpunkt (:00 der Stunde bzw. :00/:05/:10 … bei Minuten-Loops).

Zeitplan:
  • Verfügbarkeitsprüfung    alle 5 Minuten (:00/:05/:10 …)
  • Daten-Pipeline           stündlich um :05 (Shop-Reload → Preis → Arten, sequenziell)
  • Shop-Ratings-Sync        alle 48 Stunden (von Google Sheets)
  • Abgelaufene Benachricht. täglich (nach 1 Jahr → 'expired')
  • DB-Optimierung           wöchentlich
  • Bot-Status               alle 2 Minuten (Uptime / Server-Anzahl)
"""
import asyncio
import logging
import random
from datetime import date, datetime, timedelta, time as dtime
from utils.timez import utc_naive

import discord
from discord.ext import commands, tasks

from config import VERSION
from utils.db import execute_db, execute_many
from utils.availability import load_shop_data
from utils.timez import now_berlin, BERLIN, align_delay_seconds

logger = logging.getLogger(__name__)

# Daten-Pipeline läuft stündlich, aber auf die UHR ausgerichtet: jede volle Stunde
# um :05 (kurz nach dem Grabber-Cron um :00), damit sie auf frischen Shop-Daten läuft
# – statt 'Bot-Startzeit + N h' zu driften. 24 feste Uhrzeiten = stündlicher Trigger.
_PIPELINE_TIMES = [dtime(hour=h, minute=5, tzinfo=BERLIN) for h in range(24)]
# Datenbank-Backup täglich nachts (ruhige Zeit, nach dem Grabber-Lauf um :00).
_BACKUP_TIME = dtime(hour=3, minute=30, tzinfo=BERLIN)


def optimize_due(today, last_d) -> bool:
    """DB-Wartung fällig? Sonntags immer; sonst nur, wenn seit dem letzten Sonntag noch kein
    Lauf war (Bot war sonntags aus → am nächsten Tag nachholen, auch nach mehreren Ausfällen)."""
    if today.weekday() == 6 or last_d is None:
        return True
    last_sunday = today - timedelta(days=(today.weekday() + 1) % 7)
    return last_d < last_sunday


class TasksCog(commands.Cog, name="Tasks"):

    def __init__(self, bot: discord.Bot):
        self.bot       = bot
        self._quote_deck: list = []   # gemischtes Deck für zufällige Status-Reihenfolge
        self.pipeline_last: dict | None = None   # letzter Daten-Pipeline-Lauf (fürs Dashboard)
        # Tasks starten
        self.check_availability.start()
        self.reload_shops_task.start()
        self.sync_shop_ratings.start()
        self.expire_old_notifications.start()
        self.optimize_db.start()
        self.update_bot_status.start()
        self.backup_databases.start()
        self.retention_cleanup.start()

    def cog_unload(self):
        self.check_availability.cancel()
        self.reload_shops_task.cancel()
        self.sync_shop_ratings.cancel()
        self.expire_old_notifications.cancel()
        self.optimize_db.cancel()
        self.update_bot_status.cancel()
        self.backup_databases.cancel()
        self.retention_cleanup.cancel()

    # ── Verfügbarkeitsprüfung alle 5 Minuten ──────────────────────────────────
    @tasks.loop(minutes=5)
    async def check_availability(self):
        try:
            rows = await execute_db(
                self.bot,
                "SELECT user_id, species, regions, excluded_species FROM notifications WHERE status='active'",
                fetch=True,
            )
            if not rows:
                return

            notifications_cog = self.bot.cogs.get("Notifications")
            if not notifications_cog:
                logger.warning("⚠️ NotificationsCog nicht geladen – Verfügbarkeitsprüfung übersprungen")
                return

            from utils.account import is_quiet
            for row in rows:
                if is_quiet(row["user_id"]):
                    continue        # persönliche Ruhezeit: nach dem Ende beim nächsten Lauf
                try:
                    excluded = set()
                    if row["excluded_species"]:
                        excluded = {s.strip().lower() for s in row["excluded_species"].split(",")}
                    await notifications_cog.trigger_availability_check(
                        row["user_id"], row["species"], row["regions"],
                        ch_mode=(row["regions"] == "ch"),     # /notification swiss_only speichert „ch“
                        excluded_species_list=excluded,
                    )
                except Exception as e:
                    logger.error(f"❌ Verfügbarkeitsprüfung fehlgeschlagen ({row['user_id']}, {row['species']}): {e}")
        except Exception as e:
            logger.error(f"❌ check_availability task error: {e}", exc_info=True)

    @check_availability.before_loop
    async def before_check_availability(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(align_delay_seconds(5 * 60))   # an :00/:05/:10 … ausrichten

    # ── Daten-Pipeline stündlich (:05, uhr-ausgerichtet): Reload → Preis → Arten ─
    @tasks.loop(time=_PIPELINE_TIMES)
    async def reload_shops_task(self):
        """Stündliche Daten-Pipeline. Statt drei driftender Einzel-Timer laufen die
        voneinander abhängigen Schritte hier NACHEINANDER auf frischen Daten:
          1) Shop-Cache neu laden (+ Community-Warnungen synchronisieren)
          2) Preis-Tracking: Einzelprodukte prüfen
          3) Preis-Tracking: Arten-Beobachtungen prüfen
        Jeder Schritt ist gekapselt (ein Fehler blockiert die folgenden nicht).
        Ergebnis je Schritt landet in ``self.pipeline_last`` fürs Status-Dashboard."""
        try:
            steps: list[tuple[str, bool]] = []

            # Schritt 1: Shop-Reload
            ok = True
            try:
                shop_data = await load_shop_data(self.bot)
                rows = [
                    (sid, sd.get("name"), sd.get("country"), sd.get("url"))
                    for sid, sd in shop_data.items()
                    if sid != "_meta" and isinstance(sd, dict)
                ]
                await execute_many(
                    self.bot,
                    """INSERT INTO shops (id, name, country, url)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET
                           name=excluded.name,
                           country=excluded.country,
                           url=excluded.url""",
                    rows,
                )
                logger.info(f"🏪 Shop-Daten neu geladen: {len(rows)} Shops")
            except Exception as e:
                ok = False
                logger.error(f"❌ Pipeline/Shop-Reload error: {e}", exc_info=True)
            steps.append(("Shop-Reload", ok))

            # Community-Warnungen aus dem Sheet (eigener Schritt, damit ein Fehler sichtbar ist)
            try:
                from utils.sheet import sync_warnings_from_sheet
                ok = (await sync_warnings_from_sheet(self.bot)) != -1
            except Exception as e:
                ok = False
                logger.error(f"❌ sync_warnings error: {e}", exc_info=True)
            steps.append(("Warnungen", ok))

            # Schritt 2 + 3: abhängige Prüfungen im PriceTracking-Cog (sequenziell)
            pt = self.bot.cogs.get("PriceTracking")
            for label, method in (("Preis-Tracking (Produkte)", "check_price_changes"),
                                  ("Preis-Tracking (Arten)", "check_species_watches")):
                ok = True
                fn = getattr(pt, method, None) if pt else None
                if fn is None:
                    ok = False
                    logger.warning("⚠️ Pipeline: %s nicht verfügbar (PriceTracking-Cog nicht geladen?)", method)
                else:
                    try:
                        await fn()
                    except Exception as e:
                        ok = False
                        logger.error("❌ Pipeline-Schritt %s: %s", method, e, exc_info=True)
                steps.append((label, ok))

            # Schritt 4: Saison-Statistik (Lagerstand je Art, für die Saison-Verfügbarkeit)
            ok = True
            try:
                from utils import season
                n = await season.record(self.bot)
                logger.info(f"📅 Saison-Statistik: {n} Arten lagernd erfasst")
            except Exception as e:
                ok = False
                logger.error(f"❌ Saison-Statistik: {e}", exc_info=True)
            steps.append(("Saison-Statistik", ok))

            self.pipeline_last = {"at": now_berlin("%H:%M:%S"), "steps": steps}
        except Exception:
            logger.error("❌ Schleife TasksCog.reload_shops_task fehlgeschlagen – nächster Lauf folgt", exc_info=True)

    @reload_shops_task.before_loop
    async def before_reload_shops(self):
        await self.bot.wait_until_ready()

    # ── Shop-Ratings aus Google Sheet alle 48 Stunden ─────────────────────────
    @tasks.loop(hours=48)
    async def sync_shop_ratings(self):
        try:
            from utils.sheet import sync_ratings_from_sheet
            updated = await sync_ratings_from_sheet(self.bot)
            logger.info(f"📊 Shop-Ratings synchronisiert: {updated} Shops aktualisiert")
        except Exception as e:
            logger.error(f"❌ sync_shop_ratings error: {e}", exc_info=True)

    @sync_shop_ratings.before_loop
    async def before_sync_shop_ratings(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(align_delay_seconds(3600))   # Start auf die nächste volle Stunde


    # ── Abgelaufene Benachrichtigungen täglich markieren ──────────────────────
    @tasks.loop(hours=24)
    async def expire_old_notifications(self):
        try:
            cutoff = (utc_naive() - timedelta(days=365)).strftime("%Y-%m-%d %H:%M:%S")
            rows   = await execute_db(
                self.bot,
                """SELECT user_id, species, regions, server_id FROM notifications
                   WHERE status='active' AND created_at < ?""",
                (cutoff,), fetch=True,
            )
            sent = 0
            for row in rows:
                await execute_db(
                    self.bot,
                    "UPDATE notifications SET status='expired' WHERE user_id=? AND species=? AND regions=?",
                    (row["user_id"], row["species"], row["regions"]), commit=True,
                )
                # User per DM benachrichtigen
                try:
                    user = await self.bot.fetch_user(int(row["user_id"]))
                    from utils.localization import get_user_lang, l10n
                    lang = await get_user_lang(self.bot, row["user_id"], row["server_id"])
                    await user.send(l10n.get(
                        "notification_expired_dm", lang,
                        species=row["species"], regions=row["regions"],
                    ))
                    sent += 1
                except discord.Forbidden:
                    logger.info("🔔 Ablauf-PN an %s: DMs gesperrt", row["user_id"])
                except Exception as e:
                    logger.warning("🔔 Ablauf-PN an %s (%s) fehlgeschlagen: %s",
                                   row["user_id"], row["species"], e)
            if rows:
                logger.info(f"🔔 {len(rows)} Benachrichtigungen als abgelaufen markiert, {sent} PN zugestellt")
        except Exception as e:
            logger.error(f"❌ expire_old_notifications error: {e}", exc_info=True)

    @expire_old_notifications.before_loop
    async def before_expire(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(align_delay_seconds(3600))   # Start auf die nächste volle Stunde

    # ── Datenbank-Backup täglich 03:30 (utils/backup.py) ──────────────────────
    @tasks.loop(time=_BACKUP_TIME)
    async def backup_databases(self):
        """Sichert alle SQLite-DBs (max. 7 Tage, nur wenn danach ≥ 2 GB frei bleiben)."""
        try:
            from utils import backup
            try:
                await self.bot.loop.run_in_executor(None, backup.run_backup)
            except Exception as e:
                logger.error(f"❌ backup_databases error: {e}")
        except Exception:
            logger.error("❌ Schleife TasksCog.backup_databases fehlgeschlagen – nächster Lauf folgt", exc_info=True)

    @backup_databases.before_loop
    async def before_backup(self):
        await self.bot.wait_until_ready()

    # ── Aufbewahrungsfristen täglich 04:17 (utils/retention.py) ───────────────
    @tasks.loop(time=dtime(hour=4, minute=17, tzinfo=BERLIN))
    async def retention_cleanup(self):
        try:
            from utils.retention import run_retention
            await run_retention(self.bot)
        except Exception:
            logger.error("❌ Schleife TasksCog.retention_cleanup fehlgeschlagen – nächster Lauf folgt", exc_info=True)

    @retention_cleanup.before_loop
    async def before_retention(self):
        await self.bot.wait_until_ready()

    # ── DB-Optimierung wöchentlich (Sonntag 04:41; verpasst → am nächsten Tag nachholen) ─────
    @tasks.loop(time=dtime(hour=4, minute=41, tzinfo=BERLIN))
    async def optimize_db(self):
        today = datetime.now(BERLIN).date()
        try:
            # Sonntags – oder nachholen, wenn seit dem letzten Sonntag noch kein Lauf war.
            last = await execute_db(self.bot, "SELECT value FROM bot_flags WHERE key='db_optimize_last'", fetch=True)
            last_d = date.fromisoformat(last[0]["value"]) if last else None
        except Exception as e:
            logger.warning("🗄️ DB-Wartung: letztes Datum nicht lesbar (%s)", e)
            last_d = None
        if not optimize_due(today, last_d):
            return
        if today.weekday() != 6:
            logger.info("🗄️ DB-Wartung nachgeholt (letzte: %s)", last_d or "unbekannt")
        try:
            # VACUUM sperrt alle Schreiber für die ganze Dauer → nur, wenn sich das lohnt
            pc = await execute_db(self.bot, "PRAGMA page_count", fetch=True)
            fl = await execute_db(self.bot, "PRAGMA freelist_count", fetch=True)
            pages, free = (pc[0][0] if pc else 0), (fl[0][0] if fl else 0)
            if pages and free / pages > 0.20:
                try:
                    await execute_db(self.bot, "VACUUM", commit=True)
                    logger.info("🗄️ DB VACUUM (%.0f %% frei) abgeschlossen", 100 * free / pages)
                except Exception as e:      # z. B. „database is locked“ → nächste Woche erneut
                    logger.warning("🗄️ DB VACUUM übersprungen (%s) – nächster Versuch nächsten Sonntag", e)
            else:
                logger.info("🗄️ DB VACUUM nicht nötig (%.0f %% frei)", 100 * free / pages if pages else 0)
            await execute_db(self.bot, "ANALYZE", commit=True)
            logger.info("🗄️ DB ANALYZE abgeschlossen")   # PRAGMA optimize danach wäre wirkungslos
            await execute_db(self.bot, "INSERT INTO bot_flags (key, value, updated_by) VALUES ('db_optimize_last', ?, 'optimize_db') "
                                       "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=datetime('now')", (today.isoformat(),),
                             commit=True)
        except Exception as e:
            logger.error(f"❌ optimize_db error: {e}", exc_info=True)

    @optimize_db.before_loop
    async def before_optimize(self):
        await self.bot.wait_until_ready()

    # ── Bot-Status alle 2 Minuten mit rotierenden Ameisen-Sprüchen ──────────
    _ANT_QUOTES = [
        "👑 Die Königin hat immer recht.",
        "🥚 Heute Larve, morgen Arbeiterin.",
        "💪 42 mg – und trotzdem unaufhaltbar.",
        "⛏️ Wir graben. Immer. Überall.",
        "🍄 Der Pilz ist kein Haustier. Oder doch?",
        "📡 Kein Feromonsignal, kein Frieden.",
        "⏳ Camponotus wartet auf niemanden.",
        "🚨 Ausbruchsversuch Nr. 47 läuft.",
        "😤 Messor barbarus hätte das nicht passiert.",
        "⚔️ Gaster hoch – Angriff!",
        "🦕 Formicidae since 130 Mio. v. Chr.",
        "✈️ Wer braucht schon Flügel?",
        "🚧 Tunnel Nummer 3 ist fast fertig.",
        "🍯 Der Honig gehört uns. Allen.",
        "👋 Lasius niger grüßt von nebenan.",
        "😴 Winterruhe? Kenne ich nicht.",
        "📦 Lieferung angekommen – Königin enttäuscht.",
        "🌍 Wir waren zuerst da.",
        "🔬 Keine Ahnung was die Larve gerade macht.",
        "💀 Gegen Ameisen hilft kein Silikon.",
        # ── Faktisch korrekte Ameisen-Fakten (belegt) ──
        "🐜 Auf der Erde leben rund 20 Billiarden Ameisen – etwa 2,5 Mio. pro Mensch.",
        "⚖️ Alle Ameisen zusammen wiegen mehr als alle wilden Vögel und Säugetiere zusammen.",
        "⚡ Die Fallkiefer-Ameise schnappt mit bis zu 64 m/s zu – schnellster Beutefang im Tierreich.",
        "👑 Eine Lasius-niger-Königin kann fast 30 Jahre alt werden – Rekord unter Staateninsekten.",
        "🍄 Blattschneiderameisen fressen Blätter nicht – sie züchten damit einen Pilz als Nahrung.",
        "🔬 Über 13.000 Ameisenarten sind bislang wissenschaftlich beschrieben.",
        "👂 Ameisen haben keine Ohren – sie nehmen Vibrationen über die Beine wahr.",
        "📡 Ameisen verständigen sich vor allem über Pheromone (Duftspuren).",
        "🦕 Ameisen gibt es seit über 100 Millionen Jahren – schon zur Dinosaurierzeit.",
        "♀️ Fast alle Tiere im Staat sind Weibchen; Männchen leben nur kurz für den Schwarmflug.",
        "🐛 Ameisen durchlaufen eine vollständige Verwandlung: Ei → Larve → Puppe → fertige Ameise.",
        "🤝 Viele Ameisen 'melken' Blattläuse für deren zuckrigen Honigtau.",
        "🌡️ Heimische Arten halten Winterruhe und stellen dabei die Brutpflege ein.",
        "🪖 Manche Arten haben spezialisierte Soldatinnen mit riesigen Köpfen zur Verteidigung.",
    ]
    @tasks.loop(minutes=2)
    async def update_bot_status(self):
        try:
            if not self._quote_deck:
                self._quote_deck = list(self._ANT_QUOTES)
                random.shuffle(self._quote_deck)
            quote = self._quote_deck.pop()
            await self.bot.change_presence(
                activity=discord.Activity(
                    type=discord.ActivityType.watching,
                    name=f"v{VERSION} · {quote}",
                )
            )
        except Exception as e:
            logger.warning(f"⚠️ update_bot_status error: {e}")

    @update_bot_status.before_loop
    async def before_status(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(align_delay_seconds(2 * 60))   # an :00/:02/:04 … ausrichten


def setup(bot: discord.Bot):
    bot.add_cog(TasksCog(bot))
