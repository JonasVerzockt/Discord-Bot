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
cogs/reviews.py – Review-Verarbeitung als discord.py Cog.

Enthält:
  • on_ready   → Sheet laden + Reconcile-Scan (einmalig pro Prozess)
  • on_message → neue Bewertungen verarbeiten
  • on_message_edit → bestehende Sheet-Zeile aktualisieren
  • on_raw_reaction_add → Retry bei 🟡

Interne Helfer:
  _process()         – parst und schreibt ins Sheet
  _reconcile_scan()  – gleicht Discord-History mit Sheet-Zeilen ab
"""
import asyncio
import logging
import discord
from discord.ext import commands, tasks
from datetime import datetime, timezone, timedelta

from config import REVIEW_CHANNEL_ID, SCAN_DAYS, ACCUMULATION_DELAY
from utils.sheet import sheet
from utils.tracking import (
    get_tracking, set_tracking, get_all_tracking, remove_tracking,
    get_pending, set_pending, remove_pending, get_all_pending,
)
from utils.shop import (
    resolve_shop, extract_identifier, learn_if_plausible, mapping_get,
    add_to_csv, reload_mapping, UnresolvableShop, clean_shop_name, is_plausible,
)
from utils.ai_parser import looks_like_review, parse_with_ai, build_row, delivery_days
from utils.db import execute_db
from utils.timez import BERLIN

logger = logging.getLogger(__name__)


def _day(message: discord.Message, fmt: str = "%d.%m.%Y") -> str:
    """Bewertungsdatum in Berliner Zeit (bis 5.3.10: UTC – bestehende Zeilen bleiben so)."""
    return message.created_at.astimezone(BERLIN).strftime(fmt)


class RowMismatch(Exception):
    """Getrackte Sheet-Zeile passt nicht (mehr) zur Nachricht – nicht überschreiben."""


class ReviewsCog(commands.Cog, name="Reviews"):
    """Kern-Logik: Bewertungen lesen, parsen und ins Sheet schreiben."""

    def __init__(self, bot: discord.Bot):
        self.bot = bot
        # Nachrichtenakkumulation: geteilte Reviews zusammenführen
        self._acc_buffer: dict[int, list[discord.Message]] = {}
        self._acc_tasks:  dict[int, asyncio.Task]          = {}
        # Serialisiert Sheet-Schreibzugriffe: SheetCache ist ein geteiltes
        # Singleton mit veränderlicher _rows-Liste. Da append/update jetzt in
        # asyncio.to_thread() laufen, könnten parallele _process()-Aufrufe die
        # Liste sonst verschränkt mutieren (falsche Zeilenzuordnung).
        self._sheet_lock = asyncio.Lock()
        # Verhindert mehrfachen Reconcile-Scan bei Discord-Reconnects.
        self._reconcile_done = False

    # ── Hilfsmethoden ─────────────────────────────────────────────────────────
    async def _clean_react(self, msg: discord.Message, *remove: str, add: str) -> None:
        for e in remove:
            try:
                await msg.remove_reaction(e, self.bot.user)
            except Exception:
                pass
        await msg.add_reaction(add)

    async def _process(
        self,
        message: discord.Message,
        is_edit: bool = False,
        shop_override: str | None = None,
        combined_content: str | None = None,
        force: bool = False,
    ) -> None:
        """
        Parst die Nachricht mit KI und schreibt sie ins Sheet.
        Bei Erfolg wird das Tracking in der DB aktualisiert.
        combined_content: zusammengeführter Text aus mehreren Nachrichten desselben Users.
        force: Zeile auch überschreiben, wenn Datum/Shop nicht passen (nur nach
               manueller Prüfung: 🟡-Klick oder /reprocess).

        KI- (anthropic) und Sheet- (gspread) Aufrufe sind synchron/blockierend –
        sie laufen daher in asyncio.to_thread(), damit der Event-Loop frei bleibt.
        Der Sheet-Schreibblock ist zusätzlich per Lock serialisiert (Cache-Konsistenz).
        """
        mid      = str(message.id)
        date_str = _day(message)
        utc_str  = message.created_at.strftime("%d.%m.%Y")
        content  = combined_content or message.content

        shop   = clean_shop_name(shop_override or resolve_shop(content, message.guild))
        parsed = await asyncio.to_thread(parse_with_ai, content, shop, date_str)
        # KI darf shop_name nicht umbenennen – aufgelöste Domain ist autoritativ
        parsed["shop_name"] = shop
        row    = build_row(parsed)
        days   = delivery_days(parsed.get("lieferzeit_tage"))

        # Schreib-/Tracking-Block serialisieren (geteilter SheetCache)
        async with self._sheet_lock:
            existing_row = await get_tracking(self.bot, mid)
            if is_edit and existing_row is not None:
                if existing_row > sheet.row_count:
                    logger.warning(
                        f"Tracking-Fehler: Zeile {existing_row} außerhalb des Sheets "
                        f"({sheet.row_count - 1} Einträge) – übersprungen"
                    )
                    return
                if not force:
                    self._verify_row(existing_row, date_str, shop, alt_date=utc_str)
                await asyncio.to_thread(sheet.update, existing_row, row)
                await self._store_delivery(mid, shop, days, message.created_at)
                await self._store_author(message, shop, parsed.get("bewertung"))
                logger.info(f"✏️  [{date_str}] {parsed['shop_name']} Zeile {existing_row}")
            else:
                row_num = await asyncio.to_thread(sheet.append, row)
                await set_tracking(self.bot, mid, row_num)
                await self._store_delivery(mid, shop, days, message.created_at)
                await self._store_author(message, shop, parsed.get("bewertung"))
                logger.info(f"➕ [{date_str}] {parsed['shop_name']} {parsed.get('bewertung')}/10")

    @staticmethod
    def _verify_row(row_num: int, date_str: str, shop: str, alt_date: str = "") -> None:
        """Vor dem Überschreiben: Passen Datum und Shop der Zeile noch zur Nachricht?
        Schützt davor, durch eine verrutschte Zuordnung fremde Zeilen zu überschreiben."""
        try:
            old = sheet.rows[row_num - 1]
        except IndexError:
            raise RowMismatch(f"Zeile {row_num} existiert nicht")
        old_date = (old[0] if old else "").strip()
        old_shop = clean_shop_name(old[2] if len(old) > 2 else "")
        if old_date and old_date not in (date_str, alt_date):
            raise RowMismatch(f"Zeile {row_num}: Datum {old_date} ≠ {date_str}")
        if old_shop and old_shop.casefold() != shop.casefold() \
                and not is_plausible(old_shop, shop):
            raise RowMismatch(f"Zeile {row_num}: Shop '{old_shop}' ≠ '{shop}'")

    async def _mark_mismatch(self, msg: discord.Message, e: Exception) -> None:
        await set_pending(self.bot, str(msg.id), "row_mismatch")
        await msg.add_reaction("🟡")
        logger.warning(f"🟡 Nicht überschrieben ({msg.id}): {e} – 🟡 klicken = trotzdem übernehmen")

    async def _flag_check_shop(self, msg: discord.Message, identifier: str,
                               sheet_shop: str, row_num: int) -> None:
        """Tabellen-Shop passt nicht zur Nachricht → zur manuellen Prüfung (🟡)."""
        add_to_csv(identifier, str(msg.id),
                   f"prüfen: Tabelle Zeile {row_num} sagt '{clean_shop_name(sheet_shop)}'")
        await set_pending(self.bot, str(msg.id), "check_shop", identifier)
        try:
            await msg.add_reaction("🟡")
        except Exception:
            pass

    async def _store_delivery(self, mid: str, shop: str, days, created_at) -> None:
        """Lieferzeit der Bewertung merken (für Händlerseite und /shop)."""
        try:
            await execute_db(
                self.bot,
                "INSERT INTO review_delivery (message_id, shop, days, review_date) VALUES (?,?,?,?) "
                "ON CONFLICT(message_id) DO UPDATE SET shop=excluded.shop, days=excluded.days, "
                "review_date=excluded.review_date",
                (mid, clean_shop_name(shop).lower(), days, created_at.astimezone(BERLIN).strftime("%Y-%m-%d")),
                commit=True)
        except Exception as e:
            logger.warning(f"Lieferzeit für {mid} nicht gespeichert: {e}")

    async def _store_author(self, message: discord.Message, shop: str, rating) -> None:
        """Verfasser einer Bewertung merken – nur für den persönlichen /rueckblick."""
        try:
            r = float(rating) if rating not in (None, "") else None
        except (TypeError, ValueError):
            r = None
        try:
            await execute_db(
                self.bot,
                "INSERT INTO review_authors (message_id, user_id, review_date, shop, rating) "
                "VALUES (?,?,?,?,?) ON CONFLICT(message_id) DO UPDATE SET shop=excluded.shop, "
                "rating=excluded.rating",
                (str(message.id), str(message.author.id), _day(message, "%Y-%m-%d"),
                 clean_shop_name(shop).lower(), r),
                commit=True)
        except Exception as e:
            logger.warning(f"Verfasser für {message.id} nicht gespeichert: {e}")

    async def _backfill_authors(self, channel: discord.TextChannel) -> int:
        """Einmal pro Start: Bewertungen seit 1.1. des laufenden Jahres, deren Verfasser
        noch fehlt, nachtragen. Ohne KI: Shop und Note aus der Tabellenzeile (falls
        zugeordnet), sonst Shop aus der Zeile „Shop:“."""
        start = datetime.now(BERLIN).replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
        known = {r["message_id"] for r in await execute_db(
            self.bot, "SELECT message_id FROM review_authors", fetch=True) or []}
        tracking = await get_all_tracking(self.bot)
        added = 0
        async for msg in channel.history(limit=None, after=start, oldest_first=True):
            mid = str(msg.id)
            if msg.author.bot or mid in known or not looks_like_review(msg.content):
                continue
            shop, rating = "", None
            row_num = tracking.get(mid)
            if row_num:
                try:
                    row = sheet.rows[row_num - 1]
                    shop = row[2].strip() if len(row) > 2 else ""
                    rating = row[6] if len(row) > 6 else None
                    rating = str(rating).replace(",", ".") if rating not in (None, "") else None
                except IndexError:
                    pass
            if not shop:
                ident = extract_identifier(msg.content) or ""
                shop = mapping_get(ident) or ("" if ident.isdigit() else ident)
            await self._store_author(msg, shop, rating)
            added += 1
        if added:
            logger.info(f"⭐ Verfasser von {added} Bewertungen seit {start:%d.%m.%Y} nachgetragen")
        return added

    async def _mark_unresolvable(self, msg: discord.Message, e: UnresolvableShop) -> None:
        add_to_csv(e.identifier, str(msg.id), _day(msg))
        await set_pending(self.bot, str(msg.id), "unresolved_shop", e.identifier)
        await msg.add_reaction("🟡")
        logger.warning(f"🟡 Unaufgelöst: '{e.identifier}'")

    async def _mark_error(self, msg: discord.Message, e: Exception) -> None:
        logger.error(f"🟡 Fehler {msg.id}: {e}", exc_info=e)
        try:
            await set_pending(self.bot, str(msg.id), "parse_error")
        except Exception:
            logger.error(f"🟡 Fehler {msg.id} konnte nicht vorgemerkt werden", exc_info=True)
        try:
            await msg.add_reaction("🟡")
        except Exception as re_:
            logger.warning(f"🟡-Reaktion für {msg.id} nicht gesetzt: {re_}")

    async def _react_ok(self, *msgs: discord.Message) -> None:
        """🟢 setzen. Ein Fehler hier heißt NICHT, dass die Bewertung fehlt – nur loggen."""
        for m in msgs:
            try:
                await m.add_reaction("🟢")
            except Exception as e:
                logger.warning(f"🟢-Reaktion für {m.id} nicht gesetzt (Bewertung ist gespeichert): {e}")

    async def _reconcile_scan(self, channel: discord.TextChannel) -> tuple[int, int]:
        """
        Gleicht Discord-History mit bestehenden Sheet-Zeilen ab.
        Gibt (gemappt, neu_geschrieben) zurück.
        """
        cutoff       = datetime.now(timezone.utc) - timedelta(days=SCAN_DAYS)
        all_tracking = await get_all_tracking(self.bot)
        all_pending  = await get_all_pending(self.bot)
        already_mapped = set(all_tracking.values())

        # 1. Nicht gemappte Review-Nachrichten sammeln
        #    Bereits getrackte Nachrichten: CSV-Lücken nachfüllen, dann überspringen
        msgs_by_date: dict[str, list[discord.Message]] = {}
        async for msg in channel.history(limit=None, after=cutoff, oldest_first=True):
            if msg.author.bot or not looks_like_review(msg.content):
                continue
            mid = str(msg.id)
            if mid in all_pending:
                continue
            if mid in all_tracking:
                # CSV ggf. auffüllen: Identifier → Shopname aus dem Sheet lernen
                identifier = extract_identifier(msg.content)
                if identifier and not mapping_get(identifier):
                    row_num = all_tracking[mid]
                    try:
                        sheet_row  = sheet.rows[row_num - 1]
                        sheet_shop = sheet_row[2].strip() if len(sheet_row) > 2 else ""
                    except IndexError:
                        sheet_shop = ""
                    if sheet_shop and not learn_if_plausible(
                            identifier, sheet_shop, msg.content, msg.guild):
                        await self._flag_check_shop(msg, identifier, sheet_shop, row_num)
                continue
            date_str = _day(msg)
            msgs_by_date.setdefault(date_str, []).append(msg)

        if not msgs_by_date:
            return 0, 0

        # 2. Nicht gemappte Sheet-Zeilen nach Datum gruppieren
        rows_by_date: dict[str, list[int]] = {}
        for i, row in enumerate(sheet.rows[1:], start=2):
            if not row or not row[0]:
                break
            if i in already_mapped:
                continue
            try:
                dt = datetime.strptime(row[0].strip(), "%d.%m.%Y")
            except ValueError:
                continue
            rows_by_date.setdefault(dt.strftime("%d.%m.%Y"), []).append(i)

        # 3. Abgleich: Datum + Reihenfolge
        mapped_count = 0
        new_count    = 0

        for date_str, messages in msgs_by_date.items():
            existing = rows_by_date.get(date_str, [])
            for idx, msg in enumerate(messages):
                mid = str(msg.id)
                if idx < len(existing):
                    row_num = existing[idx]
                    await set_tracking(self.bot, mid, row_num)
                    mapped_count += 1
                    logger.info(f"🔗 [{date_str}] #{idx + 1} → Zeile {row_num}")
                    # Aus Ground Truth lernen
                    sheet_row  = sheet.rows[row_num - 1]
                    sheet_shop = sheet_row[2].strip() if len(sheet_row) > 2 else ""
                    identifier = extract_identifier(msg.content)
                    if sheet_shop and identifier and not learn_if_plausible(
                            identifier, sheet_shop, msg.content, msg.guild):
                        await self._flag_check_shop(msg, identifier, sheet_shop, row_num)
                else:
                    try:
                        await self._process(msg)
                        new_count += 1
                        await asyncio.sleep(1.2)
                    except UnresolvableShop as e:
                        await self._mark_unresolvable(msg, e)
                    except Exception as e:
                        await self._mark_error(msg, e)

        return mapped_count, new_count

    # ── Bot-Events ────────────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_ready(self):
        # on_ready kann bei Reconnects mehrfach feuern – Scan nur einmal pro Prozess
        if self._reconcile_done:
            return
        channel = self.bot.get_channel(REVIEW_CHANNEL_ID)
        if not channel:
            logger.error("Review-Kanal nicht gefunden!")
            return  # _reconcile_done bleibt False → erneuter Versuch beim nächsten on_ready

        await asyncio.to_thread(sheet.load)
        logger.info(f"🔍 Gleiche letzte {SCAN_DAYS} Tage mit bestehenden Zeilen ab…")
        mapped, written = await self._reconcile_scan(channel)
        self._reconcile_done = True
        try:
            await self._backfill_authors(channel)
        except Exception as e:
            logger.warning(f"Verfasser-Nachtrag fehlgeschlagen: {e}")
        all_pending = await get_all_pending(self.bot)
        logger.info(
            f"✅ Fertig – {mapped} gemappt, {written} neu geschrieben, "
            f"{len(all_pending)} ausstehend (🟡)"
        )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return
        if message.channel.id != REVIEW_CHANNEL_ID:
            return

        uid = message.author.id
        is_review  = looks_like_review(message.content)
        has_buffer = uid in self._acc_buffer

        # Nur verarbeiten wenn: Nachricht sieht wie Review aus ODER
        # User hat bereits einen aktiven Buffer (= Fortsetzungsnachricht)
        if not is_review and not has_buffer:
            return

        self._acc_buffer.setdefault(uid, []).append(message)

        # Laufenden Timer abbrechen und neu starten (Debounce)
        if uid in self._acc_tasks:
            self._acc_tasks[uid].cancel()
        self._acc_tasks[uid] = asyncio.create_task(self._flush_accumulation(uid))

    async def _flush_accumulation(self, uid: int) -> None:
        """Wartet ACCUMULATION_DELAY Sekunden, dann verarbeitet alle gesammelten Nachrichten."""
        await asyncio.sleep(ACCUMULATION_DELAY)

        messages = self._acc_buffer.pop(uid, [])
        self._acc_tasks.pop(uid, None)

        if not messages:
            return

        anchor = messages[0]
        extra  = messages[1:]
        combined = "\n".join(m.content for m in messages) if extra else None

        if extra:
            logger.info(
                f"🔗 {len(messages)} Nachrichten von User {uid} zusammengeführt "
                f"(Anker: {anchor.id})"
            )

        try:
            try:
                await self._process(anchor, combined_content=combined)
            except UnresolvableShop as e:
                await self._mark_unresolvable(anchor, e)
                return
            except Exception as e:
                await self._mark_error(anchor, e)
                return
            await self._react_ok(anchor, *extra)
        except Exception:
            # Läuft als eigener Task – ohne das hier ginge jeder Fehler unbemerkt verloren
            logger.error(f"Bewertung {anchor.id}: Nachbearbeitung fehlgeschlagen", exc_info=True)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if after.author.bot or after.channel.id != REVIEW_CHANNEL_ID:
            return
        if not looks_like_review(after.content) or before.content == after.content:
            return

        try:
            await self._process(after, is_edit=True)
        except RowMismatch as e:
            await self._mark_mismatch(after, e)
            return
        except UnresolvableShop as e:
            await self._mark_unresolvable(after, e)
            return
        except Exception as e:
            await self._mark_error(after, e)
            return
        await self._after_ok(after)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        """🟡 von echtem User → Retry wenn CSV ausgefüllt."""
        if str(payload.emoji) != "🟡":
            return
        if payload.user_id == self.bot.user.id or payload.channel_id != REVIEW_CHANNEL_ID:
            return

        mid   = str(payload.message_id)
        entry = await get_pending(self.bot, mid)
        if not entry:
            return

        channel = self.bot.get_channel(payload.channel_id)
        try:
            message = await channel.fetch_message(payload.message_id)
        except discord.NotFound:
            return

        # Schon im Sheet? Dann die vorhandene Zeile aktualisieren statt eine
        # zweite anzuhängen. Der 🟡-Klick gilt als manuelle Bestätigung (force).
        tracked = await get_tracking(self.bot, mid) is not None
        reload_mapping()   # evtl. gerade in der CSV nachgetragen
        try:
            await self._process(message, is_edit=tracked, force=tracked)
        except UnresolvableShop as e:
            await self._mark_unresolvable(message, e)
            return
        except Exception as e:
            await self._mark_error(message, e)
            return
        await self._after_ok(message)

    async def _after_ok(self, msg: discord.Message) -> None:
        """Nach erfolgreichem Schreiben: 🟡-Vormerkung weg, Reaktionen auf 🟢."""
        try:
            await remove_pending(self.bot, str(msg.id))
        except Exception:
            logger.error(f"Vormerkung {msg.id} nicht entfernt (Bewertung ist gespeichert)", exc_info=True)
        try:
            await self._clean_react(msg, "🟡", "🔴", add="🟢")
        except Exception as e:
            logger.warning(f"🟢-Reaktion für {msg.id} nicht gesetzt (Bewertung ist gespeichert): {e}")


    # ── Loeschungen: Nachricht weg -> Sheet-Zeile leeren + DB bereinigen ─────────
    async def _handle_deletions(self, message_ids: list[str]) -> None:
        """Leert fuer jede geloeschte Review-Nachricht die zugehoerige Sheet-Zeile
        (Inhalt raus, Zeilennummer bleibt stabil) und raeumt DB-Eintraege auf."""
        async with self._sheet_lock:
            for mid in message_ids:
                row_num = await get_tracking(self.bot, mid)
                cleared = False
                if row_num is not None:
                    if row_num <= sheet.row_count:
                        try:
                            await asyncio.to_thread(sheet.clear_row, row_num)
                            cleared = True
                            logger.info(
                                f"🗑️  Review-Nachricht {mid} geloescht → Sheet-Zeile "
                                f"{row_num} geleert"
                            )
                        except Exception as e:
                            logger.error(
                                f"Sheet-Zeile {row_num} leeren fehlgeschlagen "
                                f"({mid}): {e}", exc_info=True
                            )
                    else:
                        cleared = True  # Zeile existiert nicht (mehr) -> nur DB
                        logger.warning(
                            f"Loeschung {mid}: Zeile {row_num} ausserhalb des Sheets "
                            f"({sheet.row_count} Zeilen) – nur DB bereinigt"
                        )
                    # Tracking nur entfernen, wenn das Sheet sauber ist – sonst vormerken,
                    # delete_retry_loop versucht es später erneut
                    if cleared:
                        await remove_tracking(self.bot, mid)
                        await execute_db(self.bot, "DELETE FROM review_delete_retry WHERE message_id=?",
                                         (mid,), commit=True)
                    else:
                        await execute_db(
                            self.bot,
                            "INSERT INTO review_delete_retry (message_id, tries) VALUES (?, 1) "
                            "ON CONFLICT(message_id) DO UPDATE SET tries=tries+1, last_try=datetime('now')",
                            (mid,), commit=True)
                else:
                    await execute_db(self.bot, "DELETE FROM review_delete_retry WHERE message_id=?",
                                     (mid,), commit=True)
                # Pending immer mitbereinigen (Nachricht war evtl. noch nicht im Sheet)
                await remove_pending(self.bot, mid)
                await execute_db(self.bot, "DELETE FROM review_delivery WHERE message_id=?",
                                 (mid,), commit=True)
                await execute_db(self.bot, "DELETE FROM review_authors WHERE message_id=?",
                                 (mid,), commit=True)

    @tasks.loop(minutes=15)
    async def delete_retry_loop(self):
        """Fehlgeschlagenes Leeren von Sheet-Zeilen gelöschter Bewertungen nachholen."""
        try:
            rows = await execute_db(self.bot, "SELECT message_id, tries FROM review_delete_retry",
                                    fetch=True) or []
            if not rows:
                return
            await self._handle_deletions([r["message_id"] for r in rows])
            left = await execute_db(self.bot, "SELECT message_id, tries FROM review_delete_retry",
                                    fetch=True) or []
            for r in left:
                if r["tries"] in (3, 10, 50):
                    logger.error(f"🗑️  Sheet-Zeile der gelöschten Bewertung {r['message_id']} lässt sich "
                                 f"seit {r['tries']} Versuchen nicht leeren – bitte Sheet prüfen")
        except Exception:
            logger.error("❌ Schleife Reviews.delete_retry_loop fehlgeschlagen – nächster Lauf folgt",
                         exc_info=True)

    @delete_retry_loop.before_loop
    async def _before_retry(self):
        await self.bot.wait_until_ready()

    def cog_unload(self):
        self.delete_retry_loop.cancel()

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent):
        if payload.channel_id != REVIEW_CHANNEL_ID:
            return
        await self._handle_deletions([str(payload.message_id)])

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload: discord.RawBulkMessageDeleteEvent):
        if payload.channel_id != REVIEW_CHANNEL_ID:
            return
        await self._handle_deletions([str(mid) for mid in payload.message_ids])


def setup(bot: discord.Bot) -> None:
    cog = ReviewsCog(bot)
    bot.add_cog(cog)
    cog.delete_retry_loop.start()
