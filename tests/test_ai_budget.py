# SPDX-License-Identifier: AGPL-3.0-or-later
"""
KI-Budget (utils/ai_chat.py): globales Monatslimit neben Tageslimits.
  • 0 = aus; sonst zählt die Summe der globalen Tageswerte im laufenden UTC-Monat
  • Monat erschöpft → Stopp mit eigener Meldung, Reset am 1., Hinweis „ab dem 1.“ statt „morgen“
  • Status für /ai_status und „Mein Konto“
Kein echter KI-Aufruf: Zählung und Shop-Daten sind ersetzt.
"""
import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone

import discord
import pytest

import config as cfg
from utils import ai_chat as AC


def _schema():
    """Neue Tabellen (Gutschrift/Erhöhung) wie init_db anlegen."""
    from utils.db import _SCHEMA
    con = sqlite3.connect(str(cfg.DB_FILE))
    con.executescript(_SCHEMA)
    con.close()


_schema()

UID = 810000000000000001


@pytest.fixture()
def budget(monkeypatch):
    con = sqlite3.connect(str(cfg.DB_FILE))
    con.execute("CREATE TABLE IF NOT EXISTS ai_chat_budget (date TEXT NOT NULL, user_id INTEGER NOT NULL DEFAULT 0, "
                "cost_usd REAL NOT NULL DEFAULT 0.0, PRIMARY KEY (date, user_id))")
    con.execute("DELETE FROM ai_chat_budget")
    con.commit()
    monkeypatch.setattr(cfg, "AI_CHAT_DAILY_BUDGET_USD", 0.50)
    monkeypatch.setattr(cfg, "AI_CHAT_USER_DAILY_BUDGET_USD", 0.10)
    monkeypatch.setattr(cfg, "AI_CHAT_MONTHLY_BUDGET_USD", 0.0)
    monkeypatch.setattr(cfg, "AI_CHAT_YEARLY_BUDGET_USD", 0.0)
    for t in ("ai_chat_budget_extra", "ai_chat_user_credit"):
        con.execute(f"DELETE FROM {t}") if con.execute(
            "SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone() else None
    con.commit()

    def put(day, cost, uid=0):
        con.execute("INSERT OR REPLACE INTO ai_chat_budget (date, user_id, cost_usd) VALUES (?,?,?)", (day, uid, cost))
        con.commit()
    yield put
    con.execute("DELETE FROM ai_chat_budget")
    for t in ("ai_chat_budget_extra", "ai_chat_user_credit"):
        if con.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone():
            con.execute(f"DELETE FROM {t}")
    con.commit()
    con.close()


def _days():
    now = datetime.now(timezone.utc)
    first = now.replace(day=1)
    return now.strftime("%Y-%m-%d"), first.strftime("%Y-%m-%d"), (first - timedelta(days=1)).strftime("%Y-%m-%d")


def test_month_sum_only_current_month(budget):
    today, first, last_month = _days()
    budget(last_month, 9.0)
    budget(first, 1.25)
    if today != first:
        budget(today, 0.25)
    budget(today, 0.07, uid=UID)                                         # Personenwerte zählen nicht doppelt
    assert AC.get_global_cost_month() == pytest.approx(1.25 if today == first else 1.5)


def test_no_monthly_limit_when_zero(budget, monkeypatch):
    _, first, _ = _days()
    # Am 1. des Monats ist first == heute: dann darf das Tageslimit nicht greifen,
    # sonst prüft der Test das Tages- statt des Monatslimits.
    monkeypatch.setattr(cfg, "AI_CHAT_DAILY_BUDGET_USD", 1000.0)
    budget(first, 100.0)
    assert AC.month_exhausted(1.0) is False
    ok, _ = AC.check_budget(UID, 0.01, "de")
    assert ok
    s = AC.get_budget_status(UID)
    assert s["month_limit"] is None and s["month_pct"] == 0.0 and s["month_reset"] is None


def test_month_exhausted_blocks_with_own_message(budget, monkeypatch):
    _, first, _ = _days()
    monkeypatch.setattr(cfg, "AI_CHAT_MONTHLY_BUDGET_USD", 5.0)
    budget(first, 4.99)
    ok, msg = AC.check_budget(UID, 0.02, "de")
    assert not ok and "Monatsbudget" in msg and "$5.00/Monat" in msg
    nxt = (datetime.now(timezone.utc).replace(day=1) + timedelta(days=32)).replace(day=1)
    assert nxt.strftime("01.%m.%Y") in msg
    ok_en, msg_en = AC.check_budget(UID, 0.02, "en")
    assert not ok_en and "monthly budget" in msg_en


def test_daily_limits_still_apply_below_month(budget, monkeypatch):
    today, _, _ = _days()
    monkeypatch.setattr(cfg, "AI_CHAT_MONTHLY_BUDGET_USD", 50.0)
    budget(today, 0.49)
    ok, msg = AC.check_budget(UID, 0.02, "de")
    assert not ok and "Tagesbudget" in msg and "Monatsbudget" not in msg


def test_status_includes_month(budget, monkeypatch):
    _, first, _ = _days()
    monkeypatch.setattr(cfg, "AI_CHAT_MONTHLY_BUDGET_USD", 10.0)
    budget(first, 2.5)
    s = AC.get_budget_status(UID)
    assert s["month_limit"] == 10.0 and s["month_used"] == pytest.approx(2.5) and s["month_pct"] == pytest.approx(25.0)
    assert s["month_reset"].startswith("00:00 UTC")


def test_retry_hint_key():
    from cogs.ai_chat import retry_hint_key
    from utils.localization import l10n
    assert retry_hint_key({"budget_scope": "month"}) == "ai_budget_retry_hint_month"
    assert retry_hint_key({"budget_scope": "day"}) == "ai_budget_retry_hint"
    assert retry_hint_key({}) == "ai_budget_retry_hint"
    for lang in ("de", "en", "eo"):
        for k in ("ai_budget_month_exhausted", "ai_budget_retry_hint_month", "ai_status_month_field", "ai_status_month_reset"):
            assert l10n.get(k, lang) != k, (k, lang)


def test_chat_reports_month_scope(budget, monkeypatch):
    _, first, _ = _days()
    monkeypatch.setattr(cfg, "AI_CHAT_MONTHLY_BUDGET_USD", 1.0)
    budget(first, 1.0)
    monkeypatch.setattr(AC, "_needs_shop_data", lambda msg: False)

    async def tokens(model, system, messages):
        return 500
    monkeypatch.setattr(AC, "count_input_tokens", tokens)
    res = asyncio.run(AC.chat(UID, "Wann schwärmt Lasius niger?", user_lang="de"))
    assert res["budget_exceeded"] and res["budget_scope"] == "month" and "Monatsbudget" in res["answer"]


def test_chat_reports_day_scope(budget, monkeypatch):
    today, _, _ = _days()
    monkeypatch.setattr(cfg, "AI_CHAT_MONTHLY_BUDGET_USD", 100.0)
    budget(today, 0.50)
    monkeypatch.setattr(AC, "_needs_shop_data", lambda msg: False)

    async def tokens(model, system, messages):
        return 500
    monkeypatch.setattr(AC, "count_input_tokens", tokens)
    res = asyncio.run(AC.chat(UID, "Wann schwärmt Lasius niger?", user_lang="de"))
    assert res["budget_exceeded"] and res["budget_scope"] == "day"


# ── Jahr, Auto-Monat, Erhöhungen, Gutschriften, /ai_budget ────────────────────

def _year_first():
    return datetime.now(timezone.utc).strftime("%Y-01-01")


def test_yearly_limit_blocks_and_scope(budget, monkeypatch):
    from cogs.ai_chat import retry_hint_key
    monkeypatch.setattr(cfg, "AI_CHAT_YEARLY_BUDGET_USD", 250.0)
    today, first, _ = _days()
    budget(today, 0.10)
    budget(_year_first() if _year_first() != today else first, 249.95)
    ok, msg = AC.check_budget(UID, 0.10, "de")
    assert not ok and "Jahresbudget" in msg and "$250.00/Jahr" in msg
    assert f"01.01.{datetime.now(timezone.utc).year + 1}" in msg
    assert AC.budget_scope(0.10) == "year" and retry_hint_key({"budget_scope": "year"}) == "ai_budget_retry_hint_year"


def test_monthly_limit_fixed_only(budget, monkeypatch):
    """Wie vor 5.3.0: Monatslimit nur aus AI_CHAT_MONTHLY_BUDGET_USD (0 = aus), unabhängig vom Jahr."""
    monkeypatch.setattr(cfg, "AI_CHAT_YEARLY_BUDGET_USD", 250.0)
    assert AC.monthly_limit() is None and not AC.month_exhausted(1000.0)
    monkeypatch.setattr(cfg, "AI_CHAT_MONTHLY_BUDGET_USD", 12.0)
    assert AC.monthly_limit() == pytest.approx(12.0)


def test_global_raise_per_period(budget, monkeypatch):
    monkeypatch.setattr(cfg, "AI_CHAT_YEARLY_BUDGET_USD", 250.0)
    monkeypatch.setattr(cfg, "AI_CHAT_MONTHLY_BUDGET_USD", 10.0)
    today, _, _ = _days()
    budget(today, 0.50)
    assert not AC.check_budget(UID, 0.01, "de")[0]                       # Tageslimit 0,50 voll
    assert AC.add_budget_extra("day", 1.0, "Event", "owner") == today
    assert AC.daily_limit() == pytest.approx(1.50)
    assert AC.check_budget(UID, 0.01, "de")[0] is True                   # Erhöhung macht wieder Platz
    AC.add_budget_extra("month", 5.0)
    AC.add_budget_extra("year", 50.0)
    assert AC.monthly_limit() == pytest.approx(15.0) and AC.yearly_limit() == pytest.approx(300.0)
    con = sqlite3.connect(str(cfg.DB_FILE))
    con.execute("INSERT INTO ai_chat_budget_extra (scope, period_key, amount_usd) VALUES ('day','2000-01-01',99)")
    con.commit()
    con.close()
    assert AC.daily_limit() == pytest.approx(1.50)                        # andere Tage zählen nicht
    with pytest.raises(ValueError):
        AC.add_budget_extra("week", 1.0)


def test_credit_beyond_personal_limit_only(budget, monkeypatch):
    today, _, _ = _days()
    budget(today, 0.10, uid=UID)
    budget(today, 0.10)
    assert not AC.check_budget(UID, 0.05, "de")[0]                       # ohne Gutschrift: persönlich voll
    cid = AC.grant_credit(UID, 0.20, "Danke", "owner")
    assert AC.credit_remaining(UID) == pytest.approx(0.20)
    assert AC.check_budget(UID, 0.15, "de")[0]                           # Überhang 0,15 ≤ 0,20
    assert not AC.check_budget(UID, 0.25, "de")[0]                       # Überhang 0,25 > 0,20
    AC.add_cost(UID, 0.15)
    assert AC.credit_remaining(UID) == pytest.approx(0.05)
    assert AC.credits_used_up_unnotified() == []
    AC.add_cost(UID, 0.08)                                               # nur noch 0,05 übrig → leer
    assert AC.credit_remaining(UID) == 0.0
    used = AC.credits_used_up_unnotified()
    assert [c["id"] for c in used] == [cid]
    AC.mark_credit_notified(cid)
    assert AC.credits_used_up_unnotified() == []


def test_credit_does_not_lift_global_day(budget):
    today, _, _ = _days()
    budget(today, 0.50)                                                  # global voll
    AC.grant_credit(UID, 5.0)
    ok, msg = AC.check_budget(UID, 0.01, "de")
    assert not ok and "globale Tagesbudget" in msg


def test_cost_below_limit_keeps_credit(budget):
    AC.grant_credit(UID, 1.0)
    AC.add_cost(UID, 0.05)                                               # unter dem Tageslimit 0,10
    assert AC.credit_remaining(UID) == pytest.approx(1.0)


def test_revoke_and_list_credits(budget):
    a = AC.grant_credit(UID, 1.0, "a")
    b = AC.grant_credit(UID + 1, 2.0, "b")
    assert {c["id"] for c in AC.list_credits()} == {a, b}
    assert AC.revoke_credit(a) and not AC.revoke_credit(a)
    assert [c["id"] for c in AC.list_credits()] == [b] and AC.credit_remaining(UID) == 0.0


def test_status_has_year_and_credit(budget, monkeypatch):
    monkeypatch.setattr(cfg, "AI_CHAT_YEARLY_BUDGET_USD", 250.0)
    AC.grant_credit(UID, 0.75)
    s = AC.get_budget_status(UID)
    assert s["year_limit"] == 250.0 and s["year_reset"].startswith("00:00 UTC")
    assert s["user_credit"] == pytest.approx(0.75) and s["month_limit"] is None     # Monat aus (0)


# ── Discord: /ai_budget nur für den Betreiber, PNs zu Gutschriften ────────────

class _Ctx:
    def __init__(self, uid):
        self.author = type("A", (), {"id": uid})()
        self.sent = []

    async def respond(self, content=None, **kw):
        self.sent.append(content)


class _DMUser:
    def __init__(self, uid):
        self.id, self.mention, self.dms = uid, f"<@{uid}>", []

    async def send(self, text=None, **kw):
        self.dms.append(text)


def _cog():
    import board_snapshot as BS
    from cogs.ai_chat import AiChatCog
    cog = AiChatCog.__new__(AiChatCog)
    cog.bot = BS.FakeBot(asyncio.get_event_loop_policy().new_event_loop())
    return cog


def test_ai_budget_owner_only(budget, monkeypatch):
    monkeypatch.setattr(cfg, "BOARD_OWNER_ID", 4242)
    cog = _cog()
    other, owner = _Ctx(1), _Ctx(4242)
    assert asyncio.run(cog._owner(other)) is False and "Betreiber" in other.sent[0]
    assert asyncio.run(cog._owner(owner)) is True and owner.sent == []
    monkeypatch.setattr(cfg, "BOARD_OWNER_ID", 0)
    assert asyncio.run(cog._owner(_Ctx(0))) is False                     # ohne Betreiber-ID: niemand


def test_credit_command_and_used_up_dm(budget, monkeypatch):
    monkeypatch.setattr(cfg, "BOARD_OWNER_ID", 4242)
    cog = _cog()
    target = _DMUser(UID)

    async def fetch_user(uid):
        return target
    cog.bot.fetch_user = fetch_user
    cog.bot.get_user = lambda uid: None
    ctx = _Ctx(4242)
    asyncio.run(cog.ai_budget_credit.callback(cog, ctx, target, 0.30, "Test"))
    assert "Gutschrift #" in ctx.sent[0] and "$0.30" in ctx.sent[0]
    assert len(target.dms) == 1 and "0.30" in target.dms[0]
    today, _, _ = _days()
    budget(today, 0.10, uid=UID)
    AC.add_cost(UID, 0.40)                                               # Überhang 0,40 > 0,30 → leer
    assert asyncio.run(cog.send_credit_notices()) == 1
    assert len(target.dms) == 2 and ("verbraucht" in target.dms[1] or "used up" in target.dms[1])
    assert asyncio.run(cog.send_credit_notices()) == 0                   # nur einmal


def test_raise_command_and_overview(budget, monkeypatch):
    monkeypatch.setattr(cfg, "BOARD_OWNER_ID", 4242)
    monkeypatch.setattr(cfg, "AI_CHAT_YEARLY_BUDGET_USD", 250.0)
    cog = _cog()
    off = _Ctx(4242)
    asyncio.run(cog.ai_budget_raise.callback(cog, off, "month", 5.0, ""))  # Monatslimit aus → keine Wirkung
    assert "aus" in off.sent[0] and AC.budget_extra("month") == 0.0
    monkeypatch.setattr(cfg, "AI_CHAT_MONTHLY_BUDGET_USD", 10.0)
    ctx = _Ctx(4242)
    asyncio.run(cog.ai_budget_raise.callback(cog, ctx, "month", 5.0, ""))
    out = ctx.sent[0]
    assert "Monatslimit" in out and "$15.00" in out and "+ $5.00" in out and "Jahr" in out and "Gutschriften" in out


def test_ai_budget_visible_like_other_admin_commands():
    """Sichtbar mit „Nachrichten verwalten“ (wie /ai_reset), ausführen nur der Betreiber."""
    from cogs.ai_chat import AiChatCog
    grp = AiChatCog.ai_budget
    assert grp.default_member_permissions == discord.Permissions(manage_messages=True)
    reset = AiChatCog.ai_reset
    assert grp.default_member_permissions.value == reset.default_member_permissions.value
