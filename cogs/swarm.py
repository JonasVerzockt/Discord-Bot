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
cogs/swarm.py – Schwarmflug-Radar.

Liest den bestehenden Schwarmflug-Kanal (SWARM_CHANNEL_ID): neue, bearbeitete und gelöschte
Nachrichten werden laufend ausgewertet. Kein neues Formular, die Community meldet wie bisher.

  • /schwarmflug [zeitraum]          Link zum Radar + was in 48 Stunden / 1 Woche / 1 Monat geflogen ist
  • /schwarmflug_vorlage             Meldung nach der angepinnten Vorlage ausfüllen, Text zum Kopieren
  • Saisonstart                      erste Meldung des Jahres: Board-Banner/Intro, PN auf Wunsch, Erfolg
  • Wetter                           stündlich Wetter zur Flugzeit nachtragen (Open-Meteo, utils/weather.py)
  • Prognose                         April bis September um 6/9/12/15/18 Uhr (utils/forecast.py); abends PN an
                                     Alarm-Inhaber (Stufe aus Mein Konto) und bei sehr guten Chancen ein Post im Kanal
  • /wartung aktion:prognose         Prognose sofort rechnen, Modelle neu lernen (Admin)
  • /wartung aktion:schwarmflug      ganzen Kanalverlauf (erneut) einlesen (Admin)
  • Schwarmflug-Alarm                PN, wenn eine beobachtete Art in der eigenen Region fliegt
                                     (Einrichtung auf dem Board unter „Mein Konto“)

