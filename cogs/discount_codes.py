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
cogs/discount_codes.py – Rabattcode-Tracker.

Liest in einem oder mehreren konfigurierten Kanälen (DISCOUNT_CHANNEL_IDS,
zusammengeführt aus DISCOUNT_CHANNEL_ID + DISCOUNT_CHANNEL_ID_2 + Liste) alle Nachrichten,
extrahiert per Claude Haiku Rabattcodes und speichert sie in der DB. Jede
Nachricht wird – über ihre message_id – nur EINMAL an Haiku geschickt
(Tabelle discount_scanned). Kein Keyword-Vorfilter: Haiku entscheidet selbst.

Bild-Analyse (DISCOUNT_VISION_ENABLED, Standard an): Datei-Anhänge (Screenshots,
Flyer, Shop-Werbung) werden per Vision mitgeschickt, sodass auch Codes erkannt
werden, die nur im Bild stehen. Max. DISCOUNT_VISION_MAX_IMAGES Bilder pro
Nachricht, jeweils ≤ DISCOUNT_VISION_MAX_BYTES. Nur Datei-Anhänge, keine
verlinkten Bilder/Embeds. Nachrichten ganz ohne Text und ohne verwertbares Bild
lösen keinen API-Call aus.

Gültigkeit (Zustand eines Codes):
  status_override = 'valid'   → immer gültig (manuell)
  status_override = 'invalid' → immer ungültig (manuell)
  status_override = NULL      → automatisch:
      • permanent                                  → gültig
      • valid_until gesetzt und >= heute           → gültig, sonst abgelaufen
      • kein valid_until, aber Nachricht älter als
        _UNDATED_MAX_AGE_DAYS Tage                 → abgelaufen (Saison-Leiche)
      • kein valid_until, Nachricht jung           → gültig

  • on_ready  → einmaliger Komplett-Backfill (überspringt bereits Gescanntes)
  • on_message→ live
  • /codes [show_expired] → gültige (optional auch abgelaufene/deaktivierte)
  • /codes_set            → (Admin) Code gültig/ungültig/automatisch markieren
  • /codes_rescan         → (Admin) Kanal nach neuen Nachrichten scannen
