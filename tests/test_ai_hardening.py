# SPDX-License-Identifier: AGPL-3.0-or-later
"""
KI-Chat absichern (Review-Befunde Paket 1):
  • Fehler nach bezahlter Werkzeug-Runde → Kosten trotzdem verbucht
  • gesperrte DB beim Schalter → letzter Stand gilt (Aus bleibt aus)
  • Antwort auf fremde Bot-Antwort startet ein neues Gespräch
  • Bilder landen nicht im gespeicherten Verlauf
  • Gutschrift-PN: vorübergehender Fehler → später erneut, gesperrte DMs → erledigt
  • /ai_reset global nur Betreiber; Monats-/Jahressumme bleibt richtig
  • Datenauskunft/Löschen enthält Gutschriften
Kein echter KI-Aufruf.
"""
import asyncio
import json
import sqlite3
from types import SimpleNamespace

import discord
import pytest

import board_snapshot as BS
import config as cfg
from utils import ai_chat as AC

UID = 820000000000000001
OTHER = 820000000000000002


@pytest.fixture()
def db(monkeypatch):
    from utils.db import _SCHEMA
    con = sqlite3.connect(str(cfg.DB_FILE))
    con.executescript(_SCHEMA)
    tables = ("ai_chat_budget", "ai_chat_budget_extra", "ai_chat_user_credit", "ai_chat_history",
              "ai_chat_user_spend", "bot_flags")

    def wipe():
        for t in tables:
            con.execute(f"DELETE FROM {t}")
        con.commit()
    wipe()
    monkeypatch.setattr(cfg, "AI_CHAT_DAILY_BUDGET_USD", 5.0)
    monkeypatch.setattr(cfg, "AI_CHAT_USER_DAILY_BUDGET_USD", 1.0)
    monkeypatch.setattr(cfg, "AI_CHAT_MONTHLY_BUDGET_USD", 0.0)
    monkeypatch.setattr(cfg, "AI_CHAT_YEARLY_BUDGET_USD", 0.0)
    AC._CHAT_ENABLED_LAST[0] = True
    yield con
    wipe()
    AC._CHAT_ENABLED_LAST[0] = True
    con.close()


# ── Kosten bei Fehler ─────────────────────────────────────────────────────────

class _Block:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def model_dump(self, **kw):
        return dict(self.__dict__)


def _usage(i=1000, o=500):
    return SimpleNamespace(input_tokens=i, output_tokens=o, cache_creation_input_tokens=0, cache_read_input_tokens=0)


def _fake_client(responses):
    calls = []

    async def create(**kw):
        calls.append(kw)
        r = responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    return SimpleNamespace(messages=SimpleNamespace(create=create)), calls


@pytest.fixture()
def no_api(monkeypatch):
    monkeypatch.setattr(cfg, "AI_CHAT_SYSTEM_PROMPTS", {"en": "sys", "de": "sys"})
    monkeypatch.setattr(cfg, "AI_CHAT_TOOLS", True)

    async def tokens(*a, **k):
        return 100

    async def classify(msg):
        return {"needs_shop": False, "cost": 0.001}
    monkeypatch.setattr(AC, "count_input_tokens", tokens)
    monkeypatch.setattr(AC, "_classify_shop_haiku", classify)
    import utils.sheets_shop_data as S
    monkeypatch.setattr(S, "get_cached_block", lambda: None)
    from utils import ai_tools

    async def run_tool(name, args):
        return "{}"
    monkeypatch.setattr(ai_tools, "run_tool", run_tool)


def _global_today(con):
    row = con.execute("SELECT cost_usd FROM ai_chat_budget WHERE user_id=0 AND date=?", (AC._today(),)).fetchone()
    return row[0] if row else 0.0


