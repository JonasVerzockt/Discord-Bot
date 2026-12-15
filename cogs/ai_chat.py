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
cogs/ai_chat.py – Discord-Cog für den KI-Chat-Bot.

Reagiert auf:
  - @-Erwaehnung des Bots im konfigurierten AI_CHAT_CHANNEL_IDS

Konversations-Fortsetzung:
  Wenn ein User auf eine Bot-Antwort antwortet (Discord-Reply), wird die
  gespeicherte Konversations-Historie geladen und weitergefuehrt.
  Die KI "erinnert sich" an den Gespraechskontext bis zur TTL-Grenze.

Slash-Commands:
  /ai_status  – Zeigt globales + eigenes Tagesbudget (ephemeral)
  /ai_reset   – (Admin) Budget eines Users oder global zurücksetzen
  /ai_budget  – (nur Betreiber, BOARD_OWNER_ID) Status, Gutschriften, globale Limits einmalig erhöhen
"""

import asyncio
import logging

import discord
from discord.ext import commands, tasks

from utils.timez import align_delay_seconds

import config as cfg
from utils.localization import l10n, get_user_lang
from cogs.server_settings import allowed_channel
from utils.achievements import check_and_grant
from utils.ai_chat import (
    chat,
    chunk_discord,
    cleanup_expired_conversations,
    count_input_tokens,
    get_budget_status,
    get_user_model,
    list_available_models,
    load_conversation,
    load_conversation_model,
    prices_for,
    save_conversation,
    set_user_model,
)
from utils.sheets_shop_data import refresh as refresh_shop_data

logger = logging.getLogger(__name__)


# ── Hilfsfunktion für Budget-Fortschrittsbalken ──────────────────────────────

_MAX_TEXT_TOTAL  = 30_000        # Bytes Textanhänge je Nachricht (einzeln max. 10 KB)
_MAX_IMAGES      = 4             # Bilder je Nachricht
_MAX_IMAGE_BYTES = 8_000_000     # Bilder je Nachricht zusammen (einzeln max. 4 MB)

def _bar(pct: float, width: int = 10) -> str:
    """Erzeugt einen einfachen Textfortschrittsbalken."""
    filled = round(min(100.0, max(0.0, pct)) / 100 * width)
    return "█" * filled + "░" * (width - filled)


# ── Modell-Auswahl (Dropdown) ─────────────────────────────────────────────────
# Reihenfolge: billig -> teuer. Farbe signalisiert die Kostenstufe.
# tier_key/desc_key sind l10n-Schluessel (uebersetzt in de/en/eo).
AI_MODELS = [
    {"id": "claude-haiku-5-5",  "label": "Haiku 5.5",  "emoji": "🟢",
     "tier_key": "ai_tier_very_cheap",     "desc_key": "ai_model_desc_haiku"},
    {"id": "claude-sonnet-5-5", "label": "Sonnet 5.5", "emoji": "🟡",
     "tier_key": "ai_tier_cheap",          "desc_key": "ai_model_desc_sonnet"},
    {"id": "claude-opus-5-5",   "label": "Opus 5.5",   "emoji": "🟠",
     "tier_key": "ai_tier_expensive",      "desc_key": "ai_model_desc_opus"},
    {"id": "claude-fable-5-1",  "label": "Fable 5.1",  "emoji": "🔴",
     "tier_key": "ai_tier_very_expensive", "desc_key": "ai_model_desc_fable"},
]
_AI_MODELS_BY_ID = {m["id"]: m for m in AI_MODELS}


def _resolve_model_meta(model_id: str) -> dict:
    """Registry-Eintrag zu einem Modell. Familien-Fallback fuer .env-Werte, die
    nicht exakt einer der vier IDs entsprechen (z. B. aeltere Sonnet-Version)."""
    if model_id in _AI_MODELS_BY_ID:
        return _AI_MODELS_BY_ID[model_id]
    m = (model_id or "").lower()
    for key, mid in (("fable", "claude-fable-5-1"), ("opus", "claude-opus-5-5"),
                     ("sonnet", "claude-sonnet-5-5"), ("haiku", "claude-haiku-5-5")):
        if key in m:
            return _AI_MODELS_BY_ID[mid]
    return AI_MODELS[0]  # Fallback: guenstigstes Modell


def retry_hint_key(result: dict) -> str:
    """Hinweis nach Budget-Stopp: beim Monatslimit nicht „morgen“, sondern „ab dem 1.“."""
    return {"month": "ai_budget_retry_hint_month", "year": "ai_budget_retry_hint_year"}.get(
        result.get("budget_scope"), "ai_budget_retry_hint")


def _model_footer(model_id: str, lang: str) -> str:
    """Footer-Baustein: 'Modellname · 🟡 Kostenstufe'."""
    meta = _resolve_model_meta(model_id)
    return f"🤖 {meta['label']} · {meta['emoji']} {l10n.get(meta['tier_key'], lang)}"


def _model_price_overview(lang: str) -> str:
    """Übersicht aller Modelle mit Kostenstufe und Preis (pro Mio. Tokens),
    sortiert billig->teuer. Wird bei Budget-Überschreitung angezeigt."""
    lines = [l10n.get("ai_budget_overview_header", lang)]
    for m in AI_MODELS:
        p_in, p_out = prices_for(m["id"])
        lines.append(
            f"{m['emoji']} {m['label']} — {l10n.get(m['tier_key'], lang)}: "
            f"${p_in * 1_000_000:g}/${p_out * 1_000_000:g}"
        )
    return "\n".join(lines)


class ModelSelectView(discord.ui.View):
    """Loeschendes Dropdown zur Modellwahl (nur der Fragesteller darf waehlen).

    Vorauswahl = zuletzt gewaehltes Modell des Users bzw. .env-Standard. Nach
    ``timeout`` Sekunden ohne Auswahl loest der Aufrufer automatisch mit der
    Vorauswahl aus (``chosen`` bleibt = preselect)."""

    def __init__(self, author_id: int, preselect_id: str, lang: str, timeout: float = 60,
                 available: "set[str] | None" = None):
        super().__init__(timeout=timeout)
        self.author_id = author_id
        self.lang = lang
        # Nur Registry-Modelle zeigen, die der API-Key wirklich freigeschaltet hat.
        # available=None (Abruf fehlgeschlagen) -> fail open: alle zeigen.
        shown = [m for m in AI_MODELS if not available or m["id"] in available] or AI_MODELS
        pre_meta = _resolve_model_meta(preselect_id)
        if available and pre_meta["id"] not in available:
            pre_meta = shown[0]
        # Timeout-Default: konfigurierte/zuletzt gewaehlte Wahl, sofern verfuegbar,
        # sonst erstes verfuegbares Modell.
        self.chosen = (
            preselect_id if (not available or preselect_id in available) else shown[0]["id"]
        )
        select = discord.ui.Select(
            placeholder=l10n.get("ai_model_picker_placeholder", lang),
            min_values=1, max_values=1,
        )
        # Kein Discord-'default' setzen: eine bereits vorausgewaehlte Option loest
        # beim Anklicken KEIN Event aus (man muesste sonst 60 s warten). Stattdessen
        # die Vorauswahl nur mit ⭐ hervorheben – jeder Klick loest dann sofort aus.
        # Zusaetzlich das empfohlene Modell (unabhaengig von der Vorauswahl) mit 👍.
        hint     = l10n.get("ai_model_preselect_hint", lang)
        rec_hint = l10n.get("ai_model_recommended_hint", lang)
        rec_id   = cfg.AI_CHAT_RECOMMENDED_MODEL
        for m in shown:
            label = f"{m['label']} · {l10n.get(m['tier_key'], lang)}"
            marks = []
            if m["id"] == pre_meta["id"]:
                marks.append(f"⭐ {hint}")
            if rec_id and m["id"] == rec_id:
                marks.append(f"👍 {rec_hint}")
            if marks:
                label += " · " + " · ".join(marks)
            select.add_option(
                label=label,
                value=m["id"],
                description=l10n.get(m["desc_key"], lang),
                emoji=m["emoji"],
                default=False,
            )
        select.callback = self._on_select
        self._select = select
        self.add_item(select)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                l10n.get("ai_model_not_yours", self.lang), ephemeral=True
            )
            return False
        return True

    async def _on_select(self, interaction: discord.Interaction) -> None:
        self.chosen = self._select.values[0]
        try:
            await interaction.response.defer()
        except Exception:
            pass
        self.stop()


# ── Cog ───────────────────────────────────────────────────────────────────────

class AiChatCog(commands.Cog):
    """
    KI-Chat-Bot mit Budget-Kontrolle und
    Konversations-Unterstuetzung via Discord-Replies.
    """

    def __init__(self, bot: discord.Bot) -> None:
        self.bot = bot
        # Menge der fuer den API-Key verfuegbaren Modelle (None = noch nicht geprueft
        # bzw. Abruf fehlgeschlagen -> Dropdown zeigt fail-open alle 4).
        self._available_models: "set[str] | None" = None
        self._models_checked = False  # Einmal-Guard fuer on_ready
        # ai_chat_budget / ai_chat_history werden zentral in utils/db.py:init_db() angelegt.
        # Hintergrundtasks starten
        self.cleanup_loop.start()
        self.shop_data_loop.start()
        self.credit_notice_loop.start()
        logger.info("✅ AiChatCog geladen")

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """Einmalig die vom API-Key freigeschalteten Modelle abrufen, damit das
        Dropdown nicht verfuegbare Modelle ausblendet (statt erst beim Absenden zu
        scheitern). py-cord ruft KEIN async cog_load -> daher hier via on_ready.
        Schlaegt der Abruf fehl, bleibt es bei 'alle zeigen' (fail open)."""
        if self._models_checked:
            return
        self._models_checked = True
        try:
            self._available_models = await list_available_models()
            if self._available_models is not None:
                usable = [m["label"] for m in AI_MODELS if m["id"] in self._available_models]
                logger.info(f"🤖 [AI-Chat] Verfügbare Modelle im Dropdown: {', '.join(usable) or '—'}")
        except Exception as e:
            logger.warning(f"[AI-Chat] Modell-Verfügbarkeit nicht ermittelbar: {e}")
            self._available_models = None
        # Token-Check aller pro-Anfrage mitgeschickten Bestandteile
        await self._log_token_report()

    async def _log_token_report(self) -> None:
        """Loggt beim Start die exakte Token-Anzahl der pro Anfrage mitgeschickten
        Bestandteile: System-Prompt je Sprache + aktueller Shop-Block (via
        count_tokens; Basis-Envelope wird abgezogen). Nur zur Überwachung."""
        from utils.sheets_shop_data import get_cached_block
        model = cfg.AI_CHAT_MODEL
        dummy = [{"role": "user", "content": "."}]

        async def _tok(system: str) -> str:
            try:
                n = await count_input_tokens(model, system, dummy)
                return str(n - base) if n is not None else "?"
            except Exception:
                return "?"

        try:
            base = await count_input_tokens(model, "", dummy) or 0
        except Exception:
            base = 0

        parts = [f"System-Prompt[{lang}]={await _tok(p)}"
                 for lang, p in cfg.AI_CHAT_SYSTEM_PROMPTS.items()]
        block = get_cached_block()
        if block:
            parts.append(f"Shop-Block={await _tok(block)}")
        parts.append(
            f"(Verlauf bis {cfg.AI_CHAT_MAX_HISTORY_TURNS} Runden, "
            f"Output max {cfg.AI_CHAT_MAX_OUTPUT_TOKENS})"
        )
        logger.info("🔢 [AI-Chat] Token-Check (Modell %s): %s", model, " · ".join(parts))

    def cog_unload(self) -> None:
        self.cleanup_loop.cancel()
        self.shop_data_loop.cancel()
        self.credit_notice_loop.cancel()

    # ── Hintergrundtask: PN, wenn eine Gutschrift verbraucht ist ─────────────

    @tasks.loop(minutes=5)
    async def credit_notice_loop(self) -> None:
        try:
            await self.send_credit_notices()
        except Exception as e:                       # Schleife darf nicht sterben
            logger.error("🤖 [AI-Chat] Gutschrift-PNs fehlgeschlagen: %s", e, exc_info=True)

    async def send_credit_notices(self) -> int:
        """Schickt je verbrauchter Gutschrift einmal eine PN (auch bei gesperrten DMs als erledigt markiert)."""
        from utils.ai_chat import credits_used_up_unnotified, mark_credit_notified
        sent = 0
        for c in await asyncio.to_thread(credits_used_up_unnotified):
            try:
                user = self.bot.get_user(int(c["user_id"])) or await self.bot.fetch_user(int(c["user_id"]))
                lang = await get_user_lang(self.bot, c["user_id"], None)
                await user.send(l10n.get("ai_credit_used_dm", lang, amount=c["amount_usd"]))
                sent += 1
            except (discord.Forbidden, discord.NotFound) as e:
                logger.info("🤖 [AI-Chat] Gutschrift-PN an %s nicht möglich: %s", c["user_id"], e)
            except Exception as e:                   # vorübergehend → beim nächsten Lauf erneut
                logger.warning("🤖 [AI-Chat] Gutschrift-PN an %s fehlgeschlagen, neuer Versuch: %s",
                               c["user_id"], e)
                continue
            await asyncio.to_thread(mark_credit_notified, c["id"])
        return sent

    @credit_notice_loop.before_loop
    async def _before_credit_notice(self) -> None:
        await self.bot.wait_until_ready()

    # ── Hintergrundtask: abgelaufene Konversationen löschen ──────────────────

    @tasks.loop(hours=6)
    async def cleanup_loop(self) -> None:
        try:
            deleted = await asyncio.to_thread(cleanup_expired_conversations)
            if deleted:
                logger.info(f"🤖 [AI-Chat] Cleanup: {deleted} abgelaufene Konversationen gelöscht")
        except Exception:
            logger.error("❌ [AI-Chat] Cleanup fehlgeschlagen", exc_info=True)

    @cleanup_loop.before_loop
    async def _before_cleanup(self) -> None:
        await self.bot.wait_until_ready()
        await asyncio.sleep(align_delay_seconds(3600))   # Start auf die nächste volle Stunde

    # ── Hintergrundtask: Shop-Daten aus Google Sheets laden ───────────────────

    @tasks.loop(hours=6)
    async def shop_data_loop(self) -> None:
        try:
            try:
                # gspread ist synchron → im Thread, mit Obergrenze, damit der Bot nie hängt
                ok = await asyncio.wait_for(asyncio.to_thread(refresh_shop_data), timeout=120)
            except Exception:
                logger.error("❌ [AI-Chat] Shop-Daten-Abruf fehlgeschlagen", exc_info=True)
                return
            if ok:
                logger.info("🤖 [AI-Chat] Shop-Daten aus Google Sheets aktualisiert")
            else:
                logger.debug("🔍 [AI-Chat] Shop-Daten nicht aktualisiert (nicht konfiguriert oder Fehler)")
        except Exception:
            logger.error("❌ Schleife AiChatCog.shop_data_loop fehlgeschlagen – nächster Lauf folgt", exc_info=True)

    @shop_data_loop.before_loop
    async def _before_shop_data(self) -> None:
        await self.bot.wait_until_ready()
        await asyncio.sleep(align_delay_seconds(3600))   # Start auf die nächste volle Stunde

    # ── Hilfsmethoden ─────────────────────────────────────────────────────────

    def _is_ai_channel(self, channel_id: int) -> bool:
        """True wenn der Kanal ein konfigurierter AI-Chat-Kanal ist."""
        return bool(cfg.AI_CHAT_CHANNEL_IDS) and channel_id in cfg.AI_CHAT_CHANNEL_IDS

    def _is_mentioned(self, message: discord.Message) -> bool:
        """True wenn der Bot in der Nachricht erwaehnt wird."""
        return self.bot.user in message.mentions

    def _strip_mention(self, message: discord.Message) -> str:
        """Entfernt die @Bot-Erwaehnung aus dem Nachrichtentext."""
        text = message.content
        for fmt in (f"<@{self.bot.user.id}>", f"<@!{self.bot.user.id}>"):
            text = text.replace(fmt, "")
        return text.strip()

    async def _get_prev_bot_msg_id(self, message: discord.Message) -> int | None:
        """
        Gibt die Message-ID der vorherigen Bot-AI-Antwort zurück,
        auf die geantwortet wird – aber NUR wenn dafür gespeicherte
        AI-Chat-Historie vorhanden ist.
        Verhindert, dass normale Bot-Nachrichten (z. B. Reviews) als
        Konversationskopf behandelt werden.
        """
        if not message.reference or not message.reference.message_id:
            return None
        ref_id = message.reference.message_id
        # Nur wenn wir tatsächlich AI-Chat-Historie für diese ID haben – und sie dieser
        # Person gehört (Antwort auf fremde KI-Antwort = neues Gespräch, kein fremder Verlauf)
        if await asyncio.to_thread(load_conversation, ref_id, message.author.id) is not None:
            return ref_id
        return None

    # ── on_message ────────────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        # Eigene Nachrichten und andere Bots immer ignorieren
        if message.author.bot:
            return

        # Nur im konfigurierten AI-Kanal reagieren
        if not self._is_ai_channel(message.channel.id):
            return

        # Slash-Commands ignorieren
        if message.content.startswith("/"):
            return

        # Nur auf @-Erwaehnung reagieren (auch im AI-Kanal)
        if not self._is_mentioned(message):
            return

        # @-Erwaehnung aus dem Nachrichtentext entfernen
        user_text = self._strip_mention(message)

        # Sprache des Users bestimmen (einmalig für alle Fehlermeldungen in on_message)
        lang = await get_user_lang(
            self.bot, message.author.id,
            message.guild.id if message.guild else None,
        )

        # Vom Betreiber abgeschaltet (Board → Mein Konto): sofort Hinweis, keine Modellauswahl
        from utils.ai_chat import chat_enabled
        if not chat_enabled():
            await message.reply(l10n.get("ai_chat_disabled", lang))
            return

        # Getippte Nachricht vorab auf Laenge prüfen (vor Dateiinhalt-Anhang)
        if len(user_text) > cfg.AI_CHAT_MAX_INPUT_CHARS:
            await message.reply(
                l10n.get(
                    "ai_msg_too_long", lang,
                    length=f"{len(user_text):,}",
                    max=f"{cfg.AI_CHAT_MAX_INPUT_CHARS:,}",
                )
            )
            return

        # Anhaenge verarbeiten
        text_exts  = {".txt", ".md", ".csv", ".log"}
        image_exts = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
        image_mime = {
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp",
        }
        video_exts = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".flv", ".wmv"}
        images: list[tuple[bytes, str]] = []

        # Gesamtgrenzen über alle Anhänge (einzeln erlaubt, aber 10× pro Nachricht wäre teuer)
        text_total = sum(a.size for a in message.attachments
                         if "." in a.filename and "." + a.filename.rsplit(".", 1)[-1].lower() in text_exts)
        img_list = [a for a in message.attachments
                    if "." in a.filename and "." + a.filename.rsplit(".", 1)[-1].lower() in image_exts]
        if (text_total > _MAX_TEXT_TOTAL or len(img_list) > _MAX_IMAGES
                or sum(a.size for a in img_list) > _MAX_IMAGE_BYTES):
            await message.reply(l10n.get("ai_attach_total_too_large", lang))
            return

        for attachment in message.attachments:
            ext = ("." + attachment.filename.rsplit(".", 1)[-1].lower()) if "." in attachment.filename else ""

            # Videos ablehnen
            if ext in video_exts:
                await message.reply(l10n.get("ai_video_unsupported", lang))
                return

            # Text-Dateien
            if ext in text_exts:
                if attachment.size > 10_000:
                    await message.reply(
                        l10n.get(
                            "ai_file_too_large", lang,
                            filename=attachment.filename,
                            size=f"{attachment.size / 1024:.1f}",
                        )
                    )
                    return
                try:
                    raw = await attachment.read()
                    file_text = raw.decode("utf-8", errors="replace").strip()
                    if file_text:
                        user_text = (
                            f"{user_text}\n\n[Dateiinhalt: {attachment.filename}]\n{file_text}"
                            if user_text else
                            f"[Dateiinhalt: {attachment.filename}]\n{file_text}"
                        )
                except Exception as e:
                    logger.warning(f"⚠️ [AI-Chat] Textanhang Lesefehler: {e}")

            # Unbekannte Dateitypen ablehnen
            elif ext not in image_exts:
                await message.reply(
                    l10n.get(
                        "ai_filetype_unsupported", lang,
                        ext=ext or "unbekannt",
                    )
                )
                return

            # Bilder
            elif ext in image_exts:
                if attachment.size > 4_000_000:  # max 4 MB
                    await message.reply(
                        l10n.get(
                            "ai_image_too_large", lang,
                            filename=attachment.filename,
                            size=f"{attachment.size / 1024:.1f}",
                        )
                    )
                    return
                try:
                    img_bytes = await attachment.read()
                    images.append((img_bytes, image_mime[ext]))
                except Exception as e:
                    logger.warning(f"⚠️ [AI-Chat] Bildanhang Lesefehler: {e}")

        if not user_text:
            return

        # Vorherige Bot-Antwort-ID (für Konversations-Fortsetzung)
        prev_id = await self._get_prev_bot_msg_id(message)

        # ── Modell bestimmen ────────────────────────────────────────────────
        if prev_id:
            # Fortsetzung (Reply): dasselbe Modell wie die Ursprungsantwort.
            model = (
                await asyncio.to_thread(load_conversation_model, prev_id)
                or await asyncio.to_thread(get_user_model, message.author.id)
                or cfg.AI_CHAT_MODEL
            )
        else:
            # Neue Anfrage: löschendes Dropdown zeigen. Vorauswahl = zuletzt
            # gewaehltes Modell des Users, sonst .env-Standard. Nach 60 s ohne
            # Auswahl läuft es automatisch mit der Vorauswahl.
            preselect = await asyncio.to_thread(get_user_model, message.author.id) or cfg.AI_CHAT_MODEL
            # Alte gespeicherte Wahl (z. B. claude-opus-4-8) auf das aktuelle
            # Modell derselben Familie abbilden (z. B. claude-opus-5-5).
            if preselect not in _AI_MODELS_BY_ID:
                preselect = _resolve_model_meta(preselect)["id"]
            view = ModelSelectView(
                message.author.id, preselect, lang, timeout=60,
                available=self._available_models,
            )
            picker = await message.reply(
                l10n.get("ai_model_picker_prompt", lang), view=view
            )
            await view.wait()
            model = view.chosen or preselect
            try:
                await asyncio.to_thread(set_user_model, message.author.id, model)   # Wahl merken
            except Exception:
                pass
            try:
                await picker.delete()                       # Dropdown aufräumen
            except Exception:
                pass

        # Typing-Indikator waehrend der API-Call laeuft
        async with message.channel.typing():
            result = await chat(
                user_id=message.author.id,
                user_message=user_text,
                prev_bot_message_id=prev_id,
                channel_id=message.channel.id,
                images=images or None,
                user_lang=lang,
                model=model,
            )

        used_model = result.get("model") or model

        if result.get("budget_exceeded"):
            # Budget erschöpft: Grundmeldung + Preisübersicht aller Modelle +
            # Bitte, mit günstigerem Modell oder morgen erneut zu versuchen.
            answer_with_disclaimer = (
                result["answer"]
                + "\n\n" + _model_price_overview(lang)
                + "\n\n" + l10n.get(retry_hint_key(result), lang)
            )
        else:
            # Disclaimer (inkl. Modell-Kennzeichnung + tatsächliche Kosten) anhaengen
            cost_str   = f"${result['cost']:.5f}" if result["cost"] > 0 else ""
            cost_part  = f" · {_model_footer(used_model, lang)}"
            if cost_str:
                cost_part += f" · 💰 {cost_str}"
            disclaimer = l10n.get("ai_disclaimer", lang, cost_part=cost_part)
            answer_with_disclaimer = result["answer"] + disclaimer

        # Antwort in Discord-Chunks senden (max. 2000 Zeichen pro Nachricht)
        chunks   = chunk_discord(answer_with_disclaimer)
        sent_msg = None

        for i, chunk in enumerate(chunks):
            try:
                if i == 0:
                    sent_msg = await message.reply(chunk)
                else:
                    sent_msg = await message.channel.send(chunk)
            except discord.HTTPException as e:
                logger.error(f"❌ [AI-Chat] Sendefehler: {e}")
                break

        # Erfolg: KI-Chat genutzt ("KI-Neugier")
        try:
            await check_and_grant(self.bot, message.author, lang)
        except Exception:
            pass

        # Konversations-Historie speichern (nur bei Erfolg und bekannter Msg-ID)
        if result["ok"] and sent_msg and result["history"]:
            await asyncio.to_thread(
                save_conversation,
                bot_message_id=sent_msg.id,
                user_id=message.author.id,
                channel_id=message.channel.id,
                history=result["history"],
                model=used_model,
            )

    # ── Slash Commands ────────────────────────────────────────────────────────

    @discord.slash_command(
        name="ai_status",
        description="Show your AI chat budget status for today", description_localizations={"de": "Deinen KI-Chat Budget-Status für heute anzeigen"},
    )
    @commands.guild_only()
    @allowed_channel()
    async def ai_status(self, ctx: discord.ApplicationContext) -> None:
        """Zeigt globales und persoenliches Tagesbudget (nur für dich sichtbar)."""
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        s = await asyncio.to_thread(get_budget_status, ctx.author.id)

        worst = max(s["global_pct"], s["user_pct"], s["month_pct"], s["year_pct"])
        if worst >= 90:
            color = discord.Color.red()
        elif worst >= 70:
            color = discord.Color.orange()
        else:
            color = discord.Color.green()

        embed = discord.Embed(
            title=l10n.get("ai_status_title", lang),
            color=color,
            description=l10n.get("ai_status_description", lang),
        )
        embed.add_field(
            name=l10n.get("ai_status_global_field", lang),
            value=(
                f"`{_bar(s['global_pct'])}` {s['global_pct']:.1f} %\n"
                f"**${s['global_used']:.4f}** / ${s['global_limit']:.2f}"
            ),
            inline=False,
        )
        if s["year_limit"]:
            embed.add_field(
                name=l10n.get("ai_status_year_field", lang),
                value=(
                    f"`{_bar(s['year_pct'])}` {s['year_pct']:.1f} %\n"
                    f"**${s['year_used']:.4f}** / ${s['year_limit']:.2f} · "
                    + l10n.get("ai_status_month_reset", lang, reset=s["year_reset"])
                ),
                inline=False,
            )
        if s["month_limit"]:
            embed.add_field(
                name=l10n.get("ai_status_month_field", lang),
                value=(
                    f"`{_bar(s['month_pct'])}` {s['month_pct']:.1f} %\n"
                    f"**${s['month_used']:.4f}** / ${s['month_limit']:.2f} · "
                    + l10n.get("ai_status_month_reset", lang, reset=s["month_reset"])
                ),
                inline=False,
            )
        embed.add_field(
            name=l10n.get("ai_status_user_field", lang),
            value=(
                f"`{_bar(s['user_pct'])}` {s['user_pct']:.1f} %\n"
                f"**${s['user_used']:.4f}** / ${s['user_limit']:.2f}"
            ),
            inline=False,
        )
        if s["user_credit"] > 0:
            embed.add_field(name=l10n.get("ai_status_credit_field", lang),
                            value=f"**${s['user_credit']:.4f}**", inline=False)
        await ctx.respond(embed=embed, ephemeral=True)

    @discord.slash_command(
        name="ai_reset",
        description="🔒 [Admin] Reset a user or the global budget", description_localizations={"de": "🔒 [Admin] Budget eines Users oder global zurücksetzen"},
    )
    @discord.default_permissions(manage_messages=True)
    @commands.has_permissions(manage_messages=True)
    @commands.guild_only()
    @allowed_channel()
    async def ai_reset(
        self,
        ctx: discord.ApplicationContext,
        user: discord.Option(
            discord.Member,
            description="User whose budget is reset (empty = global)", description_localizations={"de": "User dessen Budget zurückgesetzt wird (leer = global)", "en-US": "User whose budget is reset (empty = global)"},
            required=False,
            default=None,
        ),
    ) -> None:
        """Setzt das Tagesbudget für einen User oder global zurück. Global nur der Betreiber
        (BOARD_OWNER_ID): umgesetzt als Erhöhung des heutigen Tageslimits um den bisherigen
        Verbrauch – die Tageswerte bleiben stehen, Monats- und Jahressumme stimmen weiter."""
        from utils import ai_chat as A
        if user is None:
            if not (cfg.BOARD_OWNER_ID and ctx.author.id == cfg.BOARD_OWNER_ID):
                await ctx.respond("❌ Das globale Budget kann nur der Betreiber zurücksetzen "
                                  "(`/ai_budget erhoehen zeitraum:heute`).", ephemeral=True)
                return
            def _reset_global():
                used = A.get_global_cost_today() - (A.daily_limit() - cfg.AI_CHAT_DAILY_BUDGET_USD)
                if used > 0:
                    A.add_budget_extra("day", used, "ai_reset", ctx.author.id)
            await asyncio.to_thread(_reset_global)
        else:
            def _reset_user():
                with A._db() as con:
                    con.execute("UPDATE ai_chat_budget SET cost_usd=0.0 WHERE date=? AND user_id=?",
                                (A._today(), user.id))
            await asyncio.to_thread(_reset_user)
        logger.info("🤖 [AI-Chat] /ai_reset %s durch %s", f"user={user.id}" if user else "global", ctx.author.id)

        lang  = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        label = f"<@{user.id}>" if user else "global"
        await ctx.respond(
            l10n.get("ai_reset_success", lang, label=label),
            ephemeral=True,
        )

    @discord.slash_command(
        name="ai_prompt",
        description="🔒 [Admin] Show the current AI chat system prompt", description_localizations={"de": "🔒 [Admin] Aktuellen System-Prompt des KI-Chats anzeigen"},
    )
    @discord.default_permissions(manage_messages=True)
    @commands.has_permissions(manage_messages=True)
    @commands.guild_only()
    @allowed_channel()
    async def ai_prompt(self, ctx: discord.ApplicationContext) -> None:
        """Gibt den aktiven System-Prompt in der Sprache des Users aus (ephemeral)."""
        lang   = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        prompt = (
            cfg.AI_CHAT_SYSTEM_PROMPTS.get(lang)
            or cfg.AI_CHAT_SYSTEM_PROMPTS.get("en")
            or l10n.get("ai_prompt_none", lang)
        )
        # Discord-Limit: 2000 Zeichen pro Nachricht – in Codeblock einbetten
        header  = l10n.get("ai_prompt_header", lang) + "\n"
        content = f"```\n{prompt}\n```"
        full    = header + content
        if len(full) <= 2000:
            await ctx.respond(full, ephemeral=True)
        else:
            # Zu lang: als Dateianhang senden
            import io
            await ctx.respond(
                l10n.get("ai_prompt_file_header", lang),
                file=discord.File(
                    io.BytesIO(prompt.encode()),
                    filename=f"system_prompt_{lang}.txt",
                ),
                ephemeral=True,
            )


    # ── /ai_budget (nur Betreiber) ────────────────────────────────────────────
    ai_budget = discord.SlashCommandGroup(
        "ai_budget", "🔒 [Owner] AI budget: status, credits, raise global limits once",
        description_localizations={"de": "🔒 [Betreiber] KI-Budget: Status, Gutschriften, globale Limits einmalig erhöhen"},
        # Sichtbar wie die anderen Admin-Befehle („Nachrichten verwalten“); ausführen darf trotzdem
        # nur BOARD_OWNER_ID (Prüfung in jedem Unterbefehl, siehe _owner).
        default_member_permissions=discord.Permissions(manage_messages=True),
    )

    async def _owner(self, ctx) -> bool:
        if cfg.BOARD_OWNER_ID and ctx.author.id == cfg.BOARD_OWNER_ID:
            return True
        await ctx.respond("❌ Nur für den Betreiber (BOARD_OWNER_ID).", ephemeral=True)
        return False

    @ai_budget.command(name="status", description="All AI budgets with raises and open credits",
                       description_localizations={"de": "Alle KI-Budgets mit Erhöhungen und offenen Gutschriften"})
    async def ai_budget_status(self, ctx: discord.ApplicationContext) -> None:
        if not await self._owner(ctx):
            return
        await ctx.respond(await asyncio.to_thread(budget_overview_text), ephemeral=True)

    @ai_budget.command(name="gutschrift", description="Give a user extra budget once (beyond their daily limit)",
                       description_localizations={"de": "Einer Person einmalig Budget über ihr Tageslimit hinaus geben"})
    async def ai_budget_credit(
        self, ctx: discord.ApplicationContext,
        user: discord.Option(discord.User, "Who gets the credit", description_localizations={"de": "Wer die Gutschrift bekommt"}),  # type: ignore[valid-type]
        betrag: discord.Option(float, "Amount in USD", description_localizations={"de": "Betrag in USD"}, min_value=0.01, max_value=50.0),  # type: ignore[valid-type]
        notiz: discord.Option(str, "Note (only for you)", description_localizations={"de": "Notiz (nur für dich)"}, required=False, default=""),  # type: ignore[valid-type]
    ) -> None:
        if not await self._owner(ctx):
            return
        from utils.ai_chat import grant_credit, credit_remaining
        cid = grant_credit(user.id, betrag, notiz, ctx.author.id)
        dm = "✅ PN verschickt"
        try:
            lang = await get_user_lang(self.bot, user.id, None)
            await user.send(l10n.get("ai_credit_granted_dm", lang, amount=betrag))
        except Exception:
            dm = "⚠️ PN nicht möglich (DMs gesperrt)"
        await ctx.respond(f"🎁 Gutschrift #{cid}: **${betrag:.2f}** für {user.mention}. "
                          f"Offen gesamt: ${credit_remaining(user.id):.2f}. {dm}", ephemeral=True)

    @ai_budget.command(name="gutschriften", description="List open credits",
                       description_localizations={"de": "Offene Gutschriften anzeigen"})
    async def ai_budget_credits(self, ctx: discord.ApplicationContext) -> None:
        if not await self._owner(ctx):
            return
        from utils.ai_chat import list_credits
        rows = list_credits(open_only=True)
        if not rows:
            await ctx.respond("Keine offenen Gutschriften.", ephemeral=True)
            return
        lines = [f"#{r['id']} <@{r['user_id']}>: ${r['remaining_usd']:.4f} von ${r['amount_usd']:.2f}"
                 f" ({r['created_at'][:10]}){' · ' + r['note'] if r['note'] else ''}" for r in rows]
        await ctx.respond("\n".join(lines)[:1990], ephemeral=True)

    @ai_budget.command(name="gutschrift_entfernen", description="Revoke an open credit",
                       description_localizations={"de": "Offene Gutschrift widerrufen"})
    async def ai_budget_credit_revoke(
        self, ctx: discord.ApplicationContext,
        nummer: discord.Option(int, "Credit number (#)", description_localizations={"de": "Nummer der Gutschrift (#)"}, min_value=1),  # type: ignore[valid-type]
    ) -> None:
        if not await self._owner(ctx):
            return
        from utils.ai_chat import revoke_credit
        ok = revoke_credit(nummer)
        await ctx.respond(f"🗑️ Gutschrift #{nummer} widerrufen." if ok else f"❌ Keine offene Gutschrift #{nummer}.",
                          ephemeral=True)

    @ai_budget.command(name="erhoehen", description="Raise a global limit once for the current period",
                       description_localizations={"de": "Globales Limit einmalig für den laufenden Zeitraum erhöhen"})
    async def ai_budget_raise(
        self, ctx: discord.ApplicationContext,
        zeitraum: discord.Option(str, "Which limit", description_localizations={"de": "Welches Limit"},  # type: ignore[valid-type]
                                 choices=[discord.OptionChoice("today", "day", name_localizations={"de": "heute"}),
                                          discord.OptionChoice("this month", "month", name_localizations={"de": "dieser Monat"}),
                                          discord.OptionChoice("this year", "year", name_localizations={"de": "dieses Jahr"})]),
        betrag: discord.Option(float, "Amount in USD", description_localizations={"de": "Betrag in USD"}, min_value=0.01, max_value=500.0),  # type: ignore[valid-type]
        notiz: discord.Option(str, "Note", description_localizations={"de": "Notiz"}, required=False, default=""),  # type: ignore[valid-type]
    ) -> None:
        if not await self._owner(ctx):
            return
        from utils.ai_chat import add_budget_extra
        base = {"day": cfg.AI_CHAT_DAILY_BUDGET_USD, "month": cfg.AI_CHAT_MONTHLY_BUDGET_USD,
                "year": cfg.AI_CHAT_YEARLY_BUDGET_USD}[zeitraum]
        if zeitraum != "day" and base <= 0:
            env = "AI_CHAT_MONTHLY_BUDGET_USD" if zeitraum == "month" else "AI_CHAT_YEARLY_BUDGET_USD"
            await ctx.respond(f"ℹ️ Dieses Limit ist aus ({env}=0) – eine Erhöhung hätte keine Wirkung.",
                              ephemeral=True)
            return
        key = add_budget_extra(zeitraum, betrag, notiz, ctx.author.id)
        label = {"day": "Tageslimit", "month": "Monatslimit", "year": "Jahreslimit"}[zeitraum]
        await ctx.respond(f"⬆️ {label} für **{key}** um **${betrag:.2f}** erhöht.\n\n" + await asyncio.to_thread(budget_overview_text),
                          ephemeral=True)


def budget_overview_text() -> str:
    """Übersicht aller Limits für den Betreiber (Grundwert, Erhöhung, Verbrauch)."""
    from utils import ai_chat as A
    lines = ["💰 **KI-Budget**" + ("" if A.chat_enabled() else "  ·  ⛔ KI-Chat ist AUS (Board → Mein Konto)")]
    yl = A.yearly_limit()
    if yl is not None:
        ex = A.budget_extra("year")
        lines.append(f"🗓️ Jahr {A._year()}: ${A.get_global_cost_year():.2f} / ${yl:.2f}"
                     + (f" (Grundwert ${cfg.AI_CHAT_YEARLY_BUDGET_USD:.2f} + ${ex:.2f})" if ex else ""))
    else:
        lines.append("🗓️ Jahr: kein Limit")
    ml = A.monthly_limit()
    if ml is not None:
        ex = A.budget_extra("month")
        lines.append(f"📅 Monat {A._month()}: ${A.get_global_cost_month():.2f} / ${ml:.2f}"
                     + (f" (Grundwert ${cfg.AI_CHAT_MONTHLY_BUDGET_USD:.2f} + ${ex:.2f})" if ex else ""))
    else:
        lines.append("📅 Monat: kein Limit")
    ex = A.budget_extra("day")
    lines.append(f"🌍 Heute: ${A.get_global_cost_today():.4f} / ${A.daily_limit():.2f}"
                 + (f" (Grundwert ${cfg.AI_CHAT_DAILY_BUDGET_USD:.2f} + ${ex:.2f})" if ex else ""))
    lines.append(f"👤 Pro Person und Tag: ${cfg.AI_CHAT_USER_DAILY_BUDGET_USD:.2f}")
    open_ = A.list_credits(open_only=True)
    lines.append(f"🎁 Offene Gutschriften: {len(open_)} (zusammen ${sum(c['remaining_usd'] for c in open_):.2f})")
    return "\n".join(lines)

def setup(bot: discord.Bot) -> None:
    bot.add_cog(AiChatCog(bot))