0/leer SWARM_CHANNEL_ID = Feature aus.
"""
import asyncio
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone

import discord
from discord.ext import commands, tasks

from config import SWARM_CHANNEL_ID, BOARD_PUBLIC_URL, SWARM_WEATHER, SWARM_FORECAST, SWARM_FORECAST_POST
from cogs.server_settings import admin_or_manage_messages, allowed_channel
from utils import swarm as S
from utils import geocode
from utils import swarm_resolve as R
from utils.account import is_quiet
from utils.db import execute_db
from utils.embeds import EMBED_COLOR, ADMIN_COLOR
from utils.localization import l10n, get_user_lang, get_guild_lang
from utils.timez import align_delay_seconds, BERLIN

logger = logging.getLogger(__name__)

_OK = "✅"
_ALERT_WINDOW_H = 12
_AI_FAILS: dict[str, int] = {}       # message_id → fehlgeschlagene KI-Klärungen (nur im Speicher)
_FC_TRIES: dict[tuple, int] = {}     # (Tag, Slot) → Versuche des Prognose-Laufs
_FC_SKIP_LOGGED: dict[str, str] = {}  # Tag, an dem „Abend-PNs entfallen“ schon geloggt wurde
_FC_MAX_TRIES = 6                    # ≈ 1 Stunde (Lauf alle 10 Minuten), danach bleibt die alte Prognose


async def _finish_slot(bot, day: str, slot: int, tries: int, res, now) -> None:
    """Prognose-Slot abschließen: erledigt erst mit Daten oder nach _FC_MAX_TRIES Versuchen;
    beim 18-Uhr-Slot „aufgegeben“ vermerken bzw. nach späterem Erfolg wieder aufheben."""
    key = (day, slot)
    ok = bool(res and res.get("ok_points"))
    # „aufgegeben“ VOR „erledigt“ vermerken: bricht dazwischen etwas ab, gehen
    # keine Abend-PNs mit alter Prognose raus.
    flag_ok = True
    if not ok and tries >= _FC_MAX_TRIES and slot == 18:
        try:
            await execute_db(bot, "INSERT INTO bot_flags (key, value, updated_by) "
                                       "VALUES ('fc_failed_18', ?, 'forecast_loop') "
                                       "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
                                       "updated_at=datetime('now')", (day,), commit=True)
        except Exception as e:
            flag_ok = False      # nicht „erledigt“ setzen → nächster Lauf vermerkt erneut
            logger.error("🔮 Vermerk „18-Uhr-Lauf aufgegeben“ fehlgeschlagen: %s", e)
    elif ok and slot == 18:
        # ein später doch erfolgreicher Lauf hebt „aufgegeben“ wieder auf
        try:
            await execute_db(bot, "UPDATE bot_flags SET value='', updated_at=datetime('now') "
                                       "WHERE key='fc_failed_18' AND value=?", (day,), commit=True)
        except Exception as e:
            flag_ok = False      # sonst blieben die Abend-PNs trotz frischer Prognose aus
            logger.error("🔮 Vermerk „18-Uhr-Lauf aufgegeben“ nicht aufgehoben: %s", e)
    try:
        if (ok or tries >= _FC_MAX_TRIES) and flag_ok:
            _FC_TRIES.pop(key, None)
            await execute_db(bot, "INSERT OR IGNORE INTO fc_runs (day, slot) VALUES (?,?)",
                             (day, slot), commit=True)
    except Exception as e:
        logger.error("🔮 Prognose-Lauf %s Uhr: Erledigt-Vermerk fehlgeschlagen: %s", slot, e)
    if ok and slot == 18 and now.hour >= 21:
        logger.warning("🔮 18-Uhr-Lauf erst nach 21 Uhr fertig – Abend-PNs und Post "
                       "entfallen heute")
    if ok:
        pts, okp = res.get("points") or 0, res.get("ok_points") or 0
        if pts and okp < pts / 2:
            logger.warning("🔮 Prognose-Lauf %s Uhr nur teilweise: Wetter für %d von %d Punkten",
                           slot, okp, pts)
        logger.info("🔮 Prognose-Lauf %s Uhr: %s", slot, res)
    elif tries >= _FC_MAX_TRIES:
        logger.error("🔮 Prognose-Lauf %s Uhr nach %d Versuchen ohne Ergebnis aufgegeben "
                     "(alte Prognose bleibt): %s", slot, tries, res or "Fehler")
    else:
        logger.warning("🔮 Prognose-Lauf %s Uhr ohne Ergebnis (Versuch %d/%d, "
                       "nächster in 10 Minuten): %s", slot, tries, _FC_MAX_TRIES,
                       res or "Fehler")


def _pick_slot(slots, done: set, hour: int) -> tuple[int | None, list[int]]:
    """(Slot, der jetzt laufen soll, ältere offene Slots, die überholt sind).
    Es läuft immer der jüngste fällige Slot, solange er offen ist – auch nach seiner Stunde
    (Neustart, verspäteter Lauf). Ältere offene Slots werden nur noch als erledigt markiert."""
    due = [h for h in slots if h <= hour]
    if not due:
        return None, []
    latest = due[-1]
    return (None if latest in done else latest), [h for h in due[:-1] if h not in done]


async def _ac_taxon_ref(ctx: discord.AutocompleteContext):
    """Vorschläge: Gattungen/Arten aus den Schwarmflug-Meldungen, dann Arten aus dem Verzeichnis."""
    q = (ctx.value or "").strip().lower()
    try:
        rows = await execute_db(ctx.bot, "SELECT genus, species, COUNT(*) AS n FROM swarm_reports "
                                          "GROUP BY genus, species ORDER BY n DESC LIMIT 400", fetch=True) or []
        names = [r["genus"] + (" " + r["species"] if r["species"] else "") for r in rows]
    except Exception:
        names = []
    out = [n for n in names if q in n.lower()][:25]
    if len(out) < 25:
        try:
            from cogs.directory import _ac_species
            for x in await _ac_species(ctx):
                v = x if isinstance(x, str) else getattr(x, "name", str(x))
                if v not in out:
                    out.append(v)
        except Exception:
            pass
    return out[:25]


async def _ac_region_ref(ctx: discord.AutocompleteContext):
    from utils import geo
    q = (ctx.value or "").strip().lower()
    names = sorted({n for regs in geo.all_regions().values() for n in regs.values()})
    return [n for n in names if q in n.lower()][:25]


def _roles(m: discord.Message) -> dict:
    return {str(r.id): r.name for r in getattr(m, "role_mentions", []) or []}


def _yesno(v: str) -> str:
    w = (v or "").strip().lower()
    if w in ("j", "ja", "y", "yes", "jo"):
        return "ja"
    if w in ("n", "nein", "no", "nö", "ne"):
        return "nein"
    return (v or "").strip()


def _tclean(v: str | None) -> str:
    return (v or "").replace("```", "\x27\x27\x27").strip()


class _SwPart1(discord.ui.Modal):
    def __init__(self, view: "SwarmWizard"):
        L = lambda k: l10n.get(k, view.lang)[:45]
        super().__init__(title=l10n.get("swz_modal1_title", view.lang)[:45])
        self.v = view
        d = view.data
        for key, lab, style, mx, req, ph in (
                ("taxa", "swz_f_taxa", discord.InputTextStyle.short, 120, True, "Lasius niger"),
                ("when", "swz_f_when", discord.InputTextStyle.short, 40, False, "21.06.26 18:30"),
                ("place", "swz_f_place", discord.InputTextStyle.short, 160, False, None),
                ("temp", "swz_f_temp", discord.InputTextStyle.short, 20, False, "26"),
                ("wind", "swz_f_wind", discord.InputTextStyle.short, 60, False, None)):
            self.add_item(discord.ui.InputText(label=L(lab), style=style, required=req, max_length=mx,
                                               placeholder=ph, value=d.get(key) or None))

    async def callback(self, interaction: discord.Interaction):
        for key, item in zip(("taxa", "when", "place", "temp", "wind"), self.children):
            self.v.data[key] = _tclean(item.value)
        t = self.v.data["temp"]
        if t and re.fullmatch(r"-?\d+(?:[.,]\d+)?", t):
            self.v.data["temp"] = t + " °C"
        self.v.part1_done = True
        await self.v.refresh(interaction)


class _SwPart2(discord.ui.Modal):
    def __init__(self, view: "SwarmWizard"):
        L = lambda k: l10n.get(k, view.lang)[:45]
        super().__init__(title=l10n.get("swz_modal2_title", view.lang)[:45])
        self.v = view
        d = view.data
        self.add_item(discord.ui.InputText(label=L("swz_f_weather"), style=discord.InputTextStyle.short,
                                           required=False, max_length=80, value=d.get("weather") or None))
        self.add_item(discord.ui.InputText(label=L("swz_f_protected"), style=discord.InputTextStyle.short,
                                           required=False, max_length=20, placeholder="ja / nein",
                                           value=d.get("protected") or None))
        self.add_item(discord.ui.InputText(label=L("swz_f_extra"), style=discord.InputTextStyle.long,
                                           required=False, max_length=600, value=d.get("extra") or None))

    async def callback(self, interaction: discord.Interaction):
        w, p, x = (item.value for item in self.children)
        self.v.data.update(weather=_tclean(w), protected=_yesno(p), extra=_tclean(x))
        self.v.part2_done = True
        await self.v.refresh(interaction)


class SwarmWizard(discord.ui.View):
    """Schwarmflug-Meldung in zwei Formularen ausfüllen, Vorschau, dann Text zum Kopieren."""

    def __init__(self, owner_id: int, lang: str, taxa: str, region_txt: str, has_role: bool):
        super().__init__(timeout=1800)
        self.owner_id, self.lang = owner_id, lang
        self.region_txt, self.has_role = region_txt, has_role
        self.data = {"taxa": taxa, "when": datetime.now(BERLIN).strftime("%d.%m.%y %H:%M")}
        self.part1_done = self.part2_done = False
        self._buttons()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.owner_id

    def text(self) -> str:
        d = dict(self.data)
        d["place"] = f"{d.get('place') or ''} {self.region_txt}".strip()
        return S.build_template(d, shortcodes=False)

    def _buttons(self):
        self.clear_items()
        L = lambda k: l10n.get(k, self.lang)
        b1 = discord.ui.Button(label=L("swz_btn_part1"), style=discord.ButtonStyle.secondary, emoji="✏️")
        b2 = discord.ui.Button(label=L("swz_btn_part2_edit" if self.part2_done else "swz_btn_part2"),
                               style=discord.ButtonStyle.secondary if self.part2_done else discord.ButtonStyle.primary,
                               emoji="✏️" if self.part2_done else "➡️")
        done = discord.ui.Button(label=L("swz_btn_done"), style=discord.ButtonStyle.success, emoji="✅",
                                 disabled=not (self.part1_done and self.data.get("taxa")))
        stop = discord.ui.Button(label=L("swz_btn_cancel"), style=discord.ButtonStyle.secondary)

        async def on1(i): await i.response.send_modal(_SwPart1(self))
        async def on2(i): await i.response.send_modal(_SwPart2(self))

        async def on_done(i):
            self.stop()
            where = f"<#{SWARM_CHANNEL_ID}>" if SWARM_CHANNEL_ID else "#schwarmflug-meldungen"
            msg = l10n.get("swarm_tpl_copy", self.lang, channel=where)
            if self.has_role:
                msg += "\n" + l10n.get("swarm_tpl_role", self.lang)
            # Hinweis und reine Vorlage getrennt: Am Handy kopiert „Text kopieren“ immer die ganze Nachricht.
            await i.response.edit_message(content=msg[:2000], view=None)
            await i.followup.send(self.text()[:2000], ephemeral=True,
                                  allowed_mentions=discord.AllowedMentions.none())

        async def on_stop(i):
            self.stop()
            await i.response.edit_message(content=l10n.get("swz_cancelled", self.lang), view=None)

        b1.callback, b2.callback, done.callback, stop.callback = on1, on2, on_done, on_stop
        for b in (b2, b1, done, stop) if not self.part2_done else (b1, b2, done, stop):
            self.add_item(b)

    def preview(self) -> str:
        head = l10n.get("swz_preview_h", self.lang)
        hint = l10n.get("swz_hint_done" if self.part2_done else "swz_hint_part2", self.lang)
        return f"{head}\n\n{self.text()}\n\n{hint}"[:2000]

    async def refresh(self, interaction: discord.Interaction):
        self._buttons()
        if interaction.message is not None:
            await interaction.response.edit_message(content=self.preview(), view=self,
                                                    allowed_mentions=discord.AllowedMentions.none())
        else:
            await interaction.response.send_message(self.preview(), view=self, ephemeral=True,
                                                    allowed_mentions=discord.AllowedMentions.none())


class Swarm(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._scan_running = False
        if SWARM_CHANNEL_ID:
            self.alert_loop.start()
            self.geo_loop.start()
            self.resolve_loop.start()
            if SWARM_WEATHER:
                self.weather_loop.start()
            if SWARM_FORECAST:
                self.forecast_loop.start()
            bot.loop.create_task(self._load())

    async def _load(self):
        await self.bot.wait_until_ready()
        try:
            # Erfolge zählen nur Meldungen ab dem ersten Start mit Schwarmflug-Kanal (keine alten Posts)
            await execute_db(self.bot, "INSERT OR IGNORE INTO swarm_meta (key, value) VALUES ('ach_since', ?)",
                             (datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),), commit=True)
        except Exception as e:
            logger.warning("🪽 Start: %s", e)
        # Jeder Schritt einzeln, damit ein Fehler die anderen nicht verhindert
        for name, step in (("Saisonstart", S.load_season), ("Ausland", S.reclassify_abroad),
                           ("Budget", lambda b: execute_db(b, "DELETE FROM om_budget WHERE purpose='blocked'",
                                                           commit=True)),
                           ("Artenliste", lambda b: self._recanon()),
                           ("Artenliste v2", lambda b: self._recanon_v2()),
                           ("Nachbesserung", lambda b: self._fix_v1())):
            try:
                await step(self.bot)
            except Exception as e:
                logger.warning("🪽 Start (%s) fehlgeschlagen: %s", name, e, exc_info=True)

    async def _recanon(self):
        """Einmalig: gespeicherte Arten mit der Artenliste abgleichen (ohne KI; Unbekanntes
        übernimmt danach resolve_loop). Läuft erst, wenn die Artenliste vorhanden ist."""
        from utils import species_catalog as SC
        done = await execute_db(self.bot, "SELECT 1 FROM swarm_meta WHERE key='canon_v1'", fetch=True)
        if done or not SC.available():
            return
        rows = await execute_db(self.bot, "SELECT DISTINCT genus, species, qualifier, label FROM swarm_reports "
                                          "WHERE taxon_check IS NULL", fetch=True) or []
        n = 0
        before = await self._report_count()
        for r in rows:
            t = R.canon_taxa([{"genus": r["genus"], "species": r["species"], "qualifier": r["qualifier"]}])[0]
            if t["check"] == "ok":
                await execute_db(self.bot, "UPDATE swarm_reports SET taxon_check='ok' WHERE label=? AND taxon_check IS NULL",
                                 (r["label"],), commit=True)
                continue
            n += max(0, await execute_db(self.bot,
                "UPDATE OR REPLACE swarm_reports SET genus=?, species=?, qualifier=?, label=?, raw_label=?, taxon_check=? "
                "WHERE label=? AND taxon_check IS NULL",
                (t["genus"], t.get("species"), t.get("qualifier") or "", S.taxon_label(t), r["label"], t["check"],
                 r["label"]), commit=True) or 0)
        await execute_db(self.bot, "INSERT OR IGNORE INTO swarm_meta (key, value) VALUES ('canon_v1', datetime('now'))",
                         commit=True)
        logger.info("🐜 Schwarmflug: %d Meldungen mit der Artenliste abgeglichen (Namen korrigiert/unklar)", n)
        await self._log_merged(before, "Artenliste v1")

    async def _recanon_v2(self):
        """Einmalig: korrigierte und unklare Arten aus dem Originaltext neu abgleichen (strengere
        Tippfehler-Regeln, Füllwörter, Epitheton aus anderer Gattung). Manuell korrigierte Meldungen
        und KI-Ergebnisse bleiben unangetastet."""
        from utils import species_catalog as SC
        done = await execute_db(self.bot, "SELECT 1 FROM swarm_meta WHERE key='canon_v2'", fetch=True)
        if done or not SC.available():
            return
        rows = await execute_db(self.bot,
            "SELECT id, genus, qualifier, label, raw_label, taxon_check FROM swarm_reports "
            "WHERE taxon_check IN ('fixed', 'unknown', 'unknown_ai') AND raw_label IS NOT NULL "
            "AND message_id NOT IN (SELECT message_id FROM swarm_override)", fetch=True) or []
        changed = 0
        before = await self._report_count()
        for r in rows:
            parsed = S.parse_taxa(r["raw_label"])
            src = next((x for x in parsed if x["genus"] == r["genus"]), parsed[0] if parsed else None)
            if src is None:
                continue
            if src.get("species") is None and not src.get("qualifier") and r["qualifier"] in ("s. str.", "sp."):
                src = {**src, "qualifier": r["qualifier"]}
            t = R.canon_taxa([src])[0]
            if src.get("species") is None and len(r["raw_label"].split()) > 1 and t["check"] == "ok" \
                    and S.taxon_label(t) != r["raw_label"]:
                t["check"] = "filler"                      # Parser hat das Füllwort schon verworfen
            new_label = S.taxon_label(t)
            if new_label == r["label"] and t["check"] == r["taxon_check"]:
                continue
            n = await execute_db(self.bot,
                "UPDATE OR REPLACE swarm_reports SET genus=?, species=?, qualifier=?, label=?, taxon_check=? WHERE id=?",
                (t["genus"], t.get("species"), t.get("qualifier") or "", new_label, t["check"], r["id"]), commit=True)
            changed += max(0, n or 0)
        await execute_db(self.bot, "INSERT OR IGNORE INTO swarm_meta (key, value) VALUES ('canon_v2', datetime('now'))",
                         commit=True)
        logger.info("🐜 Schwarmflug: Artnamen neu abgeglichen, %d Meldungen geändert", changed)
        await self._log_merged(before, "Artenliste v2")

    async def _report_count(self) -> int:
        r = await execute_db(self.bot, "SELECT COUNT(*) AS n FROM swarm_reports", fetch=True)
        return r[0]["n"] if r else 0

    async def _log_merged(self, before: int, what: str) -> None:
        """UPDATE OR REPLACE führt doppelte Meldungen zusammen (gleiche Nachricht + gleiche Art
        nach der Korrektur) – das soll sichtbar sein, nicht still passieren."""
        merged = before - await self._report_count()
        if merged > 0:
            logger.warning("🐜 Schwarmflug (%s): %d doppelte Meldungen zusammengeführt (Zeilen entfernt)",
                           what, merged)

    async def _fix_v1(self):
        """Einmalig: alte Daten nachbessern, ein Durchgang durch den Kanalverlauf (100 Nachrichten je Abruf).
        1. Kommentare, die als eigene Meldung gezählt wurden, entfernen.
        2. Uhrzeit nachtragen, wenn Datum und Uhrzeit in getrennten Zeilen standen (Wetter dann neu holen).
        Manuell korrigierte Meldungen bleiben unangetastet."""
        done = await execute_db(self.bot, "SELECT 1 FROM swarm_meta WHERE key='fix_v1'", fetch=True)
        ch = self.bot.get_channel(SWARM_CHANNEL_ID)
        if done or ch is None:
            return
        over = {r["message_id"] for r in await execute_db(self.bot, "SELECT message_id FROM swarm_override",
                                                           fetch=True) or []}
        no_time = {r["message_id"] for r in await execute_db(self.bot,
            "SELECT DISTINCT message_id FROM swarm_reports WHERE flight_time IS NULL", fetch=True) or []}
        n_comment = n_time = 0
        try:
            async for m in ch.history(limit=None, oldest_first=True):
                mid = str(m.id)
                if m.author.bot or mid in over or not (m.content or "").strip():
                    continue
                rows = await execute_db(self.bot, "SELECT * FROM swarm_reports WHERE message_id=?", (mid,), fetch=True)
                if not rows:
                    continue
                clean = S._clean(m.content, _roles(m))
                fields = S._fields(clean)
                p = S.parse_message(m.content, _roles(m), m.created_at)
                if not fields:
                    p["taxa"] = [{"genus": r["genus"]} for r in rows]
                    prevs = await S.previous_report(self.bot, m.author.id, m.created_at, m.id)
                    if S.comment_of(p, prevs, True):
                        await S.store(self.bot, m.id, m.author.id, m.created_at, {"taxa": []}, rows[0]["source"])
                        n_comment += 1
                        continue
                if mid in no_time and fields.get("when") and p.get("time"):
                    await execute_db(self.bot, "UPDATE swarm_reports SET flight_time=?, w_state=NULL "
                                               "WHERE message_id=? AND flight_time IS NULL", (p["time"], mid), commit=True)
                    n_time += 1
        except Exception as e:
            logger.warning("🪽 Nachbesserung abgebrochen, nächster Versuch beim nächsten Start: %s", e)
            return
        await execute_db(self.bot, "INSERT OR IGNORE INTO swarm_meta (key, value) VALUES ('fix_v1', datetime('now'))",
                         commit=True)
        logger.info("🪽 Nachbesserung: %d Kommentare entfernt, %d Uhrzeiten nachgetragen", n_comment, n_time)

    def cog_unload(self):
        self.alert_loop.cancel()
        if self.geo_loop.is_running():
            self.geo_loop.cancel()
        if self.resolve_loop.is_running():
            self.resolve_loop.cancel()
        if self.weather_loop.is_running():
            self.weather_loop.cancel()
        if self.forecast_loop.is_running():
            self.forecast_loop.cancel()

    # ── Auswertung einer Nachricht ───────────────────────────────────────────
    async def _context(self, m: discord.Message, n: int = 2) -> list[str]:
        """Die letzten n Nachrichten derselben Person vor m (Zusammenhang für die KI)."""
        out = []
        try:
            async for x in m.channel.history(before=m, limit=40):
                if x.author.id == m.author.id and (x.content or "").strip():
                    out.append(S._clean(x.content, _roles(x)))
                    if len(out) >= n:
                        break
        except Exception:
            pass
        return list(reversed(out))

    async def process(self, m: discord.Message, use_ai: bool = True, geo: bool = True) -> int:
        """Auswertung einer Nachricht (Kette siehe utils/swarm_resolve.py).
        geo=False (Einlesen des Verlaufs): keine Ortssuche und keine KI sofort; das erledigen
        geo_loop und resolve_loop im Hintergrund (OpenStreetMap erlaubt nur 1 Anfrage/s)."""
        if m.author.bot or m.webhook_id or not (m.content or "").strip():
            return 0
        p = S.parse_message(m.content, _roles(m), m.created_at)
        source = "rule"
        if not p["rule_ok"]:
            if use_ai and len(re.findall(r"\w+", m.content)) >= 4:
                ai = await asyncio.to_thread(S.ai_parse, S._clean(m.content, _roles(m)), m.created_at)
                if ai is not None:
                    keep = {k: p.get(k) for k in ("wind", "weather", "protected")}
                    p = {**keep, **ai}
                    source = "ai"
            elif not p["taxa"]:
                pass
            else:
                p["taxa"] = []           # längeres Gespräch ohne KI: nicht als Meldung zählen
        if not p.get("taxa"):
            # Nachtrag ohne Art (z. B. „Ort: Köln“): Ort an die Meldung kurz davor hängen
            if p.get("place") or p.get("region"):
                await self._fill_location(m, p)
            await S.store(self.bot, m.id, m.author.id, m.created_at, {"taxa": []}, source)
            return 0
        # Kommentar zur eigenen Meldung kurz davor („Das ist mein erster Messor-Flug“): keine neue Meldung
        free = not S._fields(S._clean(m.content, _roles(m)))
        if free:
            prevs = await S.previous_report(self.bot, m.author.id, m.created_at, m.id)
            hit = S.comment_of(p, prevs, free)
            if hit:
                await S.store(self.bot, m.id, m.author.id, m.created_at, {"taxa": []}, source)
                logger.info("🪽 Nachricht %s ist ein Kommentar zu %s, keine eigene Meldung", m.id, hit["message_id"])
                return 0
        # Art mit der Artenliste abgleichen (aktueller Name, Tippfehler)
        p["taxa"] = await asyncio.to_thread(R.canon_taxa, p["taxa"])
        raw_place = (S._fields(S._clean(m.content, _roles(m))).get("place") or "").strip()
        inherit = bool(R.INHERIT_RE.match(raw_place)) if raw_place else False
        # Ohne Ort: von der beantworteten bzw. letzten eigenen Meldung übernehmen
        if not (p.get("place") or p.get("region")):
            prev = None
            ref = getattr(m.reference, "message_id", None)
            if ref:
                r = await execute_db(self.bot, "SELECT * FROM swarm_reports WHERE message_id=? LIMIT 1",
                                     (str(ref),), fetch=True)
                prev = dict(r[0]) if r and str(r[0]["author_id"]) == str(m.author.id) else None
            prev = prev or await S.previous_of(self.bot, m.author.id, m.created_at)
            if not prev and inherit:
                prev = await R.previous_place(self.bot, m.author.id,
                                              m.created_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
            if prev:
                p.update(place=prev["place"], country=prev["country"], region=prev["region"])
                if prev.get("lat") is not None:
                    return await self._store(m, p, source, prev["lat"], prev["lon"], "inherit")
        if not p.get("abroad"):
            # KI-Ergebnis oder übernommener Ort: Land außerhalb DACH?
            p["abroad"] = S.foreign_country(p.get("place") or "") or \
                (p["country"] if p.get("country") and p["country"] not in S.DACH else None)
        lat = lon = gsrc = None
        retry = False
        if p.get("abroad"):
            # Ausland: Land merken, keine Ortssuche (Nominatim ist auf DACH begrenzt, das ergäbe Fehltreffer)
            p["country"], p["region"], gsrc = p["abroad"], "", "abroad"
        elif p.get("place") and geo:
            g, st = await geocode.locate_status(self.bot, p["place"], p.get("country") or "", p.get("region") or "")
            if st == "abroad":
                p["country"], p["region"], gsrc = g["country"], "", "abroad"
            elif g:
                lat, lon, gsrc = g["lat"], g["lon"], g["src"]
                if not p.get("region") and g.get("region"):
                    p["country"], p["region"] = g["country"], g["region"]
            elif st == "error":
                retry = True                   # später im Hintergrund erneut
            else:
                gsrc = "none"                  # Ort nicht gefunden (Region ggf. aus Rolle/Text)
        if geo:
            # KI nur, wenn Ort oder Art unklar bleiben (mit den Nachrichten davor als Zusammenhang)
            need_place = not p.get("country")
            uncertain = [t["raw"] for t in p["taxa"] if t.get("check") == "unknown"]
            if use_ai and (need_place or uncertain) and R.ai_available():
                ai = await asyncio.to_thread(R.ai_resolve, S._clean(m.content, _roles(m)), await self._context(m),
                                             p.get("date") or "", need_place, uncertain)
                p["taxa"] = R.apply_ai_taxa(p["taxa"], ai)
                ap = R.ai_place(ai) if need_place else None
                if ap and ap["country"]:
                    p.update(place=ap["place"] or p.get("place") or "", country=ap["country"], region=ap["region"])
                    gsrc = "abroad" if ap["country"] not in S.DACH else "ai"
                    if gsrc == "ai" and p["place"]:
                        g = await geocode.locate(self.bot, p["place"], p["country"], p["region"] or "")
                        if g:
                            lat, lon = g["lat"], g["lon"]
                            p["region"] = p["region"] or g.get("region") or ""
            if not p.get("country") and not p.get("place"):
                # Heimatregion nur bei Meldungen ganz ohne Ortsangabe
                h = await R.home_region(self.bot, m.author.id)
                if h:
                    p["country"], p["region"], gsrc, lat, lon = h[0], h[1], "home", None, None
                elif not retry:
                    gsrc = "unknown"
        return await self._store(m, p, source, lat, lon, gsrc)

    async def _store(self, m, p, source, lat, lon, gsrc) -> int:
        n = await S.store(self.bot, m.id, m.author.id, m.created_at, p, source, lat, lon, gsrc)
        if await R.override_of(self.bot, m.id):
            await R.apply_override(self.bot, m.id)      # Korrektur von Hand gilt weiter
        return n

    # ── Unklares im Hintergrund klären (nach dem Einlesen alter Nachrichten) ──
    @tasks.loop(minutes=10)
    async def resolve_loop(self):
        try:
            await self._resolve_once()
        except Exception as e:                     # Schleife darf nicht stehen bleiben
            logger.error("🪽 Schwarmflug · Klärung unklarer Meldungen fehlgeschlagen: %s", e, exc_info=True)

    async def _resolve_once(self):
        ch = self.bot.get_channel(SWARM_CHANNEL_ID)
        if ch is None:
            return
        rows = await execute_db(self.bot,
            "SELECT DISTINCT message_id FROM swarm_reports WHERE indoor=0 AND ("
            "(country='' AND ((geo_src IS NULL AND place='') OR geo_src='none')) OR taxon_check='unknown') "
            "ORDER BY posted_at DESC LIMIT 30", fetch=True) or []
        for r in rows:
            mid = r["message_id"]
            try:
                m = await ch.fetch_message(int(mid))
            except discord.NotFound:
                await S.remove(self.bot, mid)
                continue
            except Exception:
                return
            base = [dict(x) for x in await execute_db(self.bot, "SELECT * FROM swarm_reports WHERE message_id=?",
                                                      (mid,), fetch=True) or []]
            if not base:
                continue
            b = base[0]
            taxa = [{"genus": x["genus"], "species": x["species"], "qualifier": x["qualifier"],
                     "raw": x["raw_label"] or x["label"], "check": x["taxon_check"]} for x in base]
            p = {"taxa": taxa, "date": b["flight_date"], "time": b["flight_time"], "temp": b["temp_c"],
                 "wind": b["wind"], "weather": b["weather"], "place": b["place"], "country": b["country"],
                 "region": b["region"], "indoor": bool(b["indoor"]), "protected": b["protected"]}
            lat, lon, gsrc = b["lat"], b["lon"], b["geo_src"]
            need_place = not b["country"]
            if need_place:
                raw_place = (S._fields(S._clean(m.content, _roles(m))).get("place") or "").strip()
                if raw_place and R.INHERIT_RE.match(raw_place):
                    prev = await R.previous_place(self.bot, b["author_id"], b["posted_at"])
                    if prev:
                        p.update(place=prev["place"], country=prev["country"], region=prev["region"])
                        lat, lon, gsrc = prev["lat"], prev["lon"], "inherit"
                        need_place = False
            uncertain = [t["raw"] for t in taxa if t.get("check") == "unknown"]
            ai, ai_done = None, not R.ai_available()     # ohne KI: nichts mehr zu klären
            if (need_place or uncertain) and R.ai_available():
                ai = await asyncio.to_thread(R.ai_resolve, S._clean(m.content, _roles(m)), await self._context(m),
                                             b["flight_date"], need_place, uncertain)
                p["taxa"] = R.apply_ai_taxa(taxa, ai)
                if ai is not None:
                    ai_done = True
                    _AI_FAILS.pop(mid, None)
                else:                                   # KI-Fehler: bis zu 3 Läufe später erneut
                    _AI_FAILS[mid] = _AI_FAILS.get(mid, 0) + 1
                    ai_done = _AI_FAILS[mid] >= 3
                    if ai_done:
                        _AI_FAILS.pop(mid, None)
                        logger.warning("🐜 KI-Klärung für Meldung %s nach 3 Versuchen aufgegeben – "
                                       "unklare Taxa bleiben „unklar“", mid)
                ap = R.ai_place(ai) if need_place else None
                if ap and ap["country"]:
                    p.update(place=ap["place"] or p["place"], country=ap["country"], region=ap["region"])
                    gsrc = "abroad" if ap["country"] not in S.DACH else "ai"
                    need_place = False
                    if gsrc == "ai" and p["place"]:
                        g = await geocode.locate(self.bot, p["place"], p["country"], p["region"] or "")
                        if g:
                            lat, lon = g["lat"], g["lon"]
                            p["region"] = p["region"] or g.get("region") or ""
            for t in p["taxa"]:
                if t.get("check") == "unknown" and ai_done:
                    t["check"] = "unknown_ai"          # nicht erneut versuchen
            if need_place:
                h = await R.home_region(self.bot, b["author_id"]) if not p.get("place") else None
                if h:
                    p["country"], p["region"], gsrc, lat, lon = h[0], h[1], "home", None, None
                else:
                    gsrc = "unknown"
            posted = datetime.strptime(b["posted_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            await S.store(self.bot, mid, b["author_id"], posted, p, b["source"], lat, lon, gsrc)
            if await R.override_of(self.bot, mid):
                await R.apply_override(self.bot, mid)
            await asyncio.sleep(1)

    @resolve_loop.before_loop
    async def _before_resolve(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(180)

    async def _fill_location(self, m, p):
        since = (m.created_at - timedelta(minutes=30)).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        rows = await execute_db(self.bot,
            "SELECT DISTINCT message_id FROM swarm_reports WHERE author_id=? AND posted_at>=? AND posted_at<=? "
            "AND region='' AND place=''", (str(m.author.id), since,
            m.created_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")), fetch=True) or []
        if not rows:
            return
        c = S.foreign_country(p.get("place") or "")
        if c:
            for r in rows:
                await execute_db(self.bot, "UPDATE swarm_reports SET place=?, country=?, region='', lat=NULL, lon=NULL, "
                                           "geo_src='abroad' WHERE message_id=?", (p["place"], c, r["message_id"]),
                                 commit=True)
            return
        lat = lon = gsrc = None
        if p.get("place"):
            g = await geocode.locate(self.bot, p["place"], p.get("country") or "", p.get("region") or "")
            if g:
                lat, lon, gsrc = g["lat"], g["lon"], g["src"]
                if not p.get("region"):
                    p["country"], p["region"] = g["country"], g["region"] or ""
        for r in rows:
            await execute_db(self.bot,
                "UPDATE swarm_reports SET place=?, country=?, region=?, lat=?, lon=?, geo_src=? WHERE message_id=?",
                (p.get("place") or "", p.get("country") or "", p.get("region") or "", lat, lon, gsrc,
                 r["message_id"]), commit=True)

    # ── Kanal-Ereignisse ─────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_message(self, m: discord.Message):
        if not SWARM_CHANNEL_ID or m.channel.id != SWARM_CHANNEL_ID:
            return
        try:
            n = await self.process(m)
        except Exception as e:
            logger.error("🪽 Schwarmflug-Meldung %s nicht ausgewertet: %s", m.id, e, exc_info=True)
            return
        if n:
            try:
                await m.add_reaction(_OK)
            except discord.HTTPException:
                pass
            try:
                start = await S.season_check(self.bot, m.id)
                if start:
                    logger.info("🪽 Schwarmflug-Saison %s eröffnet: %s", start["year"], start["label"])
            except Exception as e:
                logger.warning("🪽 Saisonstart-Prüfung fehlgeschlagen: %s", e)
            try:
                from utils.achievements import check_and_grant
                await check_and_grant(self.bot, m.author, await get_user_lang(self.bot, m.author.id, None))
            except Exception as e:
                logger.debug("🪽 Erfolge: %s", e)

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent):
        if not SWARM_CHANNEL_ID or payload.channel_id != SWARM_CHANNEL_ID:
            return
        ch = self.bot.get_channel(SWARM_CHANNEL_ID)
        try:
            m = await ch.fetch_message(payload.message_id)
            await R.drop_override(self.bot, payload.message_id)   # Korrektur von Hand gilt bis zur Bearbeitung
            await self.process(m)
        except Exception as e:
            logger.info("🪽 Bearbeitung %s nicht neu ausgewertet: %s", payload.message_id, e)

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent):
        if SWARM_CHANNEL_ID and payload.channel_id == SWARM_CHANNEL_ID:
            await S.remove(self.bot, payload.message_id)

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload: discord.RawBulkMessageDeleteEvent):
        if SWARM_CHANNEL_ID and payload.channel_id == SWARM_CHANNEL_ID:
            for mid in payload.message_ids:
                await S.remove(self.bot, mid)

    # ── Admin: ganzen Verlauf einlesen ───────────────────────────────────────
    @discord.slash_command(name="swarm_rescan",
                           description="🔒 [Admin] Read the whole swarm flight channel (again)",
                           description_localizations={"de": "🔒 [Admin] Schwarmflug-Kanal komplett (neu) einlesen"})
    @discord.default_permissions(manage_messages=True)
    @admin_or_manage_messages()
    @allowed_channel()
    async def swarm_rescan(self, ctx: discord.ApplicationContext,
                           alle: discord.Option(bool, "Also re-read messages already scanned",
                                                description_localizations={"de": "Auch schon gelesene Nachrichten neu auswerten"},
                                                default=False) = False,
                           ki: discord.Option(bool, "Use AI for free-text messages (costs a little)",
                                              description_localizations={"de": "KI für Freitext nutzen (kostet etwas)"},
                                              default=False) = False):
        # Über /wartung kommt nur ctx an; die Optionen sind dann noch Option-Objekte.
        alle = alle if isinstance(alle, bool) else False
        ki = ki if isinstance(ki, bool) else False
        await ctx.defer(ephemeral=True)
        ch = self.bot.get_channel(SWARM_CHANNEL_ID) if SWARM_CHANNEL_ID else None
        if ch is None:
            await ctx.followup.send("❌ SWARM_CHANNEL_ID ist nicht gesetzt oder der Kanal ist nicht erreichbar.",
                                    ephemeral=True)
            return
        if self._scan_running:
            await ctx.followup.send("⏳ Das Einlesen läuft bereits.", ephemeral=True)
            return
        self._scan_running = True
        # Läuft im Hintergrund: Discord erlaubt die Antwort auf einen Befehl nur 15 Minuten lang.
        self.bot.loop.create_task(self._rescan_job(ctx.author, ch, alle, ki))
        await ctx.followup.send("⏳ Ich lese den Schwarmflug-Kanal jetzt im Hintergrund ein. Das dauert ein paar "
                                "Minuten; das Ergebnis schicke ich dir per PN. Die Orte löse ich danach nach und nach "
                                "auf (OpenStreetMap erlaubt nur eine Anfrage pro Sekunde).", ephemeral=True)

    async def _rescan_job(self, user, ch, alle: bool, ki: bool):
        t0 = time.monotonic()
        n_msg = n_rep = n_skip = 0
        err = ""
        try:
            seen = set() if alle else {r["message_id"] for r in await execute_db(
                self.bot, "SELECT message_id FROM swarm_scanned", fetch=True) or []}
            async for m in ch.history(limit=None, oldest_first=True):
                if str(m.id) in seen:
                    n_skip += 1
                    continue
                try:
                    n_rep += await self.process(m, use_ai=ki, geo=False)
                except Exception as e:
                    logger.warning("🪽 Rescan %s: %s", m.id, e)
                n_msg += 1
                if n_msg % 25 == 0:
                    await asyncio.sleep(0)          # andere Befehle zwischendurch beantworten
                if n_msg % 500 == 0:
                    logger.info("🪽 Rescan: %d Nachrichten ausgewertet …", n_msg)
        except Exception as e:
            err = str(e)[:300]
            logger.error("🪽 Rescan abgebrochen: %s", e, exc_info=True)
        finally:
            self._scan_running = False
        pending = await execute_db(self.bot, "SELECT COUNT(DISTINCT place || '|' || country || '|' || region) AS n "
                                             "FROM swarm_reports WHERE place<>'' AND lat IS NULL AND geo_src IS NULL",
                                   fetch=True)
        n_geo = pending[0]["n"] if pending else 0
        logger.info("🪽 Rescan fertig: %d Nachrichten, %d Meldungen, %d übersprungen, %d Orte offen",
                    n_msg, n_rep, n_skip, n_geo)
        e = discord.Embed(title="🪽 Schwarmflug-Kanal eingelesen" if not err else "⚠️ Einlesen abgebrochen",
                          color=ADMIN_COLOR,
                          description=f"Nachrichten ausgewertet: **{n_msg}**\nMeldungen (Art je Nachricht): **{n_rep}**\n"
                                      f"Übersprungen (schon gelesen): {n_skip}\nDauer: {time.monotonic() - t0:.0f} s\n"
                                      f"Orte zum Auflösen: {n_geo} (läuft im Hintergrund, etwa {max(1, n_geo // 50)} Min.)"
                                      + (f"\n\nFehler: {err}" if err else ""))
        if BOARD_PUBLIC_URL:
            e.add_field(name="Radar", value=f"{BOARD_PUBLIC_URL}/schwarmflug", inline=False)
        try:
            await user.send(embed=e)
        except (discord.Forbidden, discord.HTTPException):
            pass

    # ── Orte im Hintergrund auflösen (nach dem Einlesen) ─────────────────────
    @tasks.loop(minutes=5)
    async def geo_loop(self):
        try:
            await self._geo_once()
        except Exception as e:                     # Schleife darf nicht stehen bleiben
            logger.error("🪽 Schwarmflug · Ortsauflösung fehlgeschlagen: %s", e, exc_info=True)

    async def _geo_once(self):
        rows = [dict(r) for r in await execute_db(self.bot,
            "SELECT place, country, region, COUNT(*) AS n FROM swarm_reports WHERE place<>'' AND lat IS NULL "
            "AND geo_src IS NULL GROUP BY place, country, region ORDER BY n DESC LIMIT 200", fetch=True) or []]
        for r in rows:
            c = S.foreign_country(r["place"])
            if c:
                await execute_db(self.bot, "UPDATE swarm_reports SET country=?, region='', geo_src='abroad' "
                                           "WHERE place=? AND lat IS NULL", (c, r["place"]), commit=True)
                continue
            try:
                g, st = await geocode.locate_status(self.bot, r["place"], r["country"] or "", r["region"] or "")
            except Exception as e:
                logger.info("🗺️ Ortsauflösung: %s", e)
                return
            if st == "error":
                logger.info("🗺️ Ortsauflösung pausiert (OpenStreetMap nicht erreichbar), nächster Versuch in 5 Min.")
                return
            if st == "abroad":
                await execute_db(self.bot, "UPDATE swarm_reports SET country=?, region='', geo_src='abroad' "
                                           "WHERE place=? AND country=? AND region=? AND lat IS NULL",
                                 (g["country"], r["place"], r["country"], r["region"]), commit=True)
                continue
            if g:
                await execute_db(self.bot,
                    "UPDATE swarm_reports SET lat=?, lon=?, geo_src=?, country=CASE WHEN region='' THEN ? ELSE country END, "
                    "region=CASE WHEN region='' THEN ? ELSE region END "
                    "WHERE place=? AND country=? AND region=? AND lat IS NULL",
                    (g["lat"], g["lon"], g["src"], g["country"] or "", g.get("region") or "",
                     r["place"], r["country"], r["region"]), commit=True)
            else:
                await execute_db(self.bot, "UPDATE swarm_reports SET geo_src='none' WHERE place=? AND country=? "
                                           "AND region=? AND lat IS NULL", (r["place"], r["country"], r["region"]),
                                 commit=True)

    @geo_loop.before_loop
    async def _before_geo(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(60)

    # ── /schwarmflug ─────────────────────────────────────────────────────────
    @discord.slash_command(name="schwarmflug", description="Swarm flight radar: what flew recently",
                           description_localizations={"de": "Schwarmflug-Radar: was zuletzt geflogen ist"})
    @allowed_channel()
    async def schwarmflug(self, ctx: discord.ApplicationContext,
                          zeitraum: discord.Option(  # type: ignore[valid-type]
                              str, "Time span", name_localizations={"en-US": "period"},
                              description_localizations={"de": "Zeitraum", "en-US": "Time span"},
                              choices=[
                                  discord.OptionChoice(name="48 Stunden", value="48h",
                                                       name_localizations={"en-US": "48 hours"}),
                                  discord.OptionChoice(name="1 Woche", value="7d",
                                                       name_localizations={"en-US": "1 week"}),
                                  discord.OptionChoice(name="1 Monat", value="30d",
                                                       name_localizations={"en-US": "1 month"}),
                              ], required=False, default="48h") = "48h"):
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        span = zeitraum if zeitraum in ("48h", "7d", "30d") else "48h"
        hours = {"48h": 48, "7d": 7 * 24, "30d": 30 * 24}[span]
        since = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%d")
        rs = await S.rows(self.bot, since)
        cnt: dict = {}
        for r in rs:
            reg = S.region_name(r["country"], r["region"]) if r["region"] else ""
            cnt.setdefault(r["label"], set()).add(reg)
        ranked = sorted(cnt.items(), key=lambda x: -len(x[1]))
        lines = [f"• **{k}**" + (f" ({', '.join(sorted(x for x in v if x))[:120]})" if any(v) else "")
                 for k, v in ranked[:15]]
        if len(ranked) > 15:
            lines.append(l10n.get("swarm_cmd_more", lang, n=len(ranked) - 15))
        zeit = l10n.get(f"swarm_span_{span}", lang)
        e = discord.Embed(title=l10n.get("swarm_cmd_title", lang, zeit=zeit), color=EMBED_COLOR,
                          description="\n".join(lines) if lines else l10n.get("swarm_cmd_none", lang, zeit=zeit))
        if BOARD_PUBLIC_URL:
            e.add_field(name="🗺️", value=l10n.get("swarm_cmd_link", lang, url=f"{BOARD_PUBLIC_URL}/schwarmflug"),
                        inline=False)
        await ctx.respond(embed=e, ephemeral=True)

    # ── Schwarmflug-Alarm ────────────────────────────────────────────────────
    @tasks.loop(minutes=5)
    async def alert_loop(self):
        try:
            await self._alert_once()
        except Exception as e:                     # Schleife darf nicht stehen bleiben
            logger.error("🪽 Schwarmflug · Alarm-PNs fehlgeschlagen: %s", e, exc_info=True)

    async def _alert_once(self):
        since = (datetime.now(timezone.utc) - timedelta(hours=_ALERT_WINDOW_H)).strftime("%Y-%m-%d %H:%M:%S")
        reps = [dict(r) for r in await execute_db(self.bot,
            f"SELECT * FROM swarm_reports WHERE posted_at>=? AND indoor=0 AND {S.DACH_SQL}", (since,), fetch=True) or []]
        await execute_db(self.bot, "DELETE FROM swarm_alert_sent WHERE message_id NOT LIKE 'start-%' AND "
                         "message_id NOT IN (SELECT message_id FROM swarm_reports WHERE posted_at>=?)",
                         (since,), commit=True)
        await self._season_notices()
        if not reps:
            return
        alerts = [dict(r) for r in await execute_db(self.bot, "SELECT * FROM swarm_alerts", fetch=True) or []]
        if not alerts:
            return
        sent = {(r["user_id"], r["message_id"]) for r in await execute_db(self.bot,
            "SELECT user_id, message_id FROM swarm_alert_sent", fetch=True) or []}
        todo: dict = {}
        for a in alerts:
            if a["taxon"] == "*":
                continue                   # Saisonstart-PN, siehe _season_notices
            parts = a["taxon"].split()
            for r in reps:
                if str(r["author_id"]) == str(a["user_id"]) or (a["user_id"], r["message_id"]) in sent:
                    continue
                if r["genus"] != parts[0] or (len(parts) > 1 and r["species"] != parts[1]):
                    continue
                if a["country"] and (r["country"] != a["country"] or (a["region"] and r["region"] != a["region"])):
                    continue
                todo.setdefault(a["user_id"], {})[r["message_id"]] = r
        for uid, msgs in todo.items():
            if is_quiet(uid):
                continue                   # nach der Ruhezeit (falls noch im Zeitfenster)
            await self._send_alert(uid, list(msgs.values()))

    async def _season_notices(self):
        """PN „Saison eröffnet“ an alle mit Alarm „*“ (Mein Konto), höchstens 3 Tage nach dem Start."""
        start = S.season_now()
        if not start:
            return
        try:
            d0 = datetime.fromisoformat(start["created_at"]).replace(tzinfo=timezone.utc)
        except ValueError:
            return
        if datetime.now(timezone.utc) - d0 > timedelta(days=3):
            return
        key = f"start-{start['year']}"
        subs = await execute_db(self.bot, "SELECT DISTINCT user_id FROM swarm_alerts WHERE taxon='*' AND user_id NOT IN "
                                          "(SELECT user_id FROM swarm_alert_sent WHERE message_id=?)", (key,), fetch=True) or []
        ch = self.bot.get_channel(SWARM_CHANNEL_ID)
        gid = getattr(getattr(ch, "guild", None), "id", None)
        for r in subs:
            uid = r["user_id"]
            if is_quiet(uid) or str(uid) == str(start["author_id"]):
                continue                   # Ruhezeit: beim nächsten Lauf erneut

            def embed_for(lang):
                where = S.region_name(start["country"], start["region"]) if start["region"] else "?"
                fd = start["flight_date"]
                e = discord.Embed(title=l10n.get("swarm_start_title", lang, y=start["year"]), color=EMBED_COLOR,
                                  description=l10n.get("swarm_start_body", lang, label=start["label"], where=where,
                                                       d=f"{fd[8:10]}.{fd[5:7]}."))
                if gid:
                    e.add_field(name="Discord", value=f"https://discord.com/channels/{gid}/{SWARM_CHANNEL_ID}/{start['message_id']}")
                if BOARD_PUBLIC_URL:
                    e.set_footer(text=l10n.get("swarm_alert_footer", lang, url=f"{BOARD_PUBLIC_URL}/konto#schwarmflug"))
                return e
            if await self._dm(uid, embed_for, "Saisonstart-PN") is None:
                continue                   # vorübergehend → nächster Lauf
            await execute_db(self.bot, "INSERT OR IGNORE INTO swarm_alert_sent (user_id, message_id) VALUES (?,?)",
                             (uid, key), commit=True)

    # ── Wetter zur Flugzeit (Open-Meteo) ─────────────────────────────────────
    @tasks.loop(minutes=20)
    async def weather_loop(self):
        try:
            from utils import weather
            try:
                n = await weather.backfill(self.bot)
                logger.info("🌦️ Wetter-Takt: %d nachgetragen", n)
            except Exception as e:
                logger.warning("🌦️ Wetter-Nachtrag fehlgeschlagen: %s", e, exc_info=True)
        except Exception:
            logger.error("❌ Schleife Swarm.weather_loop fehlgeschlagen – nächster Lauf folgt", exc_info=True)

    @weather_loop.before_loop
    async def _before_weather(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(align_delay_seconds(20 * 60) + 7 * 60)

    # ── Prognose ─────────────────────────────────────────────────────────────
    @tasks.loop(minutes=10)
    async def forecast_loop(self):
        try:
            from utils import forecast as FC
            now = datetime.now(BERLIN)
            day = now.date().isoformat()
            try:
                logger.info("🔮 Prognose-Takt %s: frei Lernen %.0f, Wetter %.0f, Pause %.0f s", now.strftime("%H:%M"),
                            await FC.budget_left(self.bot, "train"), await FC.budget_left(self.bot, "weather"), FC.cooling())
            except Exception as e:
                logger.warning("🔮 Budget nicht lesbar: %s", e, exc_info=True)
            try:
                if not await FC.points(self.bot) or (now.weekday() == 0 and now.hour == 4 and now.minute < 10):
                    await FC.build_points(self.bot)
            except Exception as e:
                logger.warning("🔮 Prognosepunkte fehlgeschlagen: %s", e, exc_info=True)
            in_season = now.month in FC.SEASON
            # Lernen zuerst, damit ein Fehler beim Modelltraining das Nachladen nicht blockiert
            if not in_season or now.hour < 5 or now.hour >= 22:
                try:
                    got = await FC.train_fetch(self.bot, max_requests=60)
                    if got and await FC.train_pending(self.bot) == 0:
                        await FC.train_models(self.bot)
                except Exception as e:
                    logger.warning("🔮 Lerndaten fehlgeschlagen: %s", e, exc_info=True)
            try:
                # Ohne Modelle höchstens einmal am Tag neu rechnen (sonst läuft das schwere Training alle 10 Minuten)
                if not await FC.models(self.bot):
                    last = await execute_db(self.bot, "SELECT value FROM swarm_meta WHERE key='models_try'", fetch=True)
                    if not last or last[0]["value"] != day:
                        await execute_db(self.bot, "INSERT INTO swarm_meta (key, value) VALUES ('models_try', ?) "
                                                   "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (day,), commit=True)
                        await FC.train_models(self.bot)
                # Lerndaten-Karten einmalig nachholen, falls Modelle da sind, die Karten aber noch fehlen
                if not await execute_db(self.bot, "SELECT 1 FROM fc_climate LIMIT 1", fetch=True) and \
                        any(m["kind"] == "model" for m in (await FC.models(self.bot)).values()):
                    await FC.build_maps(self.bot)
            except Exception as e:
                logger.warning("🔮 Modelltraining fehlgeschlagen: %s", e, exc_info=True)
            try:
                if now.weekday() == 0 and now.hour == 3 and now.minute < 10:
                    await FC.train_models(self.bot)                   # wöchentlich mit neuen Meldungen
                if not in_season:
                    return
                # Jüngster fälliger Slot (auch nach Neustart oder verspätetem Lauf); ältere offene Slots
                # gelten als überholt. Versuche zählen nur im Speicher – nach einem Neustart neu ab 1.
                for k in [k for k in _FC_TRIES if k[0] != day]:
                    _FC_TRIES.pop(k, None)
                done_rows = await execute_db(self.bot, "SELECT slot FROM fc_runs WHERE day=?", (day,), fetch=True) or []
                slot, overdue = _pick_slot(FC.RUN_SLOTS, {int(r["slot"]) for r in done_rows}, now.hour)
                for h in overdue:
                    _FC_TRIES.pop((day, h), None)
                    if await execute_db(self.bot, "INSERT OR IGNORE INTO fc_runs (day, slot) VALUES (?,?)",
                                        (day, h), commit=True):
                        logger.warning("🔮 Prognose-Lauf %s Uhr verpasst (überholt durch späteren Slot)", h)
                if slot is not None:
                    # Erledigt erst mit Daten (oder nach _FC_MAX_TRIES Versuchen); sonst nächster
                    # 10-Minuten-Lauf erneut – auch wenn der Lauf ohne Exception „leer“ endet.
                    key = (day, slot)
                    tries = _FC_TRIES[key] = _FC_TRIES.get(key, 0) + 1
                    res = None
                    try:
                        res = await FC.run_forecast(self.bot)
                    finally:
                        await _finish_slot(self.bot, day, slot, tries, res, now)
                if 18 <= now.hour < 21:
                    last = await execute_db(self.bot, "SELECT 1 FROM fc_runs WHERE day=? AND slot=18", (day,), fetch=True)
                    failed = await execute_db(self.bot, "SELECT 1 FROM bot_flags WHERE key='fc_failed_18' AND value=?",
                                              (day,), fetch=True)
                    if last and failed:
                        if _FC_SKIP_LOGGED.get("day") != day:
                            _FC_SKIP_LOGGED["day"] = day
                            logger.warning("🔮 18-Uhr-Lauf aufgegeben – Abend-PNs und Post entfallen heute "
                                           "(keine aktuelle Prognose)")
                    elif last:
                        tomorrow = (now.date() + timedelta(days=1)).isoformat()
                        await self._forecast_dms(tomorrow)
                        if SWARM_FORECAST_POST:
                            await self._forecast_post(tomorrow)
            except Exception as e:
                logger.warning("🔮 Prognose fehlgeschlagen: %s", e, exc_info=True)
        except Exception:
            logger.error("❌ Schleife Swarm.forecast_loop fehlgeschlagen – nächster Lauf folgt", exc_info=True)

    @forecast_loop.before_loop
    async def _before_fc(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(align_delay_seconds(10 * 60) + 90)

    def _fc_lines(self, items: list, lang: str, show_level: bool = True) -> list[str]:
        out = []
        for e in items:
            extra = []
            if e["h_from"] is not None:
                extra.append(l10n.get("fc_hours", lang, a=e["h_from"], b=e["h_to"]))
            if e["temp"] is not None:
                extra.append(l10n.get("fc_temp", lang, t=e["temp"]))
            lvl = (" " + l10n.get(f"fc_level_{e['level']}", lang)) if show_level else ""
            out.append(f"• **{e['taxon']}**{lvl}: {', '.join(e['regions'])}" + (f" ({', '.join(extra)})" if extra else ""))
        return out

    async def _forecast_dms(self, day: str):
        """Abend-PN für morgen an alle mit Schwarmflug-Alarm, ab der Stufe aus Mein Konto."""
        from utils import forecast as FC
        alerts = [dict(r) for r in await execute_db(self.bot, "SELECT * FROM swarm_alerts WHERE taxon<>'*'",
                                                    fetch=True) or []]
        if not alerts:
            return
        prefs = {r["user_id"]: r["level"] for r in await execute_db(self.bot, "SELECT * FROM fc_pref", fetch=True) or []}
        sent = {r["user_id"] for r in await execute_db(self.bot, "SELECT user_id FROM fc_sent WHERE day=?", (day,),
                                                       fetch=True) or []}
        rows = await FC.by_region(self.bot, day, 1)
        by_user: dict = {}
        for a in alerts:
            by_user.setdefault(a["user_id"], []).append(a)
        for uid, al in by_user.items():
            pref = prefs.get(uid, "rare")
            if pref == "off" or uid in sent or is_quiet(uid):
                continue
            need = FC.LEVEL_OF_PREF.get(pref, 3)
            hits = [r for r in rows if r["level"] >= need and any(
                FC.taxon_matches(a["taxon"], r["taxon"]) and (not a["country"] or (
                    a["country"] == r["country"] and (not a["region"] or a["region"] == r["region"]))) for a in al)]
            if not hits:
                continue

            def embed_for(lang, hits=hits):
                d = date.fromisoformat(day)
                e = discord.Embed(title=l10n.get("fc_dm_title", lang, d=d.strftime("%d.%m.")), color=EMBED_COLOR,
                                  description=l10n.get("fc_dm_intro", lang) + "\n" +
                                  "\n".join(self._fc_lines(FC.condense(hits, 8, 4), lang)) + "\n\n" +
                                  l10n.get("fc_disclaimer", lang))
                if BOARD_PUBLIC_URL:
                    e.set_footer(text=l10n.get("fc_dm_footer", lang, url=f"{BOARD_PUBLIC_URL}/konto#schwarmflug"))
                return e
            if await self._dm(uid, embed_for, "Prognose-PN") is None:
                continue                   # vorübergehend → nächster 10-Minuten-Lauf bis 21 Uhr
            await execute_db(self.bot, "INSERT OR IGNORE INTO fc_sent (user_id, day) VALUES (?,?)", (uid, day), commit=True)

    async def _forecast_post(self, day: str):
        """Ein Post am Vorabend, nur bei sehr guten Chancen (Stufe 3, nur gelernte Modelle)."""
        from utils import forecast as FC
        if await execute_db(self.bot, "SELECT 1 FROM fc_posts WHERE day=?", (day,), fetch=True):
            return
        ch = self.bot.get_channel(SWARM_CHANNEL_ID)
        if ch is None:
            return
        items = FC.condense(await FC.by_region(self.bot, day, 3), 6, 5)
        if not items:
            await execute_db(self.bot, "INSERT OR IGNORE INTO fc_posts (day, message_id) VALUES (?,?)",
                             (day, None), commit=True)
            return
        lang = await get_guild_lang(self.bot, ch.guild.id) if getattr(ch, "guild", None) else "de"
        d = date.fromisoformat(day)
        e = discord.Embed(title=l10n.get("fc_post_title", lang, d=d.strftime("%d.%m.")), color=EMBED_COLOR,
                          description=l10n.get("fc_post_intro", lang) + "\n" + "\n".join(self._fc_lines(items, lang, show_level=False)) +
                          "\n\n" + l10n.get("fc_post_outro", lang))
        e.set_footer(text=l10n.get("fc_post_footer", lang) + (f" · {BOARD_PUBLIC_URL}/schwarmflug" if BOARD_PUBLIC_URL else ""))
        # Vor dem Senden vormerken: scheitert danach nur das Speichern der ID, kommt kein Doppelpost.
        await execute_db(self.bot, "INSERT OR IGNORE INTO fc_posts (day, message_id) VALUES (?,?)",
                         (day, None), commit=True)
        try:
            msg = await ch.send(embed=e)
        except discord.Forbidden as ex:
            logger.warning("🔮 Prognose-Post nicht erlaubt (fehlende Rechte im Kanal) – heute kein Post: %s", ex)
            return
        except Exception as ex:                    # HTTP-Fehler, Timeout …: Vormerkung zurücknehmen
            await execute_db(self.bot, "DELETE FROM fc_posts WHERE day=? AND message_id IS NULL", (day,), commit=True)
            logger.warning("🔮 Prognose-Post fehlgeschlagen (nächster Versuch in 10 Minuten bis 21 Uhr): %s", ex)
            return
        try:
            await execute_db(self.bot, "UPDATE fc_posts SET message_id=? WHERE day=?", (str(msg.id), day), commit=True)
        except Exception as ex:
            logger.warning("🔮 Prognose-Post gesendet, ID nicht gespeichert: %s", ex)

    @discord.slash_command(name="swarm_season_reset",
                           description="🔒 [Admin] Show the nuptial flight season start and discard a wrong one",
                           description_localizations={"de": "🔒 [Admin] Saisonstart anzeigen und einen falschen verwerfen"})
    @discord.default_permissions(manage_messages=True)
    @admin_or_manage_messages()
    @allowed_channel()
    async def swarm_season_reset(self, ctx: discord.ApplicationContext,
                                 verwerfen: discord.Option(bool, "Discard the current season start",
                                                           description_localizations={"de": "Aktuellen Saisonstart verwerfen"},
                                                           default=False) = False):
        verwerfen = verwerfen if isinstance(verwerfen, bool) else False
        await ctx.defer(ephemeral=True)
        y = datetime.now(BERLIN).year
        cur = S.SEASON.get(y)
        lines = []
        if cur:
            lines.append(f"Saisonstart {y}: **{cur['label']}** am {cur['flight_date']} "
                         f"({S.region_name(cur['country'], cur['region'])}), Nachricht {cur['message_id']}")
        else:
            lines.append(f"Für {y} gibt es noch keinen bestätigten Saisonstart.")
        if cur and not verwerfen:
            lines.append("Mit `verwerfen:true` wird er verworfen; die Meldung zählt dann nicht mehr. "
                         "Direkt über `/swarm_season_reset verwerfen:true` (über /wartung nur anzeigen).")
        if cur and verwerfen:
            await S.season_reset(self.bot, y)
            new = await S.season_check(self.bot)
            lines.append("✅ Verworfen. " + (f"Neuer Saisonstart: **{new['label']}** am {new['flight_date']}."
                                            if new else "Es gibt gerade keinen anderen bestätigten Kandidaten."))
        await ctx.followup.send(embed=discord.Embed(title="🎉 Schwarmflug-Saisonstart", color=ADMIN_COLOR,
                                                    description="\n".join(lines)), ephemeral=True)

    @discord.slash_command(name="swarm_forecast",
                           description="🔒 [Admin] Run the nuptial flight forecast now and relearn the models",
                           description_localizations={"de": "🔒 [Admin] Schwarmflug-Prognose jetzt rechnen und Modelle neu lernen"})
    @discord.default_permissions(manage_messages=True)
    @admin_or_manage_messages()
    @allowed_channel()
    async def swarm_forecast(self, ctx: discord.ApplicationContext):
        from utils import forecast as FC
        await ctx.defer(ephemeral=True)
        t0 = time.monotonic()
        pts = await FC.build_points(self.bot)
        got = await FC.train_fetch(self.bot, max_requests=40)
        mods = await FC.train_models(self.bot)
        res = await FC.run_forecast(self.bot)
        pend = await FC.train_pending(self.bot)
        bud = await FC.budget_today(self.bot)
        e = discord.Embed(title="🔮 Schwarmflug-Prognose", color=ADMIN_COLOR, description="\n".join([
            f"Punkte: {pts['grid']} Gitter, {pts['hot']} Hotspots ({pts['train']} Lernpunkte)",
            f"Lerndaten: {got} Punkt-Jahre geladen, {pend} offen",
            f"Modelle: {mods['model']} gelernt, {mods['rule']} Regeln",
            f"Vorhersage: {res.get('pred', 0)} Einträge" + (f" ({res['skipped']})" if res.get("skipped") else ""),
            "Open-Meteo heute: " + (", ".join(f"{k} {v:g}" for k, v in bud.items()) or "0"),
            f"Dauer: {time.monotonic() - t0:.0f} s"]))
        await ctx.followup.send(embed=e, ephemeral=True)

    # ── /schwarmflug_vorlage ─────────────────────────────────────────────────
    @discord.slash_command(name="schwarmflug_vorlage",
                           description="Fill in a nuptial flight report using the channel template and copy it",
                           description_localizations={"de": "Schwarmflug-Meldung nach Vorlage ausfüllen und Text kopieren"})
    @allowed_channel()
    async def schwarmflug_vorlage(
        self, ctx: discord.ApplicationContext,
        art: discord.Option(str, "Species or genus (suggestions as you type)",
                            description_localizations={"de": "Art oder Gattung (Vorschläge beim Tippen)"},
                            autocomplete=_ac_taxon_ref, max_length=80),
        region: discord.Option(str, "Federal state / canton (region role)",
                               description_localizations={"de": "Bundesland / Kanton (Regionsrolle)"},
                               autocomplete=_ac_region_ref, required=False, max_length=60, default="") = "",
    ):
        lang = await get_user_lang(self.bot, ctx.author.id, ctx.guild_id)
        role, reg_txt = None, ""
        if region:
            hit = S.region_from_name(region)
            guild = ctx.guild or getattr(self.bot.get_channel(SWARM_CHANNEL_ID), "guild", None)
            if hit and guild:
                nm = S.region_name(*hit).lower()
                role = next((r for r in guild.roles if r.name.lower().lstrip("@ ") == nm), None)
            reg_txt = role.mention if role else (S.region_name(*hit) if hit else region.strip())
        view = SwarmWizard(ctx.author.id, lang, art.strip(), reg_txt, bool(role))
        await ctx.send_modal(_SwPart1(view))

    async def _dm(self, uid, embed_for, what: str):
        """PN mit dem Embed aus embed_for(lang). True = zugestellt, False = endgültig nicht
        zustellbar (DMs gesperrt / Person weg), None = vorübergehender Fehler → später erneut."""
        try:
            user = self.bot.get_user(int(uid)) or await self.bot.fetch_user(int(uid))
            lang = await get_user_lang(self.bot, uid, None)
            await user.send(embed=embed_for(lang))
            return True
        except (discord.Forbidden, discord.NotFound, ValueError) as e:
            logger.info("🪽 %s an %s nicht zustellbar: %s", what, uid, e)
            return False
        except Exception as e:
            logger.warning("🪽 %s an %s fehlgeschlagen, neuer Versuch beim nächsten Lauf: %s", what, uid, e)
            return None

    async def _send_alert(self, uid, reps):
        res = await self._dm(uid, lambda lang: self._alert_embed(lang, reps), "Schwarmflug-Alarm")
        if res is None:
            return                                 # nicht als gesendet merken → nächster Lauf
        for r in reps:
            await execute_db(self.bot, "INSERT OR IGNORE INTO swarm_alert_sent (user_id, message_id) VALUES (?,?)",
                             (uid, r["message_id"]), commit=True)

    def _alert_embed(self, lang, reps):
        ch = self.bot.get_channel(SWARM_CHANNEL_ID)
        gid = getattr(getattr(ch, "guild", None), "id", None)
        lines = []
        for r in reps[:10]:
            where = S.region_name(r["country"], r["region"]) if r["region"] else ""
            when = (r["flight_time"] or "") + (" Uhr" if r["flight_time"] and lang == "de" else "")
            link = f"https://discord.com/channels/{gid}/{SWARM_CHANNEL_ID}/{r['message_id']}" if gid else ""
            temp = f", {r['temp_c']:g} °C" if r["temp_c"] is not None else ""
            lines.append(f"• **{r['label']}** {where} {when}{temp} {link}".replace("  ", " "))
        e = discord.Embed(title=l10n.get("swarm_alert_title", lang), color=EMBED_COLOR,
                          description=l10n.get("swarm_alert_intro", lang) + "\n" + "\n".join(lines))
        if BOARD_PUBLIC_URL:
            e.set_footer(text=l10n.get("swarm_alert_footer", lang, url=f"{BOARD_PUBLIC_URL}/konto#schwarmflug"))
        return e

    @alert_loop.before_loop
    async def _before(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(align_delay_seconds(5 * 60))


def setup(bot):
    bot.add_cog(Swarm(bot))