def test_cost_booked_when_second_round_fails(db, no_api, monkeypatch):
    tool_round = SimpleNamespace(stop_reason="tool_use", usage=_usage(),
                                 content=[_Block(type="tool_use", id="t1", name="markt", input={})])
    client, calls = _fake_client([tool_round, RuntimeError("Verbindung weg")])
    monkeypatch.setattr(AC, "_get_client", lambda: client)
    res = asyncio.run(AC.chat(UID, "Hallo, wie geht es?", user_lang="en"))
    expected = 0.001 + AC.calculate_cost(_usage(), cfg.AI_CHAT_MODEL)
    assert not res["ok"] and res["is_error"] and len(calls) == 2
    assert res["cost"] == pytest.approx(expected)
    assert _global_today(db) == pytest.approx(expected)                      # Limit zählt die Runde mit
    assert AC.get_user_cost_today(UID) == pytest.approx(expected)


def test_failure_before_any_round_books_only_precheck(db, no_api, monkeypatch):
    client, _ = _fake_client([RuntimeError("sofort weg")])
    monkeypatch.setattr(AC, "_get_client", lambda: client)
    res = asyncio.run(AC.chat(UID, "Hallo, wie geht es?", user_lang="en"))
    assert res["cost"] == pytest.approx(0.001) and _global_today(db) == pytest.approx(0.001)


def test_images_not_kept_in_history(db, no_api, monkeypatch):
    done = SimpleNamespace(stop_reason="end_turn", usage=_usage(), content=[_Block(type="text", text="Eine Ameise")])
    client, calls = _fake_client([done])
    monkeypatch.setattr(AC, "_get_client", lambda: client)
    res = asyncio.run(AC.chat(UID, "Was ist das?", images=[(b"\x89PNG....", "image/png")], user_lang="en"))
    assert res["ok"]
    sent = calls[0]["messages"][-1]["content"]
    assert any(b.get("type") == "image" for b in sent)                       # an die KI geht das Bild
    dumped = json.dumps(res["history"])
    assert "base64" not in dumped and "[Bild]" in dumped and "Was ist das?" in dumped


# ── Schalter bei gesperrter DB ────────────────────────────────────────────────

def test_switch_keeps_last_value_when_db_locked(db, monkeypatch):
    AC.set_chat_enabled(False)
    assert AC.chat_enabled() is False

    def locked():
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(AC, "_db", locked)
    assert AC.chat_enabled() is False                                        # Aus bleibt aus
    AC._CHAT_ENABLED_LAST[0] = True
    assert AC.chat_enabled() is True


def test_switch_default_on_when_table_missing(monkeypatch):
    def missing():
        raise sqlite3.OperationalError("no such table: bot_flags")
    monkeypatch.setattr(AC, "_db", missing)
    AC._CHAT_ENABLED_LAST[0] = False
    try:
        assert AC.chat_enabled() is True
    finally:
        AC._CHAT_ENABLED_LAST[0] = True


def test_credit_lookup_errors_are_conservative(monkeypatch):
    def locked():
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(AC, "_db", locked)
    assert AC.credit_remaining(UID) == 0.0
    assert AC.budget_extra("day") == 0.0
    assert AC.credits_used_up_unnotified() == []


# ── Verlauf gehört der Person ─────────────────────────────────────────────────

def test_reply_to_foreign_answer_starts_new_conversation(db):
    AC.save_conversation(5551, UID, 1, [{"role": "user", "content": "geheim"},
                                        {"role": "assistant", "content": "ok"}])
    assert AC.load_conversation(5551, UID)[0]["content"] == "geheim"
    assert AC.load_conversation(5551, OTHER) is None


# ── Gutschrift-PN ─────────────────────────────────────────────────────────────

def _resp(status):
    return SimpleNamespace(status=status, reason="x")


