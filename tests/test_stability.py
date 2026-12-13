# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Stabilität (Paket 5):
  • Shop-Bewertungsdaten: Teil-Fehler im Sheet → alter, vollständiger Stand bleibt
  • Rabattcodes: KI-Fehler → Nachricht bis zu 3× erneut, erst dann als gescannt markiert
  • Mod-Log: Einträge bleiben im Puffer, wenn der Kanal-Post scheitert
  • Board-DB: Fehler → Rollback, Verbindung bleibt nutzbar
  • Wechselkurse: nach komplettem Fehlschlag 10 min Pause statt Dauer-Abruf
"""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import discord
import pytest

import board_snapshot as BS


# ── Sheets ────────────────────────────────────────────────────────────────────
def test_sheet_partial_failure_keeps_old_block(monkeypatch):
    import utils.sheets_shop_data as S
    monkeypatch.setattr(S, "_cached_block", "ALT")
    monkeypatch.setattr(S, "_cached_shop_names", frozenset({"altshop"}))
    monkeypatch.setattr(S, "_load", lambda: ("NEU", {"neushop"}, ["Prüfung"]))
    assert S.refresh() is False
    assert S.get_cached_block() == "ALT" and S.get_cached_shop_names() == {"altshop"}
    monkeypatch.setattr(S, "_load", lambda: ("NEU", {"neushop"}, []))
    assert S.refresh() is True
    assert S.get_cached_block() == "NEU" and S.get_cached_shop_names() == {"neushop"}


def test_sheet_partial_ok_when_nothing_cached(monkeypatch):
    import utils.sheets_shop_data as S
    monkeypatch.setattr(S, "_cached_block", None)
    monkeypatch.setattr(S, "_load", lambda: ("TEIL", {"x"}, ["Close"]))
    assert S.refresh() is True and S.get_cached_block() == "TEIL"      # besser als gar nichts


# ── Rabattcodes ───────────────────────────────────────────────────────────────
def test_discount_ai_error_retried_three_times(monkeypatch):
    import cogs.discount_codes as DC

    def boom(*a, **k):
        raise RuntimeError("API weg")
    monkeypatch.setattr(DC, "parse_codes", boom)

    async def go():
        from utils.db import init_db, execute_db
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        cog = DC.DiscountCodesCog(bot)

        async def no_images(m):
            return []
        cog._collect_images = no_images
        msg = SimpleNamespace(id=771100, content="Code ANTS10 bei Antstore",
                              created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
                              author=SimpleNamespace(name="u", display_name="u"))
        scanned = []
        for _ in range(3):
            await cog._process_messages([msg])
            scanned.append(await cog._is_scanned(str(msg.id)))
        await execute_db(bot, "DELETE FROM discount_scanned WHERE message_id='771100'", commit=True)
        return scanned
    assert asyncio.run(go()) == [False, False, True]


# ── Mod-Log ───────────────────────────────────────────────────────────────────
def test_command_log_keeps_entries_on_send_failure(monkeypatch):
    import cogs.command_log as CL
    monkeypatch.setattr(CL, "MOD_LOG_CHANNEL_ID", 4242)

    class Chan:
        guild = None

        def __init__(self):
            self.fail, self.sent = True, []

        async def send(self, embed=None, **k):
            if self.fail:
                raise discord.HTTPException(SimpleNamespace(status=503, reason="x"), "weg")
            self.sent.append(embed)
    ch = Chan()

    async def go():
        bot = BS.FakeBot(asyncio.get_running_loop())
        bot.get_channel = lambda cid: ch
        cog = CL.CommandLogCog.__new__(CL.CommandLogCog)
        cog.bot, cog._warned_missing_channel = bot, False
        cog._buffer = [{"ts": "01.12 10:00:00", "uid": "1", "uname": "a", "command": "/x",
                        "params": "", "cid": "2", "status": "ok"}]
        await CL.CommandLogCog.flush_log.coro(cog)
        kept = len(cog._buffer)
        ch.fail = False
        await CL.CommandLogCog.flush_log.coro(cog)
        return kept, len(cog._buffer), len(ch.sent)
    assert asyncio.run(go()) == (1, 0, 1)


# ── Board-DB ──────────────────────────────────────────────────────────────────
def test_board_exec_rolls_back_on_error():
    from utils import board_db as B

    async def go():
        await B.board_init()
        await B.board_exec("CREATE TABLE IF NOT EXISTS _t_rb (k TEXT PRIMARY KEY)")
        await B.board_exec("DELETE FROM _t_rb")
        await B.board_exec("INSERT INTO _t_rb VALUES ('a')")
        with pytest.raises(Exception):
            await B.board_exec("INSERT INTO _t_rb VALUES ('a')")              # UNIQUE-Fehler
        with pytest.raises(Exception):
            await B.board_execmany("INSERT INTO _t_rb VALUES (?)", [("b",), ("b",)])
        rows = await B.board_query("SELECT k FROM _t_rb ORDER BY k")
        await B.board_exec("DROP TABLE _t_rb")
        return [r["k"] for r in rows]
    assert asyncio.run(go()) == ["a"]                                          # halbes executemany zurückgerollt


# ── Wechselkurse ──────────────────────────────────────────────────────────────
def test_currency_backoff_after_total_failure(monkeypatch):
    import utils.currency as C
    monkeypatch.setattr(C, "_LAST_FETCH", None)
    monkeypatch.setattr(C, "_LAST_FAIL", None)
    assert C._needs_refresh()
    monkeypatch.setattr(C, "_LAST_FAIL", datetime.now(timezone.utc))
    assert not C._needs_refresh()                                              # gerade gescheitert → Pause
    monkeypatch.setattr(C, "_LAST_FAIL", datetime.now(timezone.utc) - timedelta(minutes=11))
    assert C._needs_refresh()