"""
import re
import unicodedata
import asyncio
import logging
from datetime import date, datetime, timedelta, timezone

import discord
from discord.ext import commands

from config import (
    DISCOUNT_CHANNEL_IDS, DISCOUNT_VISION_ENABLED,
    DISCOUNT_VISION_MAX_IMAGES, DISCOUNT_VISION_MAX_BYTES,
    ACCUMULATION_DELAY,
)
from utils.db import execute_db
from utils.localization import l10n, get_user_lang
from utils.availability import ensure_url_scheme
from utils.embeds import send_embeds
from utils.achievements import check_and_grant
from utils.discount_parser import parse_codes
from utils.link_resolver import resolve_shop_url
from utils.shop import mapping_get, clean_shop_name, SHOP_ALIASES
from cogs.server_settings import allowed_channel, admin_or_manage_messages

logger = logging.getLogger(__name__)

# Codes ohne Enddatum und ohne "permanent"-Flag gelten nach so vielen Tagen
# (gerechnet ab Nachrichtendatum) als wahrscheinlich abgelaufen.
_UNDATED_MAX_AGE_DAYS = 90

# Unterstützte Bild-Formate für die Vision-Analyse (Datei-Endung → media_type).
_IMAGE_MIME = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp",
}


def _fmt_date(iso: str | None) -> str:
    """ISO YYYY-MM-DD → DD.MM.YYYY (sonst Originalwert)."""
    if not iso:
        return ""
    try:
        return datetime.strptime(iso[:10], "%Y-%m-%d").strftime("%d.%m.%Y")
    except ValueError:
        return iso


_CLEAR_TOKENS = {"-", "none", "clear", "auto", "kein", "keins", "leer", ""}


def _parse_date_arg(s: str) -> tuple[str, str | None]:
    """Parst eine Datumseingabe für /codes_date.

    Rückgabe:
      ("clear", None)  → Datum löschen (auf NULL setzen)
      ("ok", "YYYY-MM-DD") → gültiges ISO-Datum
      ("invalid", None) → nicht interpretierbar
    Akzeptiert JJJJ-MM-TT und TT.MM.JJJJ."""
    v = (s or "").strip().lower()
    if v in _CLEAR_TOKENS:
        return ("clear", None)
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return ("ok", datetime.strptime(v, fmt).strftime("%Y-%m-%d"))
        except ValueError:
            continue
    return ("invalid", None)


def _domain(url: str | None) -> str:
    """Extrahiert die nackte Domain (ohne Schema/www/Pfad), lowercase."""
    if not url:
        return ""
    u = url.strip().lower()
    u = re.sub(r"^https?://", "", u)
    u = re.sub(r"^www\.", "", u)
    return u.split("/")[0].strip()


def _shop_key(shop: str | None, url: str | None) -> str:
    """Normalisierter Dedup-Schlüssel: Domain wenn vorhanden, sonst Shop-Name."""
    return _domain(url) or (shop or "").strip().lower()


def _shop_display(shop: str | None, url: str | None) -> str:
    """Anzeigename: echter Shop-Name, sonst Domain, sonst '?'."""
    s = (shop or "").strip()
    if s and s != "?":
        return s
    return _domain(url) or "?"


def _shop_label(shopmap: dict, shop: str | None, url: str | None) -> str:
    """Konsistenter Shop-Name für die Anzeige. Hat der Eintrag eine URL, wird IMMER der
    kanonische Name aus der shops-Tabelle (per Domain) genommen – sonst die Domain selbst.
    So erscheint derselbe Shop unter EINEM Namen, egal wie die KI ihn pro Nachricht
    geschrieben hat (behebt „Home for Ants"/„HomeForAnts"/„homeforants.de"). Ohne URL
    bleibt der geparste Name, sonst '?'."""
    dom = _domain(url)
    if dom:
        return shopmap.get(dom) or dom
    s = (shop or "").strip()
    return s if (s and s != "?") else "?"


# Echte Rabattcodes: kurzes Token ohne Leerzeichen, Links oder Markdown
_CODE_RE = re.compile(r"[\w\-.%!€$+&]{2,32}")      # ohne * und # (kein Markdown in Bot-Antworten)
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
# Domain-Erkennung für Codes. Eine Liste von Endungen ist nie vollständig (.cc, .dev, .zip …),
# deshalb gilt für Codes mit Punkt: nur ohne Kleinbuchstaben (SAVE.IT, ANT.SALE, FREE.TO ja;
# Evil.co, shop.dev, Min.Bestellwert nein). Zusätzlich bleiben großgeschriebene Codes mit
# gängiger Domain-Endung verboten (SAVE10.DE, SHOP.COM).
_TLDS = ("com|de|at|ch|li|net|org|eu|io|info|biz|shop|store|online|site|app|link|xyz|top|"
         "ly|gg|ru|cn|nl|fr|pl|cz|uk|tk|ml|ga|cf|gq")
_DOMAIN_RE = re.compile(r"(?i)\b(?:[\w-]+\.)+(?:" + _TLDS + r")\b(?:/\S*)?")     # evil.com, SAVE10.DE
# Freitext (Rabatt, Mindestbestellwert): Domains mit gängiger oder oft missbrauchter Endung
# entfernen – aber normale Wörter wie „25.Oktober“ oder „1.Bestellung“ stehen lassen.
_TEXT_TLDS = (_TLDS + "|it|to|me|co|us|be|es|cc|dev|zip|mov|club|live|life|fun|lol|buzz|win|vip|"
              "work|page|pw|ws|sh|so|bio|gift|sale|deals|click|cam|icu|su|tv|ai|gl|ink|pro|xn--[a-z0-9-]+")
_TEXT_DOMAIN = r"\b(?:[\w-]+\.)+(?:" + _TEXT_TLDS + r")\b(?::\d+)?(?:/\S*)?"
_URL_MD_RE = re.compile(r"(?i)https?://\S+|www\.\S+|" + _TEXT_DOMAIN + r"|[\[\]()<>`*_~|#]")
_ZW = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad"))      # unsichtbare Zeichen


def _code_ok(code: str) -> bool:
    """Plausibler Rabattcode: kurzes Token, kein Markdown, keine Domain."""
    if not code or not _CODE_RE.fullmatch(code) or _DOMAIN_RE.search(code):
        return False
    return "." not in code or not any(ch.islower() for ch in code)


def _plain(v) -> str:
    """Freitext (Rabatt, Mindestbestellwert) ohne Links/Markdown, kurz."""
    t = unicodedata.normalize("NFKC", str(v or "")[:500]).translate(_ZW)
    t = t.replace("\u3002", ".").replace("\uff61", ".")         # „。“/„｡“ als Punkt behandeln
    return " ".join(_URL_MD_RE.sub(" ", t).split())[:40]


_PLACEHOLDER = {"?", "unbekannt", "unknown", "shopname", "shop", "n/a", "-", "none", ""}


def _name_domain(revmap: dict, shop: str | None) -> str:
    """Shopname ohne URL → Domain: shops-Tabelle (Name), shop_mapping.csv, Aliase."""
    s = (shop or "").strip()
    if s.casefold() in _PLACEHOLDER:
        return ""
    hit = revmap.get(s.casefold())
    if hit:
        return hit
    m = mapping_get(s)
    if m and "." in m and " " not in m:
        return _domain(m)
    c = clean_shop_name(s)
    if c in SHOP_ALIASES.values() or (c != s and "." in c and " " not in c):
        return _domain(c)
    return ""


def _canon_domain(revmap: dict, shop: str | None, url: str | None) -> str:
    return _domain(clean_shop_name(_domain(url))) if url else _name_domain(revmap, shop)


def _state(row, today: str, cutoff: str) -> str:
    """Gibt 'valid' | 'expired' | 'invalid' anhand Override + Datum + Alter."""
    ov = row["status_override"]
    if ov == "invalid":
        return "invalid"
    if ov == "valid":
        return "valid"
    if row["is_permanent"]:
        return "valid"
    vu = row["valid_until"]
    if vu:
        return "valid" if vu >= today else "expired"
    # Kein Enddatum: anhand Alter der Quellnachricht
    md = (row["message_date"] or "")[:10]
    if md and md < cutoff:
        return "expired"
    return "valid"


_MAX_PARSE_TRIES = 3   # KI-Fehler: so oft erneut versuchen, dann Nachricht überspringen

class DiscountCodesCog(commands.Cog, name="DiscountCodes"):

    def __init__(self, bot: discord.Bot):
        self.bot = bot
        self._backfill_done = False
        self._lock = asyncio.Lock()   # serialisiert Backfill/Live-Verarbeitung
        # Nachrichtenakkumulation: geteilte Codes/Nachfolge-Infos desselben Users
        # zusammenführen (gleiche Wartezeit wie beim Review-Bot, ACCUMULATION_DELAY).
        self._acc_buffer: dict[int, list[discord.Message]] = {}
        self._acc_tasks:  dict[int, asyncio.Task]          = {}
        # KI-Fehlversuche je Anker-Nachricht: erst nach _MAX_PARSE_TRIES als gescannt markieren
        self._parse_fails: dict[str, int] = {}

    # ── Verarbeitung ───────────────────────────────────────────────────────────
    async def _is_scanned(self, message_id: str) -> bool:
        rows = await execute_db(
            self.bot, "SELECT 1 FROM discount_scanned WHERE message_id=?",
            (message_id,), fetch=True,
        )
        return bool(rows)

    async def _collect_images(self, msg: discord.Message) -> list[tuple[bytes, str]]:
        """
        Lädt bis zu DISCOUNT_VISION_MAX_IMAGES Bild-Anhänge (≤ Größenlimit) als
        (rohe Bytes, media_type). Nur Datei-Anhänge, keine verlinkten Bilder.
        Bei deaktiviertem Feature oder Fehlern → leere Liste.
        """
        if not DISCOUNT_VISION_ENABLED:
            return []
        images: list[tuple[bytes, str]] = []
        for att in msg.attachments:
            if len(images) >= DISCOUNT_VISION_MAX_IMAGES:
                break
            fn  = att.filename.lower()
            ext = ("." + fn.rsplit(".", 1)[-1]) if "." in fn else ""
            media = _IMAGE_MIME.get(ext)
            if not media:
                continue
            if att.size and att.size > DISCOUNT_VISION_MAX_BYTES:
                logger.info(f"🏷️ Bild übersprungen (zu groß, {att.size} B): {att.filename}")
                continue
            try:
                images.append((await att.read(), media))
            except Exception as e:
                logger.warning(f"🏷️ Bild-Download fehlgeschlagen ({att.filename}): {e}")
        return images

    async def _fill_shop(self, shop: str, url: str, author: str) -> tuple[str, str]:
        """Shop/URL ergänzen statt '?': 1) Name → Domain (shops-Tabelle,
        shop_mapping.csv), 2) Autor hat bisher nur Codes EINES Shops gepostet
        (typisch für Shop-Betreiber) → dieser Shop."""
        shop = (shop or "").strip()
        if shop.casefold() in _PLACEHOLDER:
            shop = ""
        url = (url or "").strip()
        if url:
            return shop, url
        revmap = await self._revmap()
        dom = _name_domain(revmap, shop)
        if not dom and author:
            rows = await execute_db(
                self.bot,
                "SELECT shop, shop_url FROM discount_codes WHERE author=? AND shop_url<>''",
                (author,), fetch=True) or []
            doms = {_domain(r["shop_url"]) for r in rows}
            if len(doms) == 1 and len(rows) >= 2:
                dom = doms.pop()
                shop = shop or rows[0]["shop"]
                logger.info("🏷️ Shop über Autor ergänzt: %s → %s", author, dom)
        if dom:
            return shop or dom, ensure_url_scheme(dom)
        return shop, ""

    async def _shop_filter(self, shop: str) -> tuple[str, list]:
        """SQL-Bedingung für den Shop-Filter der Admin-Befehle: trifft den
        gespeicherten Namen ODER die Domain. So findet "HomeforAnts" auch einen
        Eintrag, der als "homeforants.de" gespeichert ist."""
        s = (shop or "").strip()
        dom = _domain(s) if ("." in s and " " not in s) else ""
        dom = dom or _name_domain(await self._revmap(), s)
        if dom:
            return " AND (lower(shop)=lower(?) OR lower(shop_url) LIKE ?)", [s, f"%{dom.lower()}%"]
        return " AND lower(shop)=lower(?)", [s]

    async def _revmap(self) -> dict:
        """{shopname (klein): domain} aus der shops-Tabelle."""
        rows = await execute_db(
            self.bot, "SELECT name, url, url_override FROM shops", fetch=True) or []
        out: dict = {}
        for r in rows:
            dom = _domain(r["url_override"] or r["url"])
            if dom and (r["name"] or "").strip():
                out.setdefault(r["name"].strip().casefold(), dom)
        return out

    async def _process_messages(self, messages: list[discord.Message]) -> tuple[int, bool]:
        """
        Schickt den (zusammengeführten) Text und die Bild-Anhänge einer oder
        mehrerer aufeinanderfolgender Nachrichten desselben Users an Haiku und
        speichert gefundene Codes. Die erste Nachricht ist der Anker (message_id,
        Datum, Autor). ALLE übergebenen Nachrichten werden als gescannt markiert.
        Nachrichten ganz ohne Text und ohne verwertbare Bilder lösen keinen
        API-Call aus. Gibt (neue_codes, api_aufgerufen) zurück.
        """
        anchor  = messages[0]
        mid     = str(anchor.id)
        content = "\n".join(
            (m.content or "").strip() for m in messages if (m.content or "").strip()
        )
        # Bilder über alle Nachrichten hinweg sammeln (bis zum Gesamt-Limit).
        images: list[tuple[bytes, str]] = []
        for m in messages:
            if len(images) >= DISCOUNT_VISION_MAX_IMAGES:
                break
            for img in await self._collect_images(m):
                images.append(img)
                if len(images) >= DISCOUNT_VISION_MAX_IMAGES:
                    break
        found   = 0
        api_called = bool(content) or bool(images)

        if api_called:
            date_str = anchor.created_at.strftime("%Y-%m-%d")
            try:
                author_label = " / ".join(x for x in (
                    getattr(anchor.author, "name", ""),
                    getattr(anchor.author, "display_name", "")) if x)
                codes = await asyncio.to_thread(parse_codes, content, date_str, images, author_label)
            except Exception as e:
                tries = self._parse_fails.get(mid, 0) + 1
                self._parse_fails[mid] = tries
                if tries < _MAX_PARSE_TRIES:
                    # nicht als gescannt markieren → nächster Backfill/Neustart versucht es erneut
                    logger.warning("⚠️ Haiku-Parse-Fehler (msg %s, Versuch %d/%d): %s",
                                   mid, tries, _MAX_PARSE_TRIES, e)
                    return 0, api_called
                logger.error("❌ Haiku-Parse-Fehler (msg %s) nach %d Versuchen – übersprungen: %s",
                             mid, tries, e)
                codes = []
            else:
                self._parse_fails.pop(mid, None)

            for c in codes:
                # Plausibilitätsfilter: echte Rabattcodes sind kurze Tokens ohne
                # Leerzeichen. So fliegen KI-Fehlparses wie "KEIN VERSAND" o. Ä. raus.
                _code = (c.get("code") or "").strip()
                if not _code_ok(_code):
                    logger.info("🏷️ Code verworfen (unplausibel): %r", _code)
                    continue
                c["code"] = _code
                # Freitext-Felder säubern: landen später in KI-Antworten (keine Links/Anweisungen)
                c["discount"] = _plain(c.get("discount"))
                c["min_order"] = _plain(c.get("min_order")) or None
                c["valid_from"] = c.get("valid_from") if _DATE_RE.fullmatch(str(c.get("valid_from") or "")) else None
                c["valid_until"] = c.get("valid_until") if _DATE_RE.fullmatch(str(c.get("valid_until") or "")) else None
                c["shop"], c["shop_url"] = await self._fill_shop(
                    c.get("shop", ""), c.get("shop_url", ""), getattr(anchor.author, "name", ""))
                # Kurzlinks (share.google, bit.ly, …) und Google-Weiterleitungen
                # zur echten Shop-Adresse auflösen + Tracking-Parameter entfernen.
                shop_url = c["shop_url"]
                if shop_url:
                    shop_url = await asyncio.to_thread(resolve_shop_url, shop_url)
                await execute_db(
                    self.bot,
                    """INSERT OR IGNORE INTO discount_codes
                       (message_id, shop, shop_url, code, discount, valid_from,
                        valid_until, is_permanent, min_order, message_date, author, author_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        mid, c["shop"], shop_url, c["code"], c["discount"],
                        c["valid_from"], c["valid_until"], 1 if c["permanent"] else 0,
                        c["min_order"], anchor.created_at.strftime("%Y-%m-%d %H:%M"),
                        getattr(anchor.author, "name", ""), str(getattr(anchor.author, "id", "") or ""),
                    ),
                    commit=True,
                )
                found += 1

        for m in messages:
            await execute_db(
                self.bot, "INSERT OR IGNORE INTO discount_scanned (message_id) VALUES (?)",
                (str(m.id),), commit=True,
            )
        return found, api_called

    async def _backfill(self, channel: discord.TextChannel) -> tuple[int, int]:
        """Geht den ganzen Kanal durch, überspringt bereits gescannte Nachrichten."""
        scanned_rows = await execute_db(
            self.bot, "SELECT message_id FROM discount_scanned", fetch=True
        )
        scanned = {r["message_id"] for r in scanned_rows}

        checked = found = 0
        async with self._lock:
            # Nur innerhalb der Aufbewahrungsfrist von discount_scanned (365 Tage) nachlesen –
            # ältere Nachrichten wurden längst verarbeitet und würden sonst erneut an die KI gehen.
            since = datetime.now(timezone.utc) - timedelta(days=360)
            async for msg in channel.history(limit=None, oldest_first=True, after=since):
                if msg.author.bot or str(msg.id) in scanned:
                    continue
                # Backfill verarbeitet historische Nachrichten einzeln – keine
                # Akkumulation nötig (Nachfolge-Infos stehen schon vollständig da).
                f, api_called = await self._process_messages([msg])
                found  += f
                checked += 1
                if api_called:
                    await asyncio.sleep(1.0)   # nur nach echten Haiku-Calls bremsen
        return checked, found

    # ── Events ─────────────────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_ready(self):
        if self._backfill_done:
            return
        if not DISCOUNT_CHANNEL_IDS:
            return  # nicht konfiguriert → Feature inaktiv
        logger.info("🏷️ Rabattcode-Backfill startet… (%d Kanal/Kanäle)", len(DISCOUNT_CHANNEL_IDS))
        total_checked = total_found = 0
        for cid in DISCOUNT_CHANNEL_IDS:
            channel = self.bot.get_channel(cid)
            if not channel:
                logger.warning("⚠️ Rabattcode-Kanal nicht gefunden (ID %s)", cid)
                continue
            checked, found = await self._backfill(channel)
            total_checked += checked
            total_found += found
        self._backfill_done = True
        logger.info(f"🏷️ Rabattcode-Backfill fertig – {total_checked} neue Nachrichten, {total_found} Codes")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return
        if message.channel.id not in DISCOUNT_CHANNEL_IDS:
            return
        if await self._is_scanned(str(message.id)):
            return

        # Nachrichten desselben Users sammeln und erst nach ACCUMULATION_DELAY
        # Sekunden Ruhe zusammengeführt verarbeiten (analog Review-Bot): so werden
        # Nachfolge-Infos ("gilt nur bis morgen", zweiter Code, …) mit erfasst.
        uid = message.author.id
        self._acc_buffer.setdefault(uid, []).append(message)
        if uid in self._acc_tasks:
            self._acc_tasks[uid].cancel()
        self._acc_tasks[uid] = asyncio.create_task(self._flush_accumulation(uid))

    async def _flush_accumulation(self, uid: int) -> None:
        """Wartet ACCUMULATION_DELAY Sekunden, dann alle gesammelten Nachrichten
        des Users zusammengeführt verarbeiten."""
        try:
            await asyncio.sleep(ACCUMULATION_DELAY)
        except asyncio.CancelledError:
            return

        messages = self._acc_buffer.pop(uid, [])
        self._acc_tasks.pop(uid, None)
        if not messages:
            return

        async with self._lock:
            found, _ = await self._process_messages(messages)

        if found:
            anchor = messages[0]
            try:
                await anchor.add_reaction("🏷️")
            except discord.HTTPException:
                pass
            try:
                lang = await get_user_lang(
                    self.bot, anchor.author.id,
                    anchor.guild.id if anchor.guild else None,
                )
                await check_and_grant(self.bot, anchor.author, lang)
            except Exception:
                pass

    # ── Slash Commands ─────────────────────────────────────────────────────────
    @discord.slash_command(
        name="codes",
        description="Show valid discount codes (optionally including expired ones)",
        description_localizations={"de": "Gültige Rabattcodes anzeigen (optional inkl. abgelaufener)"},
    )
    @allowed_channel()
    async def codes(
        self,
        ctx: discord.ApplicationContext,
        show_expired: discord.Option(
            bool, "Also show expired / manually disabled codes", default=False,
            name_localizations={"de": "abgelaufene_anzeigen"},
            description_localizations={"de": "Auch abgelaufene / deaktivierte Codes anzeigen"},
        ),
    ):
        await ctx.defer()
        lang   = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        today  = date.today().isoformat()
        cutoff = (date.today() - timedelta(days=_UNDATED_MAX_AGE_DAYS)).isoformat()

        rows = await execute_db(
            self.bot,
            """SELECT shop, shop_url, code, discount, valid_until, is_permanent,
                      min_order, status_override, message_date
               FROM discount_codes
               ORDER BY shop COLLATE NOCASE, valid_until""",
            fetch=True,
        )

        # Kanonische Shop-Namen je Domain aus der shops-Tabelle (für konsistente Anzeige).
        shop_rows = await execute_db(
            self.bot, "SELECT name, url, url_override FROM shops", fetch=True) or []
        shopmap: dict = {}
        revmap: dict = {}
        for s in shop_rows:
            dom = _domain(s["url_override"] or s["url"])
            if dom and (s["name"] or "").strip():
                shopmap.setdefault(dom, s["name"].strip())
                revmap.setdefault(s["name"].strip().casefold(), dom)

        # Kanonische Domain je Zeile (auch ohne URL über den Namen), damit
        # "Special ants"/"Special Ants" oder "Antdealer shop"/"AntDealer" EIN Shop sind.
        dom_of = {id(r): _canon_domain(revmap, r["shop"], r["shop_url"]) for r in rows}

        def _key(r) -> str:
            return dom_of[id(r)] or (r["shop"] or "").strip().lower()

        # Zustand bestimmen, gültige zuerst, innerhalb davon die NEUESTE Nachricht
        # → Dedup behält den gültigen und aktuellsten Eintrag.
        rank = {"valid": 0, "expired": 1, "invalid": 2}
        enriched = sorted(
            ((_state(r, today, cutoff), r) for r in rows),
            key=lambda t: (t[1]["message_date"] or ""), reverse=True,
        )
        enriched.sort(key=lambda t: (rank[t[0]], _key(t[1])))
        # Alle Zeilen je (Shop, Code), neueste zuerst – zum Auffüllen fehlender
        # Angaben (Rabatt, Mindestbestellwert) aus älteren Nachrichten.
        groups: dict = {}
        for _, r in sorted(((None, r) for r in rows),
                           key=lambda t: t[1]["message_date"] or "", reverse=True):
            groups.setdefault((_key(r), r["code"].lower()), []).append(r)

        def _fill(r, field: str) -> str:
            """Eigener Wert, sonst der neueste Wert desselben Codes. Befristete
            Sonderaktionen (mit Enddatum) füllen keinen dauerhaften Eintrag auf."""
            own = (r[field] or "").strip()
            if own and own != "?":
                return own
            for o in groups.get((_key(r), r["code"].lower()), []):
                v = (o[field] or "").strip()
                if not v or v == "?":
                    continue
                if o["valid_until"] and not r["valid_until"]:
                    continue
                return v
            return own

        seen, items = set(), []
        for state, r in enriched:
            key = (_key(r), r["code"].lower())
            if key in seen:
                continue
            seen.add(key)
            items.append((state, r))

        if not show_expired:
            items = [(s, r) for s, r in items if s == "valid"]

        if not items:
            await ctx.followup.send(l10n.get("discount_list_empty", lang))
            return

        lines = [l10n.get("discount_list_header", lang, count=len(items))]
        for state, r in items:
            if state == "invalid":
                marker, validity = "🚫 ", l10n.get("discount_invalid", lang)
            elif state == "expired":
                marker = "⌛ "
                validity = (
                    l10n.get("discount_expired", lang, date=_fmt_date(r["valid_until"]))
                    if r["valid_until"] else l10n.get("discount_expired_old", lang)
                )
            else:  # valid
                marker = ""
                if r["status_override"] == "valid":
                    validity = l10n.get("discount_forced_valid", lang)
                elif r["is_permanent"]:
                    validity = l10n.get("discount_perm", lang)
                elif r["valid_until"]:
                    validity = l10n.get("discount_until", lang, date=_fmt_date(r["valid_until"]))
                else:
                    validity = l10n.get("discount_open", lang)

            min_part = (
                l10n.get("discount_min_order", lang, min_order=_fill(r, "min_order"))
                if _fill(r, "min_order") else ""
            )
            entry = l10n.get(
                "discount_entry", lang,
                marker=marker,
                shop=(shopmap.get(dom_of[id(r)]) or dom_of[id(r)]
                      or _shop_label(shopmap, r["shop"], r["shop_url"])),
                code=r["code"], discount=_fill(r, "discount") or "?",
                validity=validity, min_part=min_part,
            )
            if r["shop_url"]:
                entry += f"\n<{ensure_url_scheme(r['shop_url'])}>"
            elif dom_of[id(r)]:
                entry += f"\n<{ensure_url_scheme(dom_of[id(r)])}>"
            lines.append(entry)

        await send_embeds(ctx, "\n".join(lines))

    @discord.slash_command(
        name="codes_set",
        description="🔒 [Admin] Mark a code as valid / invalid / automatic",
        description_localizations={"de": "🔒 [Admin] Code als gültig / ungültig / automatisch markieren"},
    )
    @admin_or_manage_messages()
    @allowed_channel()
    async def codes_set(
        self,
        ctx: discord.ApplicationContext,
        code: discord.Option(str, "The discount code", description_localizations={"de": 'Der Rabattcode', "en-US": 'The discount code'}, required=True),
        status: discord.Option(
            str, "valid = always valid, invalid = always invalid, auto = by date",
            choices=[
                discord.OptionChoice(name="valid", value="valid", name_localizations={"de": "gültig", "en-US": "valid"}),
                discord.OptionChoice(name="invalid", value="invalid", name_localizations={"de": "ungültig", "en-US": "invalid"}),
                discord.OptionChoice(name="auto", value="auto", name_localizations={"de": "automatisch", "en-US": "auto"}),
            ], required=True,
            description_localizations={"de": "valid = immer gültig, invalid = immer ungültig, auto = nach Datum"},
        ),
        shop: discord.Option(str, "Limit to this shop (optional)", description_localizations={"de": 'Auf diesen Shop begrenzen (optional)', "en-US": 'Limit to this shop (optional)'}, required=False, default=None),
    ):
        await ctx.defer(ephemeral=True)
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)

        override = None if status == "auto" else status
        params: list = [override, code.strip()]
        query = "UPDATE discount_codes SET status_override=? WHERE lower(code)=lower(?)"
        if shop:
            cond, args = await self._shop_filter(shop)
            query += cond
            params.extend(args)

        rc = await execute_db(self.bot, query, tuple(params), commit=True)
        if not rc:
            await ctx.followup.send(l10n.get("discount_set_none", lang, code=code), ephemeral=True)
            return

        status_word = l10n.get(f"discount_set_state_{status}", lang)
        await ctx.followup.send(
            l10n.get("discount_set_done", lang, count=rc, code=code, status=status_word),
            ephemeral=True,
        )
        logger.info(f"🏷️ codes_set: '{code}' (shop={shop or '*'}) → {override} ({rc} Zeilen) von {ctx.author.id}")

    @discord.slash_command(
        name="codes_date",
        description="🔒 [Admin] Adjust the valid-until (and optional valid-from) date of a code",
        description_localizations={"de": "🔒 [Admin] Gültig-bis- (und optional Gültig-ab-) Datum eines Codes anpassen"},
    )
    @admin_or_manage_messages()
    @allowed_channel()
    async def codes_date(
        self,
        ctx: discord.ApplicationContext,
        code: discord.Option(str, "The discount code", description_localizations={"de": 'Der Rabattcode', "en-US": 'The discount code'}, required=True),
        until: discord.Option(
            str, "Valid until: YYYY-MM-DD or DD.MM.YYYY (use '-' to clear)",
            name_localizations={"de": "gueltig_bis"},
            description_localizations={"de": "Gültig bis: JJJJ-MM-TT oder TT.MM.JJJJ ('-' zum Löschen)"},
            required=True,
        ),
        valid_from: discord.Option(
            str, "Optional valid from: YYYY-MM-DD or DD.MM.YYYY (use '-' to clear)",
            name_localizations={"de": "gueltig_ab"},
            description_localizations={"de": "Optional gültig ab: JJJJ-MM-TT oder TT.MM.JJJJ ('-' zum Löschen)"},
            required=False, default=None,
        ),
        shop: discord.Option(str, "Limit to this shop (optional)", description_localizations={"de": 'Auf diesen Shop begrenzen (optional)', "en-US": 'Limit to this shop (optional)'}, required=False, default=None),
    ):
        await ctx.defer(ephemeral=True)
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)

        set_parts: list[str] = []
        params: list = []
        changes: list[str] = []

        u_kind, u_val = _parse_date_arg(until)
        if u_kind == "invalid":
            await ctx.followup.send(l10n.get("discount_date_invalid", lang, value=until), ephemeral=True)
            return
        set_parts.append("valid_until=?")
        params.append(u_val)
        changes.append(
            l10n.get("discount_date_until_set", lang, date=_fmt_date(u_val)) if u_val
            else l10n.get("discount_date_until_cleared", lang)
        )

        if valid_from is not None:
            f_kind, f_val = _parse_date_arg(valid_from)
            if f_kind == "invalid":
                await ctx.followup.send(l10n.get("discount_date_invalid", lang, value=valid_from), ephemeral=True)
                return
            set_parts.append("valid_from=?")
            params.append(f_val)
            changes.append(
                l10n.get("discount_date_from_set", lang, date=_fmt_date(f_val)) if f_val
                else l10n.get("discount_date_from_cleared", lang)
            )

        query = f"UPDATE discount_codes SET {', '.join(set_parts)} WHERE lower(code)=lower(?)"
        params.append(code.strip())
        if shop:
            cond, args = await self._shop_filter(shop)
            query += cond
            params.extend(args)

        rc = await execute_db(self.bot, query, tuple(params), commit=True)
        if not rc:
            await ctx.followup.send(l10n.get("discount_set_none", lang, code=code), ephemeral=True)
            return

        await ctx.followup.send(
            l10n.get("discount_date_done", lang, count=rc, code=code, changes="; ".join(changes)),
            ephemeral=True,
        )
        logger.info(f"🏷️ codes_date: '{code}' (shop={shop or '*'}) → {'; '.join(changes)} ({rc} Zeilen) von {ctx.author.id}")

    @discord.slash_command(
        name="codes_edit",
        description="🔒 [Admin] Adjust ANY field of a discount code",
        description_localizations={"de": "🔒 [Admin] Beliebige Felder eines Rabattcodes anpassen"},
    )
    @admin_or_manage_messages()
    @allowed_channel()
    async def codes_edit(
        self,
        ctx: discord.ApplicationContext,
        code: discord.Option(
            str, "The discount code to edit (target)",
            description_localizations={"de": "Der zu bearbeitende Rabattcode (Ziel)"},
            required=True),
        shop: discord.Option(
            str, "Only edit rows of this shop (target filter, optional)",
            description_localizations={"de": "Nur Einträge dieses Shops bearbeiten (Ziel-Filter, optional)"},
            required=False, default=None),
        new_code: discord.Option(
            str, "Rename the code",
            name_localizations={"de": "neuer_code"},
            description_localizations={"de": "Code umbenennen"},
            required=False, default=None),
        new_shop: discord.Option(
            str, "Set shop name ('-' to clear)",
            name_localizations={"de": "neuer_shop"},
            description_localizations={"de": "Shop-Namen setzen ('-' zum Leeren)"},
            required=False, default=None),
        url: discord.Option(
            str, "Set shop URL ('-' to clear)",
            name_localizations={"de": "shop_url"},
            description_localizations={"de": "Shop-URL setzen ('-' zum Leeren)"},
            required=False, default=None),
        discount: discord.Option(
            str, "Set discount text, e.g. '10%' ('-' to clear)",
            name_localizations={"de": "rabatt"},
            description_localizations={"de": "Rabatt-Text setzen, z.B. '10%' ('-' zum Leeren)"},
            required=False, default=None),
        min_order: discord.Option(
            str, "Set minimum order value ('-' to clear)",
            name_localizations={"de": "mindestbestellwert"},
            description_localizations={"de": "Mindestbestellwert setzen ('-' zum Leeren)"},
            required=False, default=None),
        valid_from: discord.Option(
            str, "Valid from: YYYY-MM-DD or DD.MM.YYYY ('-' to clear)",
            name_localizations={"de": "gueltig_ab"},
            description_localizations={"de": "Gültig ab: JJJJ-MM-TT oder TT.MM.JJJJ ('-' zum Löschen)"},
            required=False, default=None),
        valid_until: discord.Option(
            str, "Valid until: YYYY-MM-DD or DD.MM.YYYY ('-' to clear)",
            name_localizations={"de": "gueltig_bis"},
            description_localizations={"de": "Gültig bis: JJJJ-MM-TT oder TT.MM.JJJJ ('-' zum Löschen)"},
            required=False, default=None),
        permanent: discord.Option(
            bool, "Mark as permanent (no expiry)",
            name_localizations={"de": "dauerhaft"},
            description_localizations={"de": "Als dauerhaft markieren (kein Ablauf)"},
            required=False, default=None),
        status: discord.Option(
            str, "valid = always, invalid = never, auto = by date",
            name_localizations={"de": "status"},
            choices=[
                discord.OptionChoice(name="valid", value="valid", name_localizations={"de": "gültig", "en-US": "valid"}),
                discord.OptionChoice(name="invalid", value="invalid", name_localizations={"de": "ungültig", "en-US": "invalid"}),
                discord.OptionChoice(name="auto", value="auto", name_localizations={"de": "automatisch", "en-US": "auto"}),
            ], required=False, default=None,
            description_localizations={"de": "gültig = immer, ungültig = nie, automatisch = nach Datum"}),
    ):
        """Passt beliebige Felder eines Codes an. Nur angegebene Optionen werden
        geändert; Textfelder mit `-` leeren. Ziel = <code> (+ optional <shop>)."""
        await ctx.defer(ephemeral=True)
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)

        set_parts: list[str] = []
        params: list = []
        changes: list[str] = []
        cleared = l10n.get("discount_edit_cleared", lang)

        def _lbl(key: str) -> str:
            return l10n.get(key, lang)

        if new_shop is not None:
            v = new_shop.strip()
            val = "" if v.lower() in _CLEAR_TOKENS else v
            set_parts.append("shop=?"); params.append(val)
            changes.append(f"• {_lbl('discount_field_shop')}: {val or cleared}")
        if url is not None:
            v = url.strip()
            val = "" if v.lower() in _CLEAR_TOKENS else ensure_url_scheme(v)
            set_parts.append("shop_url=?"); params.append(val)
            changes.append(f"• {_lbl('discount_field_url')}: {val or cleared}")
        if discount is not None:
            v = discount.strip()
            val = "" if v.lower() in _CLEAR_TOKENS else v
            set_parts.append("discount=?"); params.append(val)
            changes.append(f"• {_lbl('discount_field_discount')}: {val or cleared}")
        if min_order is not None:
            v = min_order.strip()
            val = None if v.lower() in _CLEAR_TOKENS else v
            set_parts.append("min_order=?"); params.append(val)
            changes.append(f"• {_lbl('discount_field_min_order')}: {val or cleared}")
        if valid_from is not None:
            k, val = _parse_date_arg(valid_from)
            if k == "invalid":
                await ctx.followup.send(l10n.get("discount_date_invalid", lang, value=valid_from), ephemeral=True)
                return
            set_parts.append("valid_from=?"); params.append(val)
            changes.append(f"• {_lbl('discount_field_valid_from')}: {_fmt_date(val) or cleared}")
        if valid_until is not None:
            k, val = _parse_date_arg(valid_until)
            if k == "invalid":
                await ctx.followup.send(l10n.get("discount_date_invalid", lang, value=valid_until), ephemeral=True)
                return
            set_parts.append("valid_until=?"); params.append(val)
            changes.append(f"• {_lbl('discount_field_valid_until')}: {_fmt_date(val) or cleared}")
        if permanent is not None:
            set_parts.append("is_permanent=?"); params.append(1 if permanent else 0)
            changes.append(f"• {_lbl('discount_field_permanent')}: {'✅' if permanent else '❌'}")
        if status is not None:
            override = None if status == "auto" else status
            set_parts.append("status_override=?"); params.append(override)
            changes.append(f"• {_lbl('discount_field_status')}: {l10n.get(f'discount_set_state_{status}', lang)}")
        if new_code is not None and new_code.strip():
            nc = new_code.strip()
            set_parts.append("code=?"); params.append(nc)
            changes.append(f"• {_lbl('discount_field_code')}: `{nc}`")

        if not set_parts:
            await ctx.followup.send(l10n.get("discount_edit_nothing", lang), ephemeral=True)
            return

        query = f"UPDATE discount_codes SET {', '.join(set_parts)} WHERE lower(code)=lower(?)"
        params.append(code.strip())
        if shop:
            cond, args = await self._shop_filter(shop)
            query += cond
            params.extend(args)

        try:
            rc = await execute_db(self.bot, query, tuple(params), commit=True)
        except Exception as e:
            logger.warning(f"🏷️ codes_edit fehlgeschlagen für '{code}': {e}")
            await ctx.followup.send(l10n.get("discount_edit_conflict", lang, code=code), ephemeral=True)
            return

        if not rc:
            await ctx.followup.send(l10n.get("discount_set_none", lang, code=code), ephemeral=True)
            return

        await ctx.followup.send(
            l10n.get("discount_edit_done", lang, count=rc, code=code, changes="\n".join(changes)),
            ephemeral=True,
        )
        logger.info(f"🏷️ codes_edit: '{code}' (shop={shop or '*'}) → {len(changes)} Felder ({rc} Zeilen) von {ctx.author.id}")

    @discord.slash_command(
        name="codes_rescan",
        description="🔒 [Admin] Scan the discount channel for new messages",
        description_localizations={"de": "🔒 [Admin] Rabattcode-Kanal nach neuen Nachrichten scannen"},
    )
    @admin_or_manage_messages()
    @allowed_channel()
    async def codes_rescan(self, ctx: discord.ApplicationContext):
        """Inkrementeller Scan: bereits gescannte Nachrichten werden übersprungen."""
        await ctx.defer(ephemeral=True)
        lang     = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        channels = [c for c in (self.bot.get_channel(cid) for cid in DISCOUNT_CHANNEL_IDS) if c]
        if not channels:
            await ctx.followup.send(l10n.get("discount_channel_missing", lang), ephemeral=True)
            return

        await ctx.followup.send(l10n.get("discount_rescan_start", lang), ephemeral=True)
        checked = found = 0
        for channel in channels:
            c, f = await self._backfill(channel)
            checked += c
            found   += f
        await ctx.followup.send(
            l10n.get("discount_rescan_done", lang, scanned=checked, codes=found),
            ephemeral=True,
        )


def setup(bot: discord.Bot):
    bot.add_cog(DiscountCodesCog(bot))