def test_credit_dm_retries_transient_errors(db, monkeypatch):
    import cogs.ai_chat as C
    from cogs.ai_chat import AiChatCog
    for uid in (1, 2, 3):
        AC.grant_credit(uid, 0.5, by="111")
    db.execute("UPDATE ai_chat_user_credit SET remaining_usd=0, used_up_at=datetime('now')")
    db.commit()
    behaviour = {1: None, 2: discord.Forbidden(_resp(403), "dm zu"), 3: discord.HTTPException(_resp(500), "weg")}

    class U:
        def __init__(self, uid):
            self.uid = uid

        async def send(self, text):
            if behaviour[self.uid]:
                raise behaviour[self.uid]

    async def lang(*a, **k):
        return "de"
    monkeypatch.setattr(C, "get_user_lang", lang)
    cog = AiChatCog.__new__(AiChatCog)
    cog.bot = SimpleNamespace(get_user=lambda uid: U(uid))
    assert asyncio.run(cog.send_credit_notices()) == 1
    left = [c["user_id"] for c in AC.credits_used_up_unnotified()]
    assert left == [3]                                                       # nur der vorübergehende Fehler
    behaviour[3] = None
    assert asyncio.run(cog.send_credit_notices()) == 1
    assert AC.credits_used_up_unnotified() == []


# ── /ai_reset ─────────────────────────────────────────────────────────────────

class _Ctx:
    def __init__(self, uid):
        self.author = SimpleNamespace(id=uid)
        self.guild_id = None
        self.guild = None
        self.channel_id = 1
        self.out = []

    async def respond(self, text=None, **kw):
        self.out.append(text)


def _reset(uid, user=None):
    from cogs.ai_chat import AiChatCog
    cog = AiChatCog.__new__(AiChatCog)

    async def go():
        from utils.db import init_db
        cog.bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(cog.bot)
        ctx = _Ctx(uid)
        await cog.ai_reset.callback(cog, ctx, user)
        return ctx.out
    return asyncio.run(go())


def test_global_reset_owner_only_and_sums_stay(db, monkeypatch):
    monkeypatch.setattr(cfg, "BOARD_OWNER_ID", 111)
    AC.add_cost(UID, 4.0)
    AC.add_cost(OTHER, 1.5)                                                   # 5.5 > 5.0 → Tag voll
    assert AC.check_budget(OTHER, 0.01)[0] is False
    out = _reset(222)
    assert "Betreiber" in out[0] and AC.check_budget(OTHER, 0.01)[0] is False
    month_before = AC.get_global_cost_month()
    _reset(111)
    assert AC.get_global_cost_month() == pytest.approx(month_before)         # Verbrauch bleibt gezählt
    assert AC.get_global_cost_year() == pytest.approx(month_before)
    assert AC.daily_limit() == pytest.approx(5.0 + 5.5)
    assert AC.check_budget(820000000000000003, 0.01)[0] is True               # neue Person: Tag wieder frei
    AC.add_cost(820000000000000003, 1.0)
    _reset(111)                                                               # zweiter Reset: nur Neues
    assert AC.daily_limit() == pytest.approx(5.0 + 6.5)


def test_user_reset_only_that_user_today(db, monkeypatch):
    monkeypatch.setattr(cfg, "BOARD_OWNER_ID", 111)
    AC.add_cost(UID, 0.8)
    _reset(222, SimpleNamespace(id=UID))                                      # Moderator darf Personen
    assert AC.get_user_cost_today(UID) == 0.0
    assert _global_today(db) == pytest.approx(0.8)


# ── Datenauskunft ─────────────────────────────────────────────────────────────

def test_gdpr_export_and_delete_credits(db):
    from utils import account

    async def go():
        from utils.db import init_db
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        AC.grant_credit(UID, 2.0, note="Danke", by="111")
        AC.grant_credit(OTHER, 1.0, by="111")
        data = await account.export_user(bot, UID)
        n, failed = await account.delete_area(bot, UID, "ai")
        assert failed == []
        return data, n
    data, n = asyncio.run(go())
    assert [c["amount_usd"] for c in data["ai_credits"]] == [2.0] and data["ai_credits"][0]["note"] == "Danke"
    assert "granted_by" not in data["ai_credits"][0]
    assert n >= 1 and AC.credit_remaining(UID) == 0.0 and AC.credit_remaining(OTHER) == 1.0
