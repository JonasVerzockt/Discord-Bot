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
cogs/notifications.py - Benachrichtigungs-Cog für den AAM Discord Bot.

Slash Commands:
  /notification          - Art/Gattung + Region überwachen
  /delete_notifications  - Eigene Benachrichtigungen löschen
  /history               - Benachrichtigungshistorie anzeigen
  /testnotification      - Test-PN senden

Interne Helfer:
  trigger_availability_check()  - Prüft Verfügbarkeit und sendet PN
  ask_for_feedback()            - Fragt nach Reaction-Feedback
  handle_dm_failure()           - Fallback auf Server-Kanal wenn DM blockiert
"""
import asyncio
import json
import logging
from datetime import timedelta
from utils.timez import utc_naive

import discord
from discord.ext import commands, tasks

from utils.db import execute_db, execute_many
from utils.localization import l10n, get_user_lang
from utils.achievements import check_and_grant
from utils.availability import (
    check_availability_for_species,
    species_exists,
    expand_regions,
    load_shop_data,
    format_rating,
    split_availability_messages_mapped,
    available_variants,
)
from utils.currency import ensure_rates, format_price
from utils.embeds import send_embeds, EMBED_COLOR
from utils import species_catalog
from cogs.server_settings import allowed_channel

logger = logging.getLogger(__name__)

# Max. Varianten pro Produkt in der Verfügbarkeits-DM (Rest wird gezählt)
_MAX_VARIANTS_PER_PRODUCT = 8
_MAX_FAILS = 5                          # Fehler in Folge, bis eine Benachrichtigung 'failed' wird
_DM_BLOCKED_PING_EVERY_S = 24 * 3600    # Server-Hinweis bei gesperrten DMs höchstens so oft


class TrackFromAlertView(discord.ui.View):
    """Button unter einer Verfügbarkeits-DM: öffnet die /track_price-Auswahl für
    die gemeldete Art (frische Produktsuche erst beim Klick)."""

    def __init__(self, bot, species: str, owner_id: int, lang: str, timeout: float = 86400):
        super().__init__(timeout=timeout)
        self.bot      = bot
        self.species  = species
        self.owner_id = owner_id
        self.lang     = lang
        for child in self.children:
            if isinstance(child, discord.ui.Button) and child.custom_id == "track_from_alert":
                child.label = l10n.get("pt_alert_track_button", lang)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.owner_id

    @discord.ui.button(label="Track prices", style=discord.ButtonStyle.primary, custom_id="track_from_alert")
    async def track(self, button: discord.ui.Button, interaction: discord.Interaction):
        # Lazy-Import vermeidet Ladereihenfolge-Probleme zwischen den Cogs.
        from utils.price_tracking import _find_products_for_tracking
        from utils.price_tracking_views import ShopSelectView
        await interaction.response.defer()
        shops_data = await _find_products_for_tracking(self.bot, self.species)
        if not shops_data:
            await interaction.followup.send(
                l10n.get("pt_no_products", self.lang, species=self.species)
            )
            return
        view = ShopSelectView(shops_data, self.species, self.bot, self.owner_id, self.lang)
        await interaction.followup.send(l10n.get("pt_select_shop", self.lang), view=view)


_THUMBS, _AGAIN = "\U0001f44d", "\U0001f504"
_FEEDBACK_HOURS = 48


class NotificationsCog(commands.Cog, name="Notifications"):

    def __init__(self, bot: discord.Bot):
        self.bot = bot
        self._feedback_tasks: set = set()       # laufende 👍/🔄-Rückfragen (bis 48 h)
        self._fail_count: dict = {}             # (user, Art, Regionen) → Fehler in Folge
        self._dm_blocked_ping: dict = {}        # (user, Art, Regionen) → letzter Hinweis im Server

    def cog_unload(self):
        self.feedback_expiry_loop.cancel()

    def _spawn_feedback(self, *args) -> None:
        """Rückfrage im Hintergrund: sonst wartet der 5-Minuten-Check bis zu 48 h auf
        eine Reaktion und prüft so lange niemanden sonst."""
        async def run():
            try:
                await self._ask_for_feedback(*args)
            except Exception as e:
                # Ohne Rückfrage bliebe die Benachrichtigung für immer „erledigt“ → weiter aktiv
                logger.warning("⚠️ Rückfrage nach Verfügbarkeits-PN (%s, %s) fehlgeschlagen, bleibt aktiv: %s",
                               args[1], args[2], e)
                try:
                    await execute_db(self.bot, "UPDATE notifications SET status='active', pending_feedback_until=NULL "
                                     "WHERE user_id=? AND species=? AND regions=? "
                                     "AND status IN ('completed','pending_feedback')",
                                     (args[1], args[2], args[3]), commit=True)
                except Exception as e2:
                    logger.error("❌ Benachrichtigung %s/%s nicht reaktiviert: %s", args[1], args[2], e2)
        t = asyncio.get_running_loop().create_task(run())
        self._feedback_tasks.add(t)
        t.add_done_callback(self._feedback_tasks.discard)

    async def _drain_feedback(self) -> None:
        """Wartet auf alle laufenden Rückfragen (Tests, Herunterfahren)."""
        while self._feedback_tasks:
            await asyncio.gather(*list(self._feedback_tasks), return_exceptions=True)

    # ── Öffentliche Helfer (werden auch von tasks.py genutzt) ─────────────────

    async def trigger_availability_check(
        self,
        user_id: str,
        species: str,
        regions: str,
        ch_mode: bool = False,
        excluded_species_list: set | None = None,
    ) -> bool | None:
        """
        Prüft Verfügbarkeit und sendet PN.
        Returns: True=gesendet, False=nicht verfügbar, None=Fehler
        """
        if excluded_species_list is None:
            excluded_species_list = set()
        try:
            row = await execute_db(
                self.bot,
                "SELECT server_id FROM notifications WHERE user_id=? AND species=? AND regions=?",
                (user_id, species, regions),
                fetch=True,
            )
            server_id = row[0]["server_id"] if row and row[0]["server_id"] else None
            lang      = await get_user_lang(self.bot, user_id, server_id)

            if ch_mode:
                ch_rows = await execute_db(self.bot, "SELECT shop_id FROM ch_delivery_shops WHERE approved=1", fetch=True)
                ch_shops    = {str(r["shop_id"]) for r in ch_rows}
                shop_data   = await load_shop_data(self.bot)
                auto_ch     = {sid for sid, sd in shop_data.items() if sd.get("country", "").lower() == "ch"}
                ch_shops   |= auto_ch
                regions_list = ["ch"]
            else:
                regions_list = await expand_regions(self.bot, regions.split(","))

            # ALLE passenden Produkte dieser Art holen (auch ausverkaufte) – nötig,
            # damit das Seen-Pruning weiter unten NUR Produkte dieser Art betrifft
            # und nicht die gesehenen Produkte anderer Benachrichtigungen löscht.
            all_matches = await check_availability_for_species(
                self.bot, species, regions_list,
                user_id=user_id, ch_mode=ch_mode,
                ch_shops=ch_shops if ch_mode else None,
                excluded_species_list=excluded_species_list,
                require_stock=False,
            )
            species_ids = {str(p["id"]) for p in all_matches}
            available   = [p for p in all_matches if p.get("in_stock") and p.get("is_active")]
            if not available:
                return False

            # Bereits gesehene Produkte herausfiltern
            seen_rows = await execute_db(
                self.bot,
                "SELECT product_id FROM user_seen_products WHERE user_id=?",
                (user_id,), fetch=True,
            )
            seen_ids     = {r["product_id"] for r in seen_rows}
            new_products = [p for p in available if str(p["id"]) not in seen_ids]
            if not new_products:
                return False

            try:
                user = await self.bot.fetch_user(int(user_id))
            except Exception as e:
                logger.error(f"❌ User {user_id} nicht abrufbar: {e}")
                return None

            # Nach Bewertung sortieren
            sorted_products = sorted(
                new_products,
                key=lambda p: (p.get("rating") is None, -(p.get("rating") or 0),
                               p.get("shop_name", "").lower()),
            )
            await ensure_rates()
            header  = l10n.get("availability_header", lang, species=species)
            entries = [header]
            for p in sorted_products:
                entry = l10n.get(
                    "availability_entry", lang,
                    species=p["species"], shop=p["shop_name"],
                    price=format_price(p["min_price"], p["max_price"], p["currency_iso"]),
                    product_url=p["antcheck_url"],
                    shop_url=p["shop_url"] or "N/A",
                    rating=format_rating(p.get("rating")),
                )
                vs = available_variants(p)
                if vs:
                    shown = vs[:_MAX_VARIANTS_PER_PRODUCT]
                    vlines = "\n".join(
                        f"• {(v.get('title') or v.get('description') or f'Variante {i}')}: "
                        f"{format_price(v.get('price'), v.get('price'), v.get('currency_iso') or p['currency_iso'])}"
                        for i, v in enumerate(shown, 1)
                    )
                    extra = len(vs) - len(shown)
                    if extra > 0:
                        vlines += "\n" + l10n.get("availability_variants_more", lang, count=extra)
                    entry += "\n" + l10n.get("availability_variants", lang, variants=vlines)
                entries.append(entry)
            chunks, ends = split_availability_messages_mapped(entries, max_length=4000)

            sent, partial = 0, False
            try:
                last_idx = len(chunks) - 1
                for i, chunk in enumerate(chunks):
                    view = (
                        TrackFromAlertView(self.bot, species, int(user_id), lang)
                        if i == last_idx else None
                    )
                    await user.send(
                        embed=discord.Embed(description=chunk, color=EMBED_COLOR), view=view
                    )
                    sent += 1
            except discord.HTTPException as e:
                if sent:
                    # Ein Teil ist angekommen: nur diese Produkte gelten als gesehen, die
                    # Benachrichtigung bleibt aktiv → der Rest kommt beim nächsten Lauf.
                    partial = True
                    logger.warning("⚠️ Verfügbarkeits-DM (%s) nur teilweise gesendet (%d/%d Teile), "
                                   "Rest beim nächsten Lauf: %s", species, sent, len(chunks), e)
                elif isinstance(e, discord.Forbidden):
                    # Hinweis im Server höchstens einmal am Tag, nicht bei jedem 5-Minuten-Lauf
                    key = (str(user_id), species, regions)
                    now = asyncio.get_running_loop().time()
                    if now - self._dm_blocked_ping.get(key, -1e12) >= _DM_BLOCKED_PING_EVERY_S:
                        self._dm_blocked_ping[key] = now
                        await self._handle_dm_failure(user_id, species, regions, lang)
                    return None
                else:
                    logger.error("❌ Verfügbarkeits-DM (%s) fehlgeschlagen: %s", species, e)
                    return None
            self._dm_blocked_ping.pop((str(user_id), species, regions), None)

            # Gesehene Produkte aktualisieren (gebuendelt) – nur tatsächlich zugestellte
            # (entries[0] ist die Überschrift, entries[k + 1] gehört zu sorted_products[k]).
            delivered = [p for k, p in enumerate(sorted_products) if ends[k + 1] < sent]
            if partial and not delivered and sorted_products:
                # Überlanger erster Eintrag über mehrere Teile: als gesehen werten,
                # sonst käme derselbe Anfang alle 5 Minuten erneut.
                delivered = sorted_products[:1]
            await execute_many(
                self.bot,
                "INSERT OR IGNORE INTO user_seen_products (user_id, product_id) VALUES (?, ?)",
                [(user_id, str(p["id"])) for p in delivered],
            )
            # Seen-Pruning NUR innerhalb dieser Art: gesehene Produkte dieser Art,
            # die nicht mehr lagernd sind, entfernen (damit erneut alarmiert wird,
            # wenn sie zurückkommen). Produkte ANDERER Arten bleiben unangetastet –
            # sonst würden sich mehrere Benachrichtigungen gegenseitig „entsehen"
            # und alle 5 Minuten dieselben Produkte melden.
            current_ids = {str(p["id"]) for p in available}
            stale_ids   = (seen_ids & species_ids) - current_ids
            await execute_many(
                self.bot,
                "DELETE FROM user_seen_products WHERE user_id=? AND product_id=?",
                [(user_id, pid) for pid in stale_ids],
            )

            if partial:
                return None
            await execute_db(
                self.bot,
                """UPDATE notifications SET status='completed', notified_at=CURRENT_TIMESTAMP
                   WHERE user_id=? AND species=? AND regions=?""",
                (user_id, species, regions), commit=True,
            )
            self._fail_count.pop((str(user_id), species, regions), None)
            self._spawn_feedback(user, user_id, species, regions, species_ids)
            return True

        except Exception as e:
            # Vorübergehende Fehler (DB gesperrt, Netz) nicht sofort endgültig: erst nach
            # mehreren Fehlschlägen in Folge auf 'failed' setzen.
            key = (str(user_id), species, regions)
            n = self._fail_count[key] = self._fail_count.get(key, 0) + 1
            logger.error(f"❌ trigger_availability_check error ({user_id}, {species}) [{n}/{_MAX_FAILS}]: {e}",
                         exc_info=True)
            if n >= _MAX_FAILS:
                self._fail_count.pop(key, None)
                try:
                    await execute_db(
                        self.bot,
                        "UPDATE notifications SET status='failed' WHERE user_id=? AND species=? AND regions=?",
                        (user_id, species, regions), commit=True,
                    )
                except Exception as e2:
                    logger.error("❌ Benachrichtigung %s/%s nicht als fehlerhaft markiert: %s", user_id, species, e2)
            return None

    async def _handle_dm_failure(self, user_id: str, species: str, regions: str, lang: str):
        """Benachrichtigt User im Server-Kanal wenn DMs blockiert sind."""
        try:
            servers = await execute_db(
                self.bot,
                "SELECT DISTINCT server_id FROM server_user_mappings WHERE user_id=?",
                (user_id,), fetch=True,
            )
            regions_list = [r.strip() for r in regions.split(",")]
            for row in servers:
                server_id  = row["server_id"]
                ch_row     = await execute_db(
                    self.bot,
                    "SELECT channel_id FROM server_settings WHERE server_id=?",
                    (server_id,), fetch=True,
                )
                channel_id = ch_row[0]["channel_id"] if ch_row else None
                channel    = self.bot.get_channel(channel_id) if channel_id else None
                if not channel:
                    guild   = self.bot.get_guild(server_id)
                    channel = guild.system_channel if guild else None
                if channel:
                    try:
                        await channel.send(
                            f"<@{user_id}>, {l10n.get('dm_failed', lang)}\n"
                            f"**Art:** {species}\n**Regionen:** {', '.join(regions_list)}"
                        )
                    except discord.HTTPException:
                        pass
        except Exception as e:
            logger.error(f"❌ handle_dm_failure error: {e}")

    async def _ask_for_feedback(self, user: discord.User, user_id: str, species: str,
                                regions: str, species_ids: set | None = None):
        """Sendet Feedback-Frage nach erfolgreicher Benachrichtigung."""
        species_ids = species_ids or set()
        row = await execute_db(
            self.bot,
            "SELECT server_id FROM notifications WHERE user_id=? AND species=? AND regions=?",
            (user_id, species, regions), fetch=True,
        )
        server_id = row[0]["server_id"] if row and row[0]["server_id"] else None
        lang      = await get_user_lang(self.bot, user_id, server_id)

        question = await user.send(l10n.get("feedback_question", lang))
        await question.add_reaction(_THUMBS)
        await question.add_reaction(_AGAIN)

        pending_until = (utc_naive() + timedelta(hours=_FEEDBACK_HOURS)).strftime("%Y-%m-%d %H:%M:%S")
        await execute_db(
            self.bot,
            """UPDATE notifications SET status='pending_feedback', pending_feedback_until=?
               WHERE user_id=? AND species=? AND regions=? AND status='completed'""",
            (pending_until, user_id, species, regions),
            commit=True,
        )
        # In der DB statt im Speicher: die Reaktion zählt auch nach einem Neustart (Auto-Deploy)
        await execute_db(
            self.bot,
            "INSERT OR REPLACE INTO notification_feedback "
            "(message_id, user_id, species, regions, product_ids, lang, expires_at) VALUES (?,?,?,?,?,?,?)",
            (str(question.id), str(user_id), species, regions, json.dumps(sorted(map(str, species_ids))),
             lang, pending_until),
            commit=True,
        )

    async def _claim_feedback(self, message_id) -> dict | None:
        """Rückfrage genau einmal übernehmen (Reaktion und Ablauf können gleichzeitig kommen)."""
        rows = await execute_db(self.bot, "SELECT * FROM notification_feedback WHERE message_id=?",
                                (str(message_id),), fetch=True)
        if not rows:
            return None
        n = await execute_db(self.bot, "DELETE FROM notification_feedback WHERE message_id=?",
                             (str(message_id),), commit=True)
        return dict(rows[0]) if n else None

    async def _feedback_user(self, user_id: str):
        user = self.bot.get_user(int(user_id))
        return user or await self.bot.fetch_user(int(user_id))

    async def handle_feedback_reaction(self, message_id, reactor_id, emoji: str) -> bool:
        """👍 = Suche erledigt (gesehene Produkte der Art zurücksetzen), 🔄 = weiter benachrichtigen."""
        if emoji not in (_THUMBS, _AGAIN):
            return False
        rows = await execute_db(self.bot, "SELECT user_id FROM notification_feedback WHERE message_id=?",
                                (str(message_id),), fetch=True)
        if not rows or rows[0]["user_id"] != str(reactor_id):
            return False                                     # fremde Nachricht oder fremde Person
        fb = await self._claim_feedback(message_id)
        if not fb:
            return False
        uid, species, regions, lang = fb["user_id"], fb["species"], fb["regions"], fb["lang"] or "en"
        if emoji == _THUMBS:
            await execute_many(
                self.bot, "DELETE FROM user_seen_products WHERE user_id=? AND product_id=?",
                [(uid, pid) for pid in json.loads(fb["product_ids"] or "[]")],
            )
            await execute_db(
                self.bot,
                """UPDATE notifications SET status='completed', pending_feedback_until=NULL
                   WHERE user_id=? AND species=? AND regions=?""",
                (uid, species, regions), commit=True,
            )
            key = "feedback_positive_ack"
        else:
            await execute_db(
                self.bot,
                """UPDATE notifications SET status='active', pending_feedback_until=NULL
                   WHERE user_id=? AND species=? AND regions=?""",
                (uid, species, regions), commit=True,
            )
            key = "feedback_continue_ack"
        try:
            user = await self._feedback_user(uid)
            await user.send(l10n.get(key, lang))
            if emoji == _THUMBS:
                try:
                    await check_and_grant(self.bot, user, lang)
                except Exception as e:
                    logger.warning("⚠️ Erfolge nach 👍 nicht geprüft (%s): %s", uid, e)
        except Exception as e:
            logger.warning("⚠️ Bestätigung der Rückfrage an %s nicht zugestellt: %s", uid, e)
        return True

    async def expire_feedback(self) -> int:
        """Rückfragen ohne Antwort nach 48 h ablaufen lassen. Auch Altfälle von vor dem Update
        (Status „pending_feedback“ ohne gespeicherte Rückfrage) laufen hier aus."""
        now = utc_naive().strftime("%Y-%m-%d %H:%M:%S")
        due = await execute_db(self.bot, "SELECT message_id FROM notification_feedback WHERE expires_at <= ?",
                               (now,), fetch=True) or []
        items = []
        for r in due:
            fb = await self._claim_feedback(r["message_id"])
            if fb:
                items.append((fb["user_id"], fb["species"], fb["regions"], fb["lang"]))
        legacy = await execute_db(
            self.bot,
            "SELECT n.user_id, n.species, n.regions FROM notifications n WHERE n.status='pending_feedback' "
            "AND (n.pending_feedback_until IS NULL OR n.pending_feedback_until <= ?) AND NOT EXISTS "
            "(SELECT 1 FROM notification_feedback f WHERE f.user_id=n.user_id AND f.species=n.species "
            "AND f.regions=n.regions)", (now,), fetch=True) or []
        items += [(r["user_id"], r["species"], r["regions"], None) for r in legacy]
        n = 0
        for uid, species, regions, lang in items:
            changed = await execute_db(
                self.bot,
                """UPDATE notifications SET status='expired', pending_feedback_until=NULL
                   WHERE user_id=? AND species=? AND regions=? AND status='pending_feedback'""",
                (uid, species, regions), commit=True,
            )
            if not changed:
                continue                                     # im Board schon zurückgesetzt o. Ä.
            n += 1
            try:
                lang = lang or await get_user_lang(self.bot, uid, None)
                user = await self._feedback_user(uid)
                await user.send(l10n.get("feedback_timeout", lang, species=species, regions=regions))
            except Exception as e:
                logger.info("Ablauf-Hinweis der Rückfrage an %s nicht zugestellt: %s", uid, e)
        return n

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload):
        if payload.guild_id is not None:
            return                                           # Rückfragen gibt es nur per PN
        me = getattr(self.bot, "user", None)
        if me is not None and payload.user_id == me.id:
            return
        try:
            await self.handle_feedback_reaction(payload.message_id, payload.user_id, str(payload.emoji))
        except Exception as e:
            logger.error("❌ Reaktion auf Rückfrage %s nicht verarbeitet: %s", payload.message_id, e, exc_info=True)

    @tasks.loop(minutes=30)
    async def feedback_expiry_loop(self):
        try:
            n = await self.expire_feedback()
            if n:
                logger.info("⏳ %d Rückfrage(n) ohne Antwort abgelaufen", n)
        except Exception as e:
            logger.error("❌ Ablauf der Rückfragen fehlgeschlagen: %s", e, exc_info=True)

    @feedback_expiry_loop.before_loop
    async def _before_expiry(self):
        await self.bot.wait_until_ready()

    # ── Slash Commands ────────────────────────────────────────────────────────

    @discord.slash_command(name="notification", description="Set up availability notification for an ant species or genus", description_localizations={"de": "Verfügbarkeitsbenachrichtigung für eine Ameisenart oder Gattung einrichten"})
    @allowed_channel()
    async def notification(
        self,
        ctx: discord.ApplicationContext,
        species: discord.Option(str, "Specific species (e.g. Messor barbarus)", description_localizations={"de": 'Bestimmte Art (z.B. Messor barbarus)', "en-US": 'Specific species (e.g. Messor barbarus)'}, required=False, default=None),
        genus: discord.Option(str, "Genus (e.g. Messor) - notifies for ALL species in this genus", description_localizations={"de": 'Gattung (z.B. Messor) - benachrichtigt für ALLE Arten dieser Gattung', "en-US": 'Genus (e.g. Messor) - notifies for ALL species in this genus'}, required=False, default=None),
        exclude_species: discord.Option(str, "Comma-separated species to exclude (genus only)", description_localizations={"de": 'Kommagetrennte Arten zum Ausschließen (nur bei Gattung)', "en-US": 'Comma-separated species to exclude (genus only)'}, required=False, default=None),
        regions: discord.Option(str, "Regions comma-separated (e.g. de,at,eu)", description_localizations={"de": 'Regionen kommagetrennt (z.B. de,at,eu)', "en-US": 'Regions comma-separated (e.g. de,at,eu)'}, required=False, default=None),
        swiss_only: discord.Option(bool, "Only shops delivering to Switzerland", description_localizations={"de": 'Nur Shops, die in die Schweiz liefern', "en-US": 'Only shops delivering to Switzerland'}, default=False),
        force: discord.Option(bool, "Force notification even if already active", description_localizations={"de": 'Benachrichtigung erzwingen, auch wenn bereits aktiv', "en-US": 'Force notification even if already active'}, default=False),
    ):
        server_id = ctx.guild_id
        lang      = await get_user_lang(self.bot, ctx.author.id, server_id)

        if species and genus:
            await ctx.respond(l10n.get("notification_error_both_genus_species", lang))
            return
        if not species and not genus:
            await ctx.respond(l10n.get("notification_error_neither_genus_species", lang))
            return
        if species and " " not in species:
            await ctx.respond(l10n.get("notification_error_species_format", lang, species=species))
            return

        # Namensprüfung gegen die Artenliste (außer bei force): bei Synonym/
        # Tippfehler/unbekannt Hinweis + korrekte Schreibweise, dann abbrechen.
        if not force:
            _msg = species_catalog.validation_message(
                species_catalog.check(species or genus), lang
            )
            if _msg:
                await ctx.respond(_msg, ephemeral=True)
                return

        search_term = species or genus
        # Auf den akzeptierten (AntCat-)Namen normalisieren, damit Synonyme
        # vereinheitlicht werden und der Verfügbarkeits-Check konsistent greift.
        _canon = species_catalog.canonical(search_term)
        if _canon:
            search_term = _canon
        excluded_str = exclude_species.strip().lower() if (genus and exclude_species) else None

        # Regionen validieren
        shop_data = await load_shop_data(self.bot)
        if swiss_only:
            # CH-Filterung (manuelle ch_delivery_shops + Auto-Erkennung) erfolgt in
            # trigger_availability_check selbst – hier nur die Region festlegen.
            valid_regions = ["ch"]
        else:
            if not regions:
                avail = sorted({sd.get("country", "").lower() for sd in shop_data.values() if sd.get("country")})
                await ctx.respond(l10n.get("notification_error_no_region", lang, regions=", ".join(avail)))
                return
            expanded = await expand_regions(self.bot, [r.strip().lower() for r in regions.split(",")])
            avail_countries = {sd.get("country", "").lower() for sd in shop_data.values() if sd.get("country")}
            valid_regions = [r for r in expanded if r in avail_countries]
            if not valid_regions:
                await ctx.respond(l10n.get("invalid_regions", lang, regions=", ".join(sorted(avail_countries))))
                return

        # Art-Existenz prüfen
        term_exists = await species_exists(self.bot, search_term)
        if not term_exists and not force:
            await ctx.respond(l10n.get("species_or_genus_not_found", lang, term=search_term))
            return

        regions_str  = ",".join(valid_regions)
        user_id_str  = str(ctx.author.id)

        existing = await execute_db(
            self.bot,
            "SELECT 1 FROM notifications WHERE user_id=? AND species=? AND regions=?",
            (user_id_str, search_term, regions_str), fetch=True,
        )
        already_active = bool(existing)

        await execute_db(
            self.bot,
            """INSERT INTO notifications (user_id, species, regions, status, excluded_species, server_id)
               VALUES (?, ?, ?, 'active', ?, ?)
               ON CONFLICT(user_id, species, regions)
               DO UPDATE SET created_at=CURRENT_TIMESTAMP, status='active',
                   excluded_species=excluded.excluded_species, server_id=excluded.server_id""",
            (user_id_str, search_term, regions_str, excluded_str, server_id),
            commit=True,
        )
        if server_id:
            await execute_db(
                self.bot,
                "INSERT OR IGNORE INTO server_user_mappings (user_id, server_id) VALUES (?, ?)",
                (user_id_str, server_id), commit=True,
            )

        if already_active:
            await ctx.respond(l10n.get("notification_already_active", lang,
                                       species=search_term, regions=regions_str))
        else:
            key    = "notification_set_with_exclude" if excluded_str else "notification_set"
            params = {"species": search_term, "regions": regions_str}
            if excluded_str:
                params["excluded"] = excluded_str
            await ctx.respond(l10n.get(key, lang, **params))
        await ctx.followup.send(l10n.get("checking_availability", lang, species=search_term))

        excluded_set = {s.strip().lower() for s in excluded_str.split(",")} if excluded_str else set()
        result = await self.trigger_availability_check(
            user_id_str, search_term, regions_str,
            ch_mode=swiss_only, excluded_species_list=excluded_set,
        )
        if result is True:
            await ctx.followup.send(l10n.get("availability_check_success", lang, species=search_term))
        elif result is False:
            await ctx.followup.send(l10n.get("availability_check_not_found", lang, species=search_term))
        else:
            await ctx.followup.send(l10n.get("availability_check_error", lang, species=search_term))

    @discord.slash_command(name="delete_notifications", description="Delete your notifications by ID", description_localizations={"de": "Eigene Benachrichtigungen per ID löschen"})
    @allowed_channel()
    async def delete_notifications(
        self,
        ctx: discord.ApplicationContext,
        ids: discord.Option(str, "Comma-separated notification IDs", description_localizations={"de": 'Kommagetrennte Benachrichtigungs-IDs', "en-US": 'Comma-separated notification IDs'}, required=True),
    ):
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        try:
            id_list = [int(x.strip()) for x in ids.split(",")]
        except ValueError:
            await ctx.respond(l10n.get("invalid_ids", lang))
            return

        deleted = []
        for nid in id_list:
            rc = await execute_db(
                self.bot,
                "DELETE FROM notifications WHERE id=? AND user_id=?",
                (nid, str(ctx.author.id)), commit=True,
            )
            if rc:
                deleted.append(str(nid))
                await execute_db(
                    self.bot,
                    "UPDATE global_stats SET value=value+1 WHERE key='deleted_total'",
                    commit=True,
                )
                await execute_db(
                    self.bot,
                    "INSERT OR IGNORE INTO global_stats (key, value) VALUES ('deleted_total', 1)",
                    commit=True,
                )
        if deleted:
            await ctx.respond(l10n.get("deleted_success", lang, ids=", ".join(deleted)), ephemeral=True)
        else:
            await ctx.respond(l10n.get("delete_error", lang))

    @discord.slash_command(name="history", description="Show your notification history", description_localizations={"de": "Eigene Benachrichtigungshistorie anzeigen"})
    @allowed_channel()
    async def history(self, ctx: discord.ApplicationContext):
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        rows = await execute_db(
            self.bot,
            """SELECT id, species, regions, status, created_at, notified_at
               FROM notifications WHERE user_id=? ORDER BY created_at DESC LIMIT 20""",
            (str(ctx.author.id),), fetch=True,
        )
        if not rows:
            await ctx.respond(l10n.get("history_no_entries", lang), ephemeral=True)
            return

        buckets: dict[str, list[str]] = {
            "completed": [], "expired": [], "active": [], "other": []
        }
        for r in rows:
            status = r["status"]
            if r["notified_at"]:
                entry = l10n.get("history_entry_completed", lang,
                                  species=r["species"], regions=r["regions"],
                                  created=r["created_at"], notified=r["notified_at"], id=r["id"])
            else:
                entry = l10n.get("history_entry", lang,
                                  species=r["species"], regions=r["regions"],
                                  created=r["created_at"], id=r["id"])
            bucket = status if status in buckets else "other"
            buckets[bucket].append(entry)

        lines = [l10n.get("history_header", lang)]
        for bucket, key in [
            ("completed", "history_completed"), ("expired", "history_expired"),
            ("active", "history_active"), ("other", "history_other"),
        ]:
            if buckets[bucket]:
                lines.append(l10n.get(key, lang))
                lines.extend(f"  {e}" for e in buckets[bucket])
        await send_embeds(ctx, "\n".join(lines), ephemeral=True)

        # ── Preis-Tracking Zusammenfassung ────────────────────────────────────
        try:
            pt_rows = await execute_db(
                self.bot,
                """SELECT COUNT(*) AS total,
                          COUNT(DISTINCT shop_name) AS shops,
                          GROUP_CONCAT(DISTINCT shop_name) AS shop_names,
                          MIN(added_at) AS oldest
                   FROM user_price_tracking WHERE user_id=?""",
                (str(ctx.author.id),), fetch=True,
            )
            sw_rows = await execute_db(
                self.bot,
                "SELECT species, created_at FROM user_species_watch WHERE user_id=? ORDER BY species",
                (str(ctx.author.id),), fetch=True,
            )
            pt = pt_rows[0] if pt_rows else None
            has_pt = pt and (pt["total"] or 0) > 0
            has_sw = bool(sw_rows)

            if has_pt or has_sw:
                embed = discord.Embed(
                    title=l10n.get("history_pt_title", lang),
                    color=EMBED_COLOR,
                )
                if has_pt:
                    embed.add_field(
                        name=l10n.get("history_pt_products_header", lang),
                        value=l10n.get(
                            "history_pt_products_value", lang,
                            total=pt["total"],
                            shops=pt["shops"],
                            shop_names=pt["shop_names"] or "–",
                            oldest=(pt["oldest"] or "")[:10],
                        ),
                        inline=False,
                    )
                if has_sw:
                    watch_lines = "\n".join(
                        l10n.get("history_pt_watch_entry", lang,
                                 species=r["species"],
                                 date=(r["created_at"] or "")[:10])
                        for r in sw_rows
                    )
                    embed.add_field(
                        name=l10n.get("history_pt_watches_header", lang, count=len(sw_rows)),
                        value=watch_lines or "–",
                        inline=False,
                    )
                await ctx.followup.send(embed=embed, ephemeral=True)
        except Exception as e:
            logger.error(f"❌ history pt followup error: {e}")

    @discord.slash_command(name="testnotification", description="Send a test DM to yourself", description_localizations={"de": "Test-PN an dich selbst senden"})
    @allowed_channel()
    async def testnotification(self, ctx: discord.ApplicationContext):
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        try:
            await ctx.author.send(l10n.get("testnotification_dm", lang))
            await ctx.respond(l10n.get("testnotification_success", lang), ephemeral=True)
        except discord.Forbidden:
            await ctx.respond(l10n.get("testnotification_forbidden", lang), ephemeral=True)


def setup(bot: discord.Bot):
    cog = NotificationsCog(bot)
    bot.add_cog(cog)
    cog.feedback_expiry_loop.start()        # hier statt in __init__: Tests bauen den Cog ohne laufenden Bot
