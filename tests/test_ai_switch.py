# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Betreiber-Schalter KI-Chat (Board → Mein Konto, nur BOARD_OWNER_ID):
  • aus → Discord und Board antworten mit Hinweis, kein KI-Aufruf, keine Kosten
  • Board blendet das Chatfenster aus, offenes Fenster bekommt den Hinweis
  • Schalter sieht und bedient nur der Betreiber; anderen 403
"""
import asyncio
import sqlite3
from types import SimpleNamespace

import pytest

import board_snapshot as BS
import config as cfg
from utils import ai_chat as AC


@pytest.fixture()
def flags():
    from utils.db import _SCHEMA
    con = sqlite3.connect(str(cfg.DB_FILE))
    con.executescript(_SCHEMA)
    con.execute("DELETE FROM bot_flags")
    con.commit()
    yield con
    con.execute("DELETE FROM bot_flags")
    con.commit()
    con.close()


def test_default_on_and_toggle(flags):
    assert AC.chat_enabled() is True
    AC.set_chat_enabled(False, "111")
    assert AC.chat_enabled() is False
    row = flags.execute("SELECT value, updated_by FROM bot_flags WHERE key='ai_chat_enabled'").fetchone()
    assert row == ("0", "111")
    AC.set_chat_enabled(True)
    assert AC.chat_enabled() is True


def test_chat_returns_notice_without_api_call(flags, monkeypatch):
    AC.set_chat_enabled(False)

    def boom(*a, **k):
        raise AssertionError("kein KI-Aufruf erwartet")
    monkeypatch.setattr(AC, "count_input_tokens", boom)
    monkeypatch.setattr(AC, "_get_client", boom)
    res = asyncio.run(AC.chat(1, "Hallo?", user_lang="de"))
    assert res["disabled"] and res["cost"] == 0.0 and not res["ok"] and "pausiert" in res["answer"]
    assert "paused" in asyncio.run(AC.chat(1, "Hi", user_lang="en"))["answer"]


def test_discord_replies_before_model_choice(flags, monkeypatch):
    from cogs.ai_chat import AiChatCog
    AC.set_chat_enabled(False)
    cog = AiChatCog.__new__(AiChatCog)
    monkeypatch.setattr(cog, "_is_ai_channel", lambda cid: True)
    monkeypatch.setattr(cog, "_is_mentioned", lambda m: True)
    monkeypatch.setattr(cog, "_strip_mention", lambda m: "Wann schwärmt Lasius niger?")
    replies = []

    async def reply(text=None, **kw):
        replies.append(text)
    msg = SimpleNamespace(author=SimpleNamespace(bot=False, id=5), channel=SimpleNamespace(id=1), guild=None,
                          content="@bot Wann schwärmt Lasius niger?", attachments=[], reply=reply)

    async def go():
        from utils.db import init_db
        cog.bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(cog.bot)
        await cog.on_message(msg)
    asyncio.run(go())
    assert len(replies) == 1 and "paused" in replies[0]


def test_budget_overview_shows_off(flags):
    from cogs.ai_chat import budget_overview_text
    assert "AUS" not in budget_overview_text()
    AC.set_chat_enabled(False)
    assert "KI-Chat ist AUS" in budget_overview_text()


def test_board_owner_switch(flags):
    from aiohttp.test_utils import TestClient, TestServer
    from web import build_app

    async def run():
        from utils.db import init_db
        bot = BS.FakeBot(asyncio.get_running_loop())
        bot.cogs["AiChatCog"] = object()                  # Board-Chat nur mit geladenem KI-Cog
        await init_db(bot)
        out = {}
        async with TestClient(TestServer(build_app(bot))) as c:
            for role in ("admin", "member"):
                c.session.cookie_jar.clear()
                c.session.cookie_jar.update_cookies(BS._cookies(role))
                out[f"page_{role}"] = await (await c.get("/konto?lang=de")).text()
            # Mitglied darf nicht schalten
            c.session.cookie_jar.clear()
            c.session.cookie_jar.update_cookies(BS._cookies("member"))
            r = await c.post("/konto/ki/chat?lang=de", data={"csrf": BS._member_csrf(BS.MEMBER_ID), "on": "0"},
                             allow_redirects=False)
            out["member_post"] = r.status
            out["after_member"] = AC.chat_enabled()
            # Betreiber schaltet aus
            c.session.cookie_jar.clear()
            c.session.cookie_jar.update_cookies(BS._cookies("admin"))
            r = await c.post("/konto/ki/chat?lang=de", data={"csrf": BS._member_csrf(BS.OWNER_ID), "on": "0"},
                             allow_redirects=False)
            out["owner_post"] = (r.status, r.headers.get("Location", ""))
            out["after_owner"] = AC.chat_enabled()
            out["page_off"] = await (await c.get("/konto?lang=de")).text()
            c.session.cookie_jar.clear()
            c.session.cookie_jar.update_cookies(BS._cookies("member"))
            out["member_page_off"] = await (await c.get("/konto?lang=de")).text()
            r = await c.post("/chat/send?lang=de", json={"msg": "Hallo"},
                             headers={"X-CSRF": BS._member_csrf(BS.MEMBER_ID)})
            out["send_off"] = await r.json()
        return out
    o = asyncio.run(run())
    assert "KI-Chat ausschalten" in o["page_admin"] and 'id=betreiber' in o["page_admin"]
    assert "id=betreiber" not in o["page_member"] and "aic-btn" in o["page_member"]
    assert o["member_post"] == 403 and o["after_member"] is True
    assert o["owner_post"][0] == 303 and "m=ki_off" in o["owner_post"][1] and o["after_owner"] is False
    assert "KI-Chat einschalten" in o["page_off"] and "KI-Chat ist ausgeschaltet" not in o["page_member"]
    assert "aic-btn" not in o["member_page_off"]                              # Chatfenster ausgeblendet
    assert "pausiert" in o["send_off"]["answer"]
