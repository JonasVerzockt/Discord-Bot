# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Schwarmflug-PNs zuverlässig (cogs/swarm.py):
  • Alarm/Saisonstart/Prognose gelten erst nach Zustellung als gesendet
  • gesperrte DMs → als gesendet merken (kein Dauerversuch), vorübergehender Fehler → später erneut
  • Fehler in einer Schleife beenden sie nicht
  • Statusseite zeigt die Schwarmflug-Schleifen (nur wenn konfiguriert)
Discord ist durch Attrappen ersetzt.
"""
import asyncio
from types import SimpleNamespace

import discord

import board_snapshot as BS

UID = "880000000000000001"


class User:
    def __init__(self, mode):
        self.mode = mode                      # "ok" | "blocked" | "down"
        self.sent = []

    async def send(self, content=None, embed=None, **kw):
        if self.mode == "blocked":
            raise discord.Forbidden(SimpleNamespace(status=403, reason="x"), "zu")
        if self.mode == "down":
            raise discord.HTTPException(SimpleNamespace(status=503, reason="x"), "weg")
        self.sent.append(embed)


def _run(fn, mode="ok"):
    from cogs.swarm import Swarm

    async def go():
        from utils.db import init_db, execute_db
        bot = BS.FakeBot(asyncio.get_running_loop())
        u = User(mode)
        bot.get_user = lambda uid: u
        bot.get_channel = lambda cid: None
        await init_db(bot)
        await execute_db(bot, "DELETE FROM swarm_alert_sent", commit=True)
        cog = Swarm.__new__(Swarm)
        cog.bot = bot
        return await fn(cog, bot, u)
    return asyncio.run(go())


def _rep(mid="m1"):
    return {"message_id": mid, "country": "de", "region": "", "flight_time": "18:00", "temp_c": 21.0,
            "label": "Lasius niger"}


async def _sent(bot):
    from utils.db import execute_db
    return [r["message_id"] for r in await execute_db(bot, "SELECT message_id FROM swarm_alert_sent", fetch=True)]


def test_alert_marked_only_after_delivery():
    async def c(cog, bot, u):
        await cog._send_alert(UID, [_rep()])
        return await _sent(bot), u.sent
    sent, dms = _run(c, "down")
    assert sent == [] and dms == []                                    # nächster Lauf versucht erneut
    sent, dms = _run(c, "ok")
    assert sent == ["m1"] and len(dms) == 1
    sent, dms = _run(c, "blocked")
    assert sent == ["m1"]                                              # gesperrt: nicht alle 5 Min erneut


def test_dm_result_codes():
    async def c(cog, bot, u):
        return await cog._dm(UID, lambda lang: discord.Embed(title="x"), "Test")
    assert _run(c, "ok") is True and _run(c, "blocked") is False and _run(c, "down") is None


def test_loops_survive_errors(monkeypatch):
    async def c(cog, bot, u):
        async def boom():
            raise RuntimeError("DB gesperrt")
        for name in ("_alert_once", "_geo_once", "_resolve_once"):
            monkeypatch.setattr(cog, name, boom)
        await cog.alert_loop.coro(cog)
        await cog.geo_loop.coro(cog)
        await cog.resolve_loop.coro(cog)
        return True
    assert _run(c)


def test_health_lists_swarm_loops(monkeypatch):
    import config as cfg
    from utils import health
    monkeypatch.setattr(cfg, "SWARM_CHANNEL_ID", 0)
    assert health._swarm_jobs() == []
    monkeypatch.setattr(cfg, "SWARM_CHANNEL_ID", 123)
    monkeypatch.setattr(cfg, "SWARM_WEATHER", False)
    monkeypatch.setattr(cfg, "SWARM_FORECAST", True)
    names = [j[1] for j in health._swarm_jobs()]
    assert names == ["alert_loop", "geo_loop", "resolve_loop", "forecast_loop"]
    from cogs.swarm import Swarm
    assert all(hasattr(Swarm, n) for n in names + ["weather_loop"])
