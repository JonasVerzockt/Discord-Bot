# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Sicherheit (Paket 7):
  • Google Sheets: Texte, die als Formel gelten würden (=, +, -, @), werden entschärft
  • @everyone/@here global gesperrt
  • Mitglieder-CSRF an den Sitzungsstand gebunden (nach „überall abmelden“ neu)
  • Upvote: eine Stimme pro IP und Eintrag – auch ohne Cookie
  • ICS: nur http(s)-Links ohne Steuerzeichen, RRULE nur mit RFC-Zeichen
  • /ch_delivery add: ohne Mod-Rechte nur Vorschlag, zählt erst nach Freigabe
  • Artenkarte (PNG): 1 h im Speicher statt bei jedem Abruf neu gerendert
"""
import asyncio
from pathlib import Path
from types import SimpleNamespace

import board_snapshot as BS

ROOT = Path(__file__).resolve().parent.parent


def test_sheet_cells_cannot_be_formulas():
    from utils.sheet import safe_cell, safe_row
    assert safe_cell('=IMPORTXML("https://x","//a")') == '\'=IMPORTXML("https://x","//a")'
    assert safe_row(["+1", "-x", "@a", "ok", 4.5, None]) == ["'+1", "'-x", "'@a", "ok", 4.5, None]


def test_everyone_mentions_blocked_globally():
    src = (ROOT / "main.py").read_text(encoding="utf-8")
    assert "AllowedMentions(everyone=False" in src


def test_member_csrf_changes_after_logout_everywhere(monkeypatch):
    from utils import account as A
    from web.core import security as S
    uid = "880000000000000555"
    monkeypatch.setitem(A._PREFS, uid, {**A.DEFAULTS, "logout_before": 0})
    before = S._member_csrf(uid)
    monkeypatch.setitem(A._PREFS, uid, {**A.DEFAULTS, "logout_before": 1765000000})
    assert S._member_csrf(uid) != before


def test_upvote_once_per_ip_even_without_cookie():
    from aiohttp.test_utils import TestClient, TestServer
    from web import build_app

    async def run():
        from utils.board_db import board_init, board_exec, board_one
        from utils.db import init_db
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        await board_init()
        sid = await board_exec("INSERT INTO board_submissions (type,title,body,status) "
                               "VALUES ('idea','Upvote-Test','x','approved')")
        async with TestClient(TestServer(build_app(bot))) as c:
            for _ in range(3):
                c.session.cookie_jar.clear()                       # Cookie löschen hilft nicht mehr
                await c.post(f"/upvote/{sid}", headers={"Sec-Fetch-Site": "same-origin"}, allow_redirects=False)
        n = await board_one("SELECT COUNT(*) AS n FROM board_votes WHERE submission_id=?", (sid,))
        await board_exec("DELETE FROM board_votes WHERE submission_id=?", (sid,))
        await board_exec("DELETE FROM board_submissions WHERE id=?", (sid,))
        return n["n"]
    assert asyncio.run(run()) == 1


def test_ics_url_and_rrule_validated():
    from web.features.events import _RRULE_OK, _ics_uri
    assert _ics_uri("https://ameisen.example/termin?id=1") == "https://ameisen.example/termin?id=1"
    assert _ics_uri("https://x.de\r\nATTENDEE:mailto:a@b") == ""                 # keine Zeilen einschleusen
    assert _ics_uri("javascript:alert(1)") == "" and _ics_uri("ftp://x.de/a") == ""
    assert _RRULE_OK.fullmatch("FREQ=MONTHLY;BYDAY=-1SA;UNTIL=20271231T000000Z")
    assert not _RRULE_OK.fullmatch("FREQ=DAILY\r\nX-EVIL:1")


def _ctx(bot, uid, mod):
    perms = SimpleNamespace(administrator=False, manage_messages=mod)
    sent = []

    async def respond(msg, **k):
        sent.append(msg)
    return SimpleNamespace(bot=bot, author=SimpleNamespace(id=uid, guild_permissions=perms),
                           guild=SimpleNamespace(id=1), guild_id=1, channel_id=5, respond=respond, sent=sent)


def test_ch_delivery_suggestion_needs_approval(monkeypatch):
    import cogs.shop_admin as SA

    async def go():
        from utils.db import init_db, execute_db
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        shops = await SA.load_shop_data(bot)
        sid, sd = next((k, v) for k, v in shops.items() if isinstance(v, dict) and v.get("name"))
        await execute_db(bot, "DELETE FROM ch_delivery_shops WHERE shop_id=?", (sid,), commit=True)
        monkeypatch.setattr(SA, "MOD_LOG_CHANNEL_ID", 0)
        cog = SA.ShopAdminCog(bot)
        await SA.ShopAdminCog.ch_delivery_add.callback(cog, _ctx(bot, 111, False), sd["name"])
        pending = await execute_db(bot, "SELECT approved FROM ch_delivery_shops WHERE shop_id=?", (sid,), fetch=True)
        await SA.ShopAdminCog.ch_delivery_approve.callback(cog, _ctx(bot, 222, True), sd["name"])
        after = await execute_db(bot, "SELECT approved FROM ch_delivery_shops WHERE shop_id=?", (sid,), fetch=True)
        await execute_db(bot, "DELETE FROM ch_delivery_shops WHERE shop_id=?", (sid,), commit=True)
        return pending[0]["approved"], after[0]["approved"]
    assert asyncio.run(go()) == (0, 1)


def test_ch_readers_only_use_approved_shops():
    for f in ("cogs/notifications.py", "cogs/user_settings.py", "web/features/species.py", "utils/ai_tools.py"):
        src = (ROOT / f).read_text(encoding="utf-8")
        assert "FROM ch_delivery_shops WHERE approved=1" in src, f


def test_species_card_cached(monkeypatch):
    from web.features import species as SP
    from utils import directory as dirx, species_card
    calls = []
    monkeypatch.setattr(SP, "_CARD_CACHE", {})
    monkeypatch.setattr(dirx, "find_species", lambda n: {"name": "Lasius niger", "key": "lasius niger"})
    monkeypatch.setattr(dirx, "price_trend", lambda sp, m: [])
    monkeypatch.setattr(species_card, "render", lambda *a, **k: calls.append(1) or b"PNG")

    async def go(c):
        return [(await c.get("/art/lasius-niger/karte.png?lang=de")).status for _ in range(3)]
    from aiohttp.test_utils import TestClient, TestServer
    from web import build_app

    async def run():
        from utils.board_db import board_init
        from utils.db import init_db
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        await board_init()
        async with TestClient(TestServer(build_app(bot))) as c:
            return await go(c)
    assert asyncio.run(run()) == [200, 200, 200] and len(calls) == 1
