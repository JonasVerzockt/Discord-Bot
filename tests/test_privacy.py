# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Datenschutz und Konto (Paket 6):
  • Standort-Versatz: geheimer HMAC-Schlüssel statt berechenbarem sha256(user_id),
    einmalige Umstellung bestehender Pins (alter Versatz ab, neuer drauf)
  • Löschen je Bereich in EINER Transaktion; Fehlschlag → Nachlauf vorgemerkt und nachgeholt
  • Einstellungen: nur geänderte Spalten schreiben (kein Überschreiben mit Standardwerten)
  • Logs: API-Schlüssel in URLs maskiert; Statusseite ohne rohe Fehlertexte
"""
import asyncio
import hashlib
import logging

import board_snapshot as BS

UID = "880000000000000777"


def _run(fn):
    async def go():
        from utils.db import init_db
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        return await fn(bot)
    return asyncio.run(go())


# ── Standort-Versatz ──────────────────────────────────────────────────────────
def _legacy_fuzz(lat, lon, uid, meters):
    """Der alte Versatz bis 5.3.10 (öffentlich nachrechenbar)."""
    from utils import geo
    h = hashlib.sha256(str(uid).encode()).digest()
    dlat, dlon = geo._offset(h, lat, meters)
    return round(lat + dlat, 5), round(lon + dlon, 5)


def test_fuzz_is_secret_stable_and_bounded():
    from utils import geo
    a = geo.fuzz(50.0, 8.0, UID, 3000)
    assert a == geo.fuzz(50.0, 8.0, UID, 3000)                       # fest pro Person
    assert a != _legacy_fuzz(50.0, 8.0, UID, 3000)                   # nicht mehr aus der ID ableitbar
    assert geo._KEY_FILE.exists() and len(geo._KEY_FILE.read_bytes()) == 32
    dist_m = ((a[0] - 50.0) * 111_320) ** 2 + ((a[1] - 8.0) * 111_320 * 0.6428) ** 2
    assert dist_m ** 0.5 <= 3010                                     # innerhalb des Radius (+Rundung)


def test_legacy_offset_reversible():
    from utils import geo
    for lat, lon in ((47.4, 9.4), (54.3, 10.1), (48.2, 16.4)):
        f = _legacy_fuzz(lat, lon, UID, 3000)
        back = geo.unfuzz_legacy(*f, UID, 3000)
        assert abs(back[0] - lat) < 2e-5 and abs(back[1] - lon) < 2e-5


def test_migrate_fuzz_once():
    from utils import geo
    from utils.map_store import migrate_fuzz
    from utils.db import execute_db
    centre = (51.0, 7.0)
    old = _legacy_fuzz(*centre, UID, 3000)

    async def go(bot):
        await execute_db(bot, "DELETE FROM bot_flags WHERE key='geo_fuzz_v'", commit=True)
        await execute_db(bot, "DELETE FROM map_entries WHERE user_id=?", (UID,), commit=True)
        await execute_db(bot, "INSERT INTO map_entries (user_id, country, lat_fuzzed, lon_fuzzed) "
                              "VALUES (?, 'de', ?, ?)", (UID, *old), commit=True)
        n1 = await migrate_fuzz(bot, 3000)
        n2 = await migrate_fuzz(bot, 3000)                            # zweiter Lauf: nichts mehr
        row = (await execute_db(bot, "SELECT lat_fuzzed, lon_fuzzed FROM map_entries WHERE user_id=?",
                                (UID,), fetch=True))[0]
        await execute_db(bot, "DELETE FROM map_entries WHERE user_id=?", (UID,), commit=True)
        return n1, n2, (row["lat_fuzzed"], row["lon_fuzzed"])
    n1, n2, new = _run(go)
    assert n1 >= 1 and n2 == 0
    expect = geo.fuzz(*centre, UID, 3000)
    assert abs(new[0] - expect[0]) < 2e-5 and abs(new[1] - expect[1]) < 2e-5


# ── Löschen ───────────────────────────────────────────────────────────────────
def test_delete_area_is_atomic_and_retried(monkeypatch):
    from utils import account as A
    from utils.db import execute_db

    async def go(bot):
        await execute_db(bot, "DELETE FROM account_delete_retry", commit=True)
        await execute_db(bot, "INSERT INTO dm_log (user_id, preview) VALUES (?, 'x')", (UID,), commit=True)
        monkeypatch.setitem(A.AREAS, "history", [("DELETE FROM dm_log WHERE user_id=?", False),
                                                 ("DELETE FROM gibt_es_nicht WHERE user_id=?", False)])
        n, failed = await A.delete_area(bot, UID, "history")
        kept = await execute_db(bot, "SELECT COUNT(*) AS n FROM dm_log WHERE user_id=?", (UID,), fetch=True)
        queued = await execute_db(bot, "SELECT area FROM account_delete_retry WHERE user_id=?", (UID,), fetch=True)
        monkeypatch.setitem(A.AREAS, "history", [("DELETE FROM dm_log WHERE user_id=?", False)])
        done = await A.retry_pending_deletes(bot)
        left = await execute_db(bot, "SELECT COUNT(*) AS n FROM dm_log WHERE user_id=?", (UID,), fetch=True)
        q2 = await execute_db(bot, "SELECT COUNT(*) AS n FROM account_delete_retry", fetch=True)
        return failed, kept[0]["n"], [r["area"] for r in queued], done, left[0]["n"], q2[0]["n"]
    failed, kept, queued, done, left, q2 = _run(go)
    assert failed == ["history"] and kept == 1                       # Rollback: nichts halb gelöscht
    assert queued == ["history"]
    assert done == 1 and left == 0 and q2 == 0


def test_delete_covers_new_tables():
    from utils import account as A
    sqls = " ".join(q for area in A.AREAS.values() for q, _ in area)
    for t in ("notification_feedback", "swarm_season", "ch_delivery_shops"):
        assert t in sqls
    keys = {k for k, _, _ in A._EXPORT}
    assert {"notification_feedback", "swarm_season_start", "ai_budget_daily"} <= keys
    assert "LIMIT 30" not in {k: q for k, q, _ in A._EXPORT}["ai_budget_daily"]


# ── Einstellungen ─────────────────────────────────────────────────────────────
def test_set_prefs_writes_only_changed_columns(monkeypatch):
    from utils import account as A
    from utils.db import execute_db

    async def go(bot):
        await execute_db(bot, "DELETE FROM user_prefs WHERE user_id=?", (UID,), commit=True)
        await execute_db(bot, "INSERT INTO user_prefs (user_id, quiet_start, quiet_end, intros) "
                              "VALUES (?, 22, 7, 0)", (UID,), commit=True)
        monkeypatch.setattr(A, "_LOADED", False)                      # Start-Ladevorgang fehlt
        A._PREFS.pop(UID, None)
        await A.set_prefs(bot, UID, rsvp_reminder=0)
        row = (await execute_db(bot, "SELECT * FROM user_prefs WHERE user_id=?", (UID,), fetch=True))[0]
        await execute_db(bot, "DELETE FROM user_prefs WHERE user_id=?", (UID,), commit=True)
        A._PREFS.pop(UID, None)
        return dict(row)
    row = _run(go)
    assert row["rsvp_reminder"] == 0
    assert (row["quiet_start"], row["quiet_end"], row["intros"]) == (22, 7, 0)   # nicht zurückgesetzt


# ── Logs / Status ─────────────────────────────────────────────────────────────
def test_api_key_redacted_in_logs():
    from utils.logging_setup import RedactSecrets, redact
    assert redact("500 for url: https://x/api?shop_id=1&api_key=GEHEIM&page=0") == \
        "500 for url: https://x/api?shop_id=1&api_key=***&page=0"
    assert redact("check_key=abc") == "check_key=abc"                 # nur echte Schlüssel-Parameter
    rec = logging.LogRecord("g", logging.WARNING, __file__, 1, "Fehler: %s", ("url?api_key=GEHEIM",), None)
    RedactSecrets().filter(rec)
    assert "GEHEIM" not in rec.getMessage()


def test_status_error_text_is_neutral():
    from utils import health
    txt = health._err(RuntimeError("/home/bot/data/bot.db: database is locked"))
    assert "/home" not in txt and "locked" not in txt


def test_sensitive_command_params_hidden():
    import cogs.command_log as CL
    assert {"login", "schlagwort"} <= CL._SENSITIVE_PARAMS
