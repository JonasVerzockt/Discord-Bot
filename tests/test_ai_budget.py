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

import pytest

import config as cfg
from utils import ai_chat as AC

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

    def put(day, cost, uid=0):
        con.execute("INSERT OR REPLACE INTO ai_chat_budget (date, user_id, cost_usd) VALUES (?,?,?)", (day, uid, cost))
        con.commit()
    yield put
    con.execute("DELETE FROM ai_chat_budget")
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


def test_no_monthly_limit_when_zero(budget):
    _, first, _ = _days()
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
