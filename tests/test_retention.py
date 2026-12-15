# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Aufbewahrungsfristen und Lockfile (Paket 8):
  • alte Befehls-Ereignisse werden zusammengefasst statt verloren (Erfolge bleiben gleich)
  • abgelaufene Daten werden gelöscht, frische bleiben
  • tests/lock_check.py erkennt ein veraltetes Lockfile
"""
import asyncio

import board_snapshot as BS

UID = "880000000000000888"


def _run(fn):
    async def go():
        from utils.db import init_db
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        return await fn(bot)
    return asyncio.run(go())


def test_old_events_folded_into_summary_and_stats_unchanged():
    from utils.achievements import gather_stats
    from utils.db import execute_db
    from utils.retention import fold_old_events

    async def go(bot):
        rows = [
            ("cmd:help",     "2020-01-01 02:15:00"),   # alt, nachts
            ("cmd:help",     "2020-01-01 09:00:00"),   # alt, gleicher Tag
            ("cmd:art",      "2020-02-03 05:30:00"),   # alt, früh
            ("target_hit",   "2020-02-04 12:00:00"),   # alt
            ("cmd:settings", None),                    # frisch (jetzt)
        ]
        for ev, ts in rows:
            if ts:
                await execute_db(bot, "INSERT INTO user_events (user_id, event, ts) VALUES (?,?,?)",
                                 (UID, ev, ts), commit=True)
            else:
                await execute_db(bot, "INSERT INTO user_events (user_id, event) VALUES (?,?)",
                                 (UID, ev), commit=True)
        before = await gather_stats(bot, UID)
        n = await fold_old_events(bot)
        after = await gather_stats(bot, UID)
        left = await execute_db(bot, "SELECT event FROM user_events WHERE user_id=?", (UID,), fetch=True)
        # zweiter Lauf darf nichts doppelt zählen
        await fold_old_events(bot)
        again = await gather_stats(bot, UID)
        return n, before, after, [r["event"] for r in left], again

    n, before, after, left, again = _run(go)
    assert n == 4
    assert left == ["cmd:settings"]
    for k in ("distinct_cmds", "cmd_total", "distinct_days", "max_per_day", "night", "early", "target_hit"):
        assert after[k] == before[k], k
        assert again[k] == before[k], k
    assert after["cmd_set"] == {"help", "art", "settings"}


def test_run_retention_deletes_only_expired_rows():
    from utils.db import execute_db
    from utils.retention import run_retention

    async def go(bot):
        q = lambda sql, p=(): execute_db(bot, sql, p, commit=True)  # noqa: E731
        await q("INSERT INTO offer_alert_seen (user_id, message_id, keyword, created_at) "
                "VALUES ('1','old','x',datetime('now','-91 days')), ('1','new','x',datetime('now','-89 days'))")
        await q("INSERT INTO discount_scanned (message_id, scanned_at) "
                "VALUES ('old', datetime('now','-366 days')), ('new', datetime('now','-364 days'))")
        await q("INSERT INTO ai_chat_budget (date, user_id, cost_usd) "
                "VALUES (date('now','-3 years'), 1, 0.5), (date('now','-1 years'), 1, 0.5)")
        await q("INSERT INTO geocode_cache (query, lat, lon, created_at) "
                "VALUES ('old', 1, 1, datetime('now','-181 days')), ('new', 1, 1, datetime('now','-10 days'))")
        out = await run_retention(bot)
        left = {}
        for t, col in (("offer_alert_seen", "message_id"), ("discount_scanned", "message_id"),
                       ("geocode_cache", "query")):
            left[t] = [r[col] for r in await execute_db(bot, f"SELECT {col} FROM {t}", fetch=True)]
        left["ai_chat_budget"] = (await execute_db(bot, "SELECT COUNT(*) AS n FROM ai_chat_budget",
                                                   fetch=True))[0]["n"]
        return out, left

    out, left = _run(go)
    assert left["offer_alert_seen"] == ["new"]
    assert left["discount_scanned"] == ["new"]
    assert left["geocode_cache"] == ["new"]
    assert left["ai_chat_budget"] == 1
    assert out["offer_alert_seen"] == 1 and out["geocode_cache"] == 1


def test_lock_check_detects_outdated_lock(tmp_path):
    import lock_check
    req = tmp_path / "requirements.txt"
    lock = tmp_path / "requirements.lock"
    req.write_text("aiohttp==3.10.0\nPy-Cord==2.8.1\n", encoding="utf-8")
    lock.write_text("aiohttp==3.10.0 \\\n    --hash=sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\npy-cord==2.8.1 \\\n    --hash=sha256:dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd\n",
                    encoding="utf-8")
    assert lock_check.mismatches(req, lock) == []
    req.write_text("aiohttp==3.11.0\nPy-Cord==2.8.1\n", encoding="utf-8")
    bad = lock_check.mismatches(req, lock)
    assert len(bad) == 1 and bad[0].startswith("aiohttp")
    assert lock_check.mismatches(req, tmp_path / "fehlt.lock") == ["requirements.lock fehlt"]


def test_repo_lock_matches_requirements():
    import lock_check
    assert lock_check.mismatches() == []
