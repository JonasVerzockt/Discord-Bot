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
cogs/shop_admin.py – Shop-Verwaltungsbefehle als discord.py Cog.

Slash Commands (Admin/Mod):
  /reloadshops          – shops_data.json neu laden und in DB schreiben
  /grab_now             – Grabber (AntCheck-Abruf) sofort ausführen, danach neu laden
  /shopmapping add      – Externen Shopnamen → interne Shop-ID mappen
  /shopmapping show     – Alle Mappings anzeigen
  /shopmapping remove   – Mapping löschen
  /ch_delivery add      – Shop zur CH-Lieferliste hinzufügen
  /ch_delivery remove   – Shop von CH-Lieferliste entfernen
  /ch_delivery list     – CH-Lieferliste anzeigen
"""
import logging
from utils.timez import utc_naive

import discord
from discord.ext import commands
from rapidfuzz import process

from utils.db import execute_db
from utils.localization import l10n, get_user_lang
from utils.availability import load_shop_data, is_merch_product
from utils.embeds import send_embeds, ADMIN_COLOR
from utils.timez import berlin_from_utc_naive
from utils.grabber_run import run_grabber, format_data_status, GRABBER_TIMEOUT
from cogs.server_settings import admin_or_manage_messages, allowed_channel

from config import MOD_LOG_CHANNEL_ID

logger = logging.getLogger(__name__)



def _is_mod(ctx) -> bool:
    perms = getattr(ctx.author, "guild_permissions", None)
    return bool(ctx.guild and perms and (perms.administrator or perms.manage_messages))

class ShopAdminCog(commands.Cog, name="ShopAdmin"):

    def __init__(self, bot: discord.Bot):
        self.bot = bot

    async def _sync_shops_to_db(self) -> int:
        """shops_data.json einlesen und Shops in die DB übernehmen (Name/Land/URL;
        average_rating und url_override bleiben unangetastet). Gibt die Shop-Anzahl zurück."""
        shop_data = await load_shop_data(self.bot)
        for sid, sd in shop_data.items():
            await execute_db(
                self.bot,
                """INSERT INTO shops (id, name, country, url)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                       name=excluded.name,
                       country=excluded.country,
                       url=excluded.url""",
                (sid, sd.get("name"), sd.get("country"), sd.get("url")),
                commit=True,
            )
        return len(shop_data)

    # ── /reloadshops ──────────────────────────────────────────────────────────
    @discord.slash_command(name="reloadshops", description="🔒 [Admin] Reload shop data from JSON file", description_localizations={"de": "🔒 [Admin] Shop-Daten aus JSON-Datei neu laden"})
    @discord.default_permissions(manage_messages=True)
    @admin_or_manage_messages()
    @allowed_channel()
    async def reloadshops(self, ctx: discord.ApplicationContext):
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        await ctx.defer(ephemeral=True)
        try:
            count = await self._sync_shops_to_db()
            msg = (l10n.get("reloadshops_success", lang)
                   + "\n" + format_data_status(l10n, lang)
                   + "\n" + l10n.get("reloadshops_hint", lang))
            await ctx.respond(msg, ephemeral=True)
            logger.info(f"🏪 Shop-Daten neu geladen von {ctx.author.id}: {count} Shops")
        except Exception as e:
            logger.error(f"❌ reloadshops error: {e}")
            await ctx.respond(l10n.get("general_error", lang), ephemeral=True)

    # ── /grab_now ─────────────────────────────────────────────────────────────
    @discord.slash_command(name="grab_now", description="🔒 [Admin] Fetch fresh data from AntCheck now, then reload", description_localizations={"de": "🔒 [Admin] AntCheck-Daten jetzt frisch abrufen und neu laden"})
    @discord.default_permissions(manage_messages=True)
    @admin_or_manage_messages()
    @allowed_channel()
    async def grab_now(self, ctx: discord.ApplicationContext):
        """Startet grabber.py sofort (statt auf den stündlichen Cron zu warten),
        lädt danach shops_data.json neu und meldet den neuen Datenstand."""
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        await ctx.defer(ephemeral=True)
        logger.info(f"🛰️ Grabber manuell angestoßen von {ctx.author.id}")
        try:
            res = await run_grabber()
        except Exception as e:
            logger.error(f"❌ grab_now error: {e}", exc_info=True)
            await ctx.respond(l10n.get("general_error", lang), ephemeral=True)
            return

        if res.status == "locked":
            msg = l10n.get("grab_locked", lang)
        elif res.status == "timeout":
            msg = l10n.get("grab_timeout", lang, seconds=GRABBER_TIMEOUT)
        elif res.status == "failed":
            msg = l10n.get("grab_failed", lang, code=res.returncode, tail=res.tail or "–")
        else:
            try:
                await self._sync_shops_to_db()
            except Exception as e:
                logger.error(f"❌ grab_now reload error: {e}")
                await ctx.respond(l10n.get("general_error", lang), ephemeral=True)
                return
            msg = l10n.get("grab_success", lang, duration=f"{res.duration:.0f}",
                           summary=res.summary or "–")
            # Folge-Jobs sofort statt erst zur nächsten :05 – sonst kämen Preis-/
            # Verfügbarkeits-DMs zu den frischen Daten bis zu einer Stunde später.
            tasks_cog = self.bot.get_cog("Tasks")
            for key, attr in (("grab_followup_pipeline", "reload_shops_task"),
                              ("grab_followup_availability", "check_availability")):
                loop = getattr(tasks_cog, attr, None) if tasks_cog else None
                if loop is None:
                    continue
                try:
                    await loop()
                    msg += "\n✅ " + l10n.get(key, lang)
                except Exception as e:
                    logger.error(f"❌ grab_now: {attr} fehlgeschlagen: {e}", exc_info=True)
                    msg += "\n❌ " + l10n.get(key, lang) + f" – {str(e)[:80]}"
        msg += "\n" + format_data_status(l10n, lang)
        await ctx.respond(msg[:2000], ephemeral=True)

    # ── /uncanonical ──────────────────────────────────────────────────────────
    @discord.slash_command(
        name="uncanonical",
        description="🔒 [Admin] List ant offers without canonical_species (unknown/typo names)",
        description_localizations={"de": "🔒 [Admin] Ameisen-Angebote ohne canonical_species (unbekannt/Tippfehler) auflisten"})
    @discord.default_permissions(manage_messages=True)
    @admin_or_manage_messages()
    @allowed_channel()
    async def uncanonical(self, ctx: discord.ApplicationContext):
        await ctx.defer(ephemeral=True)
        try:
            shop_data = await load_shop_data(self.bot)
        except Exception as e:
            logger.error(f"❌ uncanonical: {e}")
            await ctx.respond("⚠️ Shop-Daten nicht lesbar.", ephemeral=True)
            return
        # Nicht-Merch-Produkte mit nicht-leerem species-Feld, aber leerem canonical_species.
        # Je Artname (case-insensitiv) bündeln: Anzahl + betroffene Shops.
        groups: dict[str, dict] = {}
        for sd in shop_data.values():
            shop_name = sd.get("name") or "?"
            for p in sd.get("products", []):
                species = (p.get("species") or "").strip()
                cs = (p.get("canonical_species") or "").strip()
                if not species or cs or is_merch_product(p):
                    continue
                key = species.lower()
                g = groups.setdefault(key, {"display": species, "shops": set(), "count": 0})
                g["count"] += 1
                g["shops"].add(shop_name)
        header = (f"🔎 **Ohne `canonical_species`: {len(groups)}** Artnamen "
                  f"({sum(g['count'] for g in groups.values())} Angebote, ohne Merch)")
        if not groups:
            await ctx.respond(header + "\n✅ Alles kanonisiert.", ephemeral=True)
            return
        lines = []
        for g in sorted(groups.values(), key=lambda x: x["display"].lower()):
            shops = sorted(g["shops"])
            shops_txt = ", ".join(shops[:5]) + (f" +{len(shops) - 5}" if len(shops) > 5 else "")
            lines.append(f"• {g['display']} — {g['count']}× ({shops_txt})")
        text = header + "\n" + "\n".join(lines)
        if len(text) > 1900:
            import io
            f = discord.File(io.BytesIO(text.encode("utf-8")), filename="uncanonical.txt")
            await ctx.respond(header, file=f, ephemeral=True)
        else:
            await ctx.respond(text, ephemeral=True)
        logger.info("🔎 uncanonical von %s: %d Artnamen ohne canonical_species", ctx.author.id, len(groups))

    # ── /shopmapping ──────────────────────────────────────────────────────────
    shopmapping = discord.SlashCommandGroup(
        name="shopmapping",
        description="🔒 [Admin] Manage shop name mappings for Google Sheets imports", description_localizations={"de": "🔒 [Admin] Shopnamen-Zuordnungen für Google-Sheets-Importe verwalten"},
        default_member_permissions=discord.Permissions(manage_messages=True),
    )

    @shopmapping.command(name="add", description="🔒 [Admin] Add an external shop name → shop ID mapping", description_localizations={"de": "🔒 [Admin] Externen Shopnamen einer internen Shop-ID zuordnen"})
    @admin_or_manage_messages()
    @allowed_channel()
    async def shopmapping_add(
        self,
        ctx: discord.ApplicationContext,
        external: discord.Option(str, "External shop name (as it appears in Google Sheets)", description_localizations={"de": 'Externer Shop-Name (wie im Google Sheet)', "en-US": 'External shop name (as it appears in Google Sheets)'}, required=True),
        shop_id: discord.Option(str, "Internal shop ID", description_localizations={"de": 'Interne Shop-ID', "en-US": 'Internal shop ID'}, required=True),
    ):
        lang      = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        shop_data = await load_shop_data(self.bot)
        try:
            sid = int(shop_id)
        except ValueError:
            await ctx.respond(l10n.get("shopmapping_add_invalid_id", lang), ephemeral=True)
            return
        if str(sid) not in shop_data:
            await ctx.respond(l10n.get("shopmapping_add_invalid_id", lang), ephemeral=True)
            return
        try:
            await execute_db(
                self.bot,
                "INSERT OR REPLACE INTO shop_name_mappings (external_name, shop_id) VALUES (?, ?)",
                (external.strip(), sid), commit=True,
            )
            shop_name = shop_data[str(sid)].get("name", str(sid))
            await ctx.respond(
                l10n.get("shopmapping_add_success", lang, external=external, id=sid, shop=shop_name),
                ephemeral=True,
            )
        except Exception as e:
            logger.error(f"❌ shopmapping_add error: {e}")
            await ctx.respond(l10n.get("shopmapping_add_error", lang), ephemeral=True)

    @shopmapping.command(name="show", description="🔒 [Admin] Show all current shop name mappings", description_localizations={"de": "🔒 [Admin] Alle aktuellen Shopnamen-Zuordnungen anzeigen"})
    @admin_or_manage_messages()
    @allowed_channel()
    async def shopmapping_show(self, ctx: discord.ApplicationContext):
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        rows = await execute_db(
            self.bot,
            "SELECT external_name, shop_id FROM shop_name_mappings ORDER BY external_name",
            fetch=True,
        )
        if not rows:
            await ctx.respond(l10n.get("shopmapping_show_none", lang), ephemeral=True)
            return
        shop_data = await load_shop_data(self.bot)
        lines     = [l10n.get("shopmapping_show_header", lang)]
        for r in rows:
            shop_name = shop_data.get(str(r["shop_id"]), {}).get("name", str(r["shop_id"]))
            lines.append(l10n.get("shopmapping_show_entry", lang,
                                   external=r["external_name"], id=r["shop_id"], shop=shop_name))
        await send_embeds(ctx, "\n".join(lines), ephemeral=True, color=ADMIN_COLOR)

    @shopmapping.command(name="remove", description="🔒 [Admin] Remove an external shop name mapping", description_localizations={"de": "🔒 [Admin] Eine Shopnamen-Zuordnung entfernen"})
    @admin_or_manage_messages()
    @allowed_channel()
    async def shopmapping_remove(
        self,
        ctx: discord.ApplicationContext,
        external: discord.Option(str, "External shop name to remove", description_localizations={"de": 'Zu entfernender externer Shop-Name', "en-US": 'External shop name to remove'}, required=True),
    ):
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        rc   = await execute_db(
            self.bot,
            "DELETE FROM shop_name_mappings WHERE external_name=?",
            (external.strip(),), commit=True,
        )
        key = "shopmapping_remove_success" if rc else "shopmapping_remove_none"
        await ctx.respond(l10n.get(key, lang, external=external), ephemeral=True)

    # ── /ch_delivery ──────────────────────────────────────────────────────────
    ch_delivery = discord.SlashCommandGroup(
        name="ch_delivery",
        description="Manage shops delivering to Switzerland", description_localizations={"de": "Shops verwalten, die in die Schweiz liefern"},
    )

    @ch_delivery.command(name="add", description="Add a shop to the CH delivery list", description_localizations={"de": "Shop zur CH-Lieferliste hinzufügen"})
    @allowed_channel()
    async def ch_delivery_add(
        self,
        ctx: discord.ApplicationContext,
        shop: discord.Option(str, "Shop name", description_localizations={"de": 'Shop-Name', "en-US": 'Shop name'}, required=True),
    ):
        lang      = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        shop_data = await load_shop_data(self.bot)
        shop_names = {sid: sd["name"] for sid, sd in shop_data.items()}
        matches    = process.extract(shop, shop_names.values(), limit=3)
        best       = next((m for m in matches if m[1] > 75), None)
        if not best:
            await ctx.respond(l10n.get("shop_not_found", lang), ephemeral=True)
            return
        shop_name = best[0]
        shop_id   = next(sid for sid, name in shop_names.items() if name == shop_name)
        # Alle dürfen vorschlagen; ohne Mod-Rechte wartet der Eintrag auf Admin-Freigabe
        # (sonst könnte jede Person Benachrichtigungen im CH-Modus verfälschen).
        admin = _is_mod(ctx)
        rc = await execute_db(
            self.bot,
            "INSERT OR IGNORE INTO ch_delivery_shops (shop_id, added_by, added_at, approved) VALUES (?, ?, ?, ?)",
            (shop_id, str(ctx.author.id), utc_naive().strftime("%Y-%m-%d %H:%M"), 1 if admin else 0),
            commit=True,
        )
        if not rc:
            await ctx.respond(l10n.get("ch_delivery_exists", lang, shop=shop_name), ephemeral=True)
            return
        if admin:
            await ctx.respond(l10n.get("ch_delivery_add_success", lang, shop=shop_name), ephemeral=True)
            return
        await ctx.respond(l10n.get("ch_delivery_add_pending", lang, shop=shop_name), ephemeral=True)
        await self._notify_ch_pending(ctx, shop_name)

    async def _notify_ch_pending(self, ctx, shop_name: str) -> None:
        """Mods im Mod-Log-Kanal auf den offenen Vorschlag hinweisen (falls konfiguriert)."""
        if not MOD_LOG_CHANNEL_ID:
            return
        ch = self.bot.get_channel(MOD_LOG_CHANNEL_ID)
        if ch is None:
            return
        try:
            lang = await get_user_lang(self.bot, 0, ch.guild.id if getattr(ch, "guild", None) else None)
            await ch.send(l10n.get("ch_delivery_pending_modlog", lang, shop=shop_name,
                                   user=f"<@{ctx.author.id}>"))
        except Exception as e:
            logger.warning("CH-Vorschlag-Hinweis an Mod-Log fehlgeschlagen: %s", e)

    @ch_delivery.command(name="approve", description="🔒 [Admin] Approve a suggested shop for the CH delivery list", description_localizations={"de": "🔒 [Admin] Vorgeschlagenen Shop für die CH-Lieferliste freigeben"})
    @admin_or_manage_messages()
    @allowed_channel()
    async def ch_delivery_approve(
        self,
        ctx: discord.ApplicationContext,
        shop: discord.Option(str, "Shop name", description_localizations={"de": 'Shop-Name', "en-US": 'Shop name'}, required=True),
    ):
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        shop_data = await load_shop_data(self.bot)
        shop_names = {sid: sd["name"] for sid, sd in shop_data.items()}
        best = next((m for m in process.extract(shop, shop_names.values(), limit=3) if m[1] > 75), None)
        if not best:
            await ctx.respond(l10n.get("shop_not_found", lang), ephemeral=True)
            return
        shop_id = next(sid for sid, name in shop_names.items() if name == best[0])
        rc = await execute_db(self.bot, "UPDATE ch_delivery_shops SET approved=1 WHERE shop_id=? AND approved=0",
                              (shop_id,), commit=True)
        key = "ch_delivery_approved" if rc else "ch_delivery_not_pending"
        await ctx.respond(l10n.get(key, lang, shop=best[0]), ephemeral=True)

    @ch_delivery.command(name="remove", description="Remove a shop from the CH delivery list", description_localizations={"de": "Shop aus der CH-Lieferliste entfernen"})
    @allowed_channel()
    async def ch_delivery_remove(
        self,
        ctx: discord.ApplicationContext,
        shop: discord.Option(str, "Shop name", description_localizations={"de": 'Shop-Name', "en-US": 'Shop name'}, required=True),
    ):
        lang      = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        shop_data = await load_shop_data(self.bot)
        shop_names = {sid: sd["name"] for sid, sd in shop_data.items()}
        matches    = process.extract(shop, shop_names.values(), limit=3)
        best       = next((m for m in matches if m[1] > 75), None)
        if not best:
            await ctx.respond(l10n.get("shop_not_found", lang), ephemeral=True)
            return
        shop_name = best[0]
        shop_id   = next(sid for sid, name in shop_names.items() if name == shop_name)

        # Prüfen ob Eintrag existiert und wer ihn hinzugefügt hat
        existing = await execute_db(
            self.bot,
            "SELECT added_by FROM ch_delivery_shops WHERE shop_id=?",
            (shop_id,), fetch=True,
        )
        if not existing:
            await ctx.respond(l10n.get("ch_delivery_not_found", lang, shop=shop_name), ephemeral=True)
            return

        is_admin = ctx.guild and (
            ctx.author.guild_permissions.administrator
            or ctx.author.guild_permissions.manage_messages
        )
        is_owner = existing[0]["added_by"] == str(ctx.author.id)

        if not is_admin and not is_owner:
            await ctx.respond(l10n.get("ch_delivery_remove_no_permission", lang, shop=shop_name), ephemeral=True)
            return

        await execute_db(
            self.bot,
            "DELETE FROM ch_delivery_shops WHERE shop_id=?",
            (shop_id,), commit=True,
        )
        await ctx.respond(l10n.get("ch_delivery_remove_success", lang, shop=shop_name), ephemeral=True)

    @ch_delivery.command(name="list", description="Show all shops delivering to Switzerland", description_localizations={"de": "Alle Shops anzeigen, die in die Schweiz liefern"})
    @allowed_channel()
    async def ch_delivery_list(self, ctx: discord.ApplicationContext):
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        try:
            rows = await execute_db(
                self.bot,
                "SELECT shop_id, added_by, added_at, approved FROM ch_delivery_shops ORDER BY approved, added_at DESC",
                fetch=True,
            )
        except Exception as e:
            logger.error("❌ /ch_delivery list: %s", e, exc_info=True)
            await ctx.respond(l10n.get("admin_error", lang, error=type(e).__name__), ephemeral=True)
            return
        if not rows:
            await ctx.respond(l10n.get("ch_delivery_empty", lang), ephemeral=True)
            return
        shop_data = await load_shop_data(self.bot)
        lines = [l10n.get("ch_delivery_header", lang)]
        for r in rows:
            shop_name = shop_data.get(str(r["shop_id"]), {}).get("name", r["shop_id"])
            line = l10n.get(
                "ch_delivery_entry", lang,
                shop=shop_name, user=f"<@{r['added_by']}>" if r["added_by"] else "–",
                timestamp=berlin_from_utc_naive(r["added_at"], "%Y-%m-%d %H:%M", "%d.%m.%Y %H:%M %Z"),
            )
            if not r["approved"]:
                line += " " + l10n.get("ch_delivery_pending_mark", lang)
            lines.append(line)
        await send_embeds(ctx, "\n".join(lines), ephemeral=True)


    # ── /shopurl ──────────────────────────────────────────────────────────────
    shopurl = discord.SlashCommandGroup(
        name="shopurl",
        description="🔒 [Admin] Manually override a shop URL (when the API returns a wrong URL)", description_localizations={"de": "🔒 [Admin] Shop-URL manuell überschreiben (wenn die API eine falsche URL liefert)"},
        default_member_permissions=discord.Permissions(manage_messages=True),
    )

    @shopurl.command(name="set", description="🔒 [Admin] Set a manual URL for a shop", description_localizations={"de": "🔒 [Admin] Manuelle URL für einen Shop setzen"})
    @admin_or_manage_messages()
    @allowed_channel()
    async def shopurl_set(
        self,
        ctx: discord.ApplicationContext,
        shop_id: discord.Option(str, "Interne Shop-ID (z.B. 2 für ANTSTORE)", description_localizations={"de": 'Interne Shop-ID (z.B. 2 für ANTSTORE)', "en-US": 'Internal shop ID (e.g. 2 for ANTSTORE)'}, required=True),
        url: discord.Option(str, "Korrekte Shop-URL (z.B. https://antstore.net)", description_localizations={"de": 'Korrekte Shop-URL (z.B. https://antstore.net)', "en-US": 'Correct shop URL (e.g. https://antstore.net)'}, required=True),
    ):
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        try:
            sid = int(shop_id)
        except ValueError:
            await ctx.respond(l10n.get("shopurl_not_found", lang, id=shop_id), ephemeral=True)
            return
        shop_data = await load_shop_data(self.bot)
        if str(sid) not in shop_data:
            await ctx.respond(l10n.get("shopurl_not_found", lang, id=sid), ephemeral=True)
            return
        clean_url = url.strip()
        if clean_url and not clean_url.startswith(("http://", "https://")):
            clean_url = "https://" + clean_url
        await execute_db(
            self.bot,
            "UPDATE shops SET url_override=? WHERE id=?",
            (clean_url, sid), commit=True,
        )
        shop_name = shop_data[str(sid)].get("name", str(sid))
        await ctx.respond(
            l10n.get("shopurl_set_success", lang, shop=shop_name, id=sid, url=clean_url),
            ephemeral=True,
        )
        logger.info(f"🏪 shopurl_set: Shop {sid} ({shop_name}) → {url.strip()} von {ctx.author.id}")

    @shopurl.command(name="clear", description="🔒 [Admin] Remove the manual URL (the API URL is used again)", description_localizations={"de": "🔒 [Admin] Manuelle URL entfernen (API-URL wird wieder genutzt)"})
    @admin_or_manage_messages()
    @allowed_channel()
    async def shopurl_clear(
        self,
        ctx: discord.ApplicationContext,
        shop_id: discord.Option(str, "Interne Shop-ID", description_localizations={"de": 'Interne Shop-ID', "en-US": 'Internal shop ID'}, required=True),
    ):
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        try:
            sid = int(shop_id)
        except ValueError:
            await ctx.respond(l10n.get("shopurl_not_found", lang, id=shop_id), ephemeral=True)
            return
        rc = await execute_db(
            self.bot,
            "UPDATE shops SET url_override=NULL WHERE id=? AND url_override IS NOT NULL",
            (sid,), commit=True,
        )
        shop_data = await load_shop_data(self.bot)
        shop_name = shop_data.get(str(sid), {}).get("name", str(sid))
        key = "shopurl_clear_success" if rc else "shopurl_clear_none"
        await ctx.respond(l10n.get(key, lang, shop=shop_name, id=sid), ephemeral=True)

    @shopurl.command(name="list", description="🔒 [Admin] Show all manual URL overrides", description_localizations={"de": "🔒 [Admin] Alle manuellen URL-Overrides anzeigen"})
    @admin_or_manage_messages()
    @allowed_channel()
    async def shopurl_list(self, ctx: discord.ApplicationContext):
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        rows = await execute_db(
            self.bot,
            "SELECT id, name, url, url_override FROM shops WHERE url_override IS NOT NULL ORDER BY name",
            fetch=True,
        )
        if not rows:
            await ctx.respond(l10n.get("shopurl_list_none", lang), ephemeral=True)
            return
        lines = [l10n.get("shopurl_list_header", lang)]
        for r in rows:
            lines.append(l10n.get(
                "shopurl_list_entry", lang,
                shop=r["name"], id=r["id"], url=r["url_override"],
            ))
        await send_embeds(ctx, "\n".join(lines), ephemeral=True, color=ADMIN_COLOR)


def setup(bot: discord.Bot):
    bot.add_cog(ShopAdminCog(bot))
