# SPDX-License-Identifier: AGPL-3.0-or-later
"""
ECC-Prüfung 5.3.11 → Korrekturen in 5.3.12:
  • /history: Preis-Zusammenfassung liest die richtige Spalte (added_at)
  • Wetter: Serverfehler (5xx) sind vorübergehend, Meldungen werden nicht endgültig „ohne Wetter“
  • Log-Schwärzung: auch sk-…-Schlüssel, Bearer-Header, Discord-Tokens, JSON-Form
  • KI-Werkzeuge: eingeschleuste Links in Fremdtext werden entfernt
  • Rabattcodes: nur echte Codes, Freitext ohne Links/Markdown
  • Abmelden = überall abmelden, aber nicht über fremde Seiten auslösbar
  • Upvote nur vom Board selbst, /submit mit Captcha, nicht-numerische IDs → 404
  • Schwarmflug: Speichern ist atomar und behält schon nachgetragenes Wetter
  • Aufräumen: verwaiste „gesehen“-Zeilen
"""
import asyncio
import sqlite3
import time
from pathlib import Path

import board_snapshot as BS

ROOT = Path(__file__).resolve().parent.parent


def test_history_price_summary_query_matches_schema():
    src = (ROOT / "cogs" / "notifications.py").read_text(encoding="utf-8")
    assert "MIN(added_at) AS oldest" in src and "MIN(created_at) AS oldest" not in src
    con = sqlite3.connect(":memory:")
    con.executescript((ROOT / "utils" / "schema.sql").read_text(encoding="utf-8"))
    cols = {r[1] for r in con.execute("PRAGMA table_info(user_price_tracking)")}
    assert "added_at" in cols and "created_at" not in cols


class _Resp:
    def __init__(self, status):
        self.status = status

    async def text(self):
        return "Service Unavailable"

    async def json(self, *a, **k):
        return {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Session:
    def __init__(self, status):
        self.status = status

    def get(self, *a, **k):
        return _Resp(self.status)


def test_weather_server_error_is_temporary():
    from datetime import date
    from utils import weather as W
    js = asyncio.run(W._fetch(_Session(503), 50.0, 8.0, date(2026, 6, 1)))
    assert js and js.get("error")                         # → Nachtrag bricht ab, später erneut
    assert asyncio.run(W._fetch(_Session(400), 50.0, 8.0, date(2026, 6, 1))) is None


def test_redact_more_secret_formats():
    from utils.logging_setup import redact
    assert redact("x?api_key=ABC&y=1") == "x?api_key=***&y=1"
    assert "secret123" not in redact('{"api_key": "secret123"}')
    assert "AAAAAAAA" not in redact("err sk-ant-api03-AAAAAAAAAAAAAAAAAAAAAAAA end")
    assert "abcdefghijklmnop1234" not in redact("Authorization: Bearer abcdefghijklmnop1234")
    assert "GaBcDe" not in redact("t " + ".".join(("MTIzNDU2Nzg5MDEyMzQ1Njc4OTAx", "GaBcDe", "abcdefghijklmnopqrstuvwxyz12345")))  # Attrappe, zur Laufzeit zusammengesetzt
    assert redact("Version 5.3.12, 12 Tests ok") == "Version 5.3.12, 12 Tests ok"


def test_ai_tool_text_has_no_injected_links():
    from utils.ai_tools import _clean
    out = _clean({"code": "AMEISE10", "discount": "20% [hier](https://evil.example) www.evil.de",
                  "shop_url": "https://shop.example"})
    assert "evil" not in out["discount"] and "hier" in out["discount"]
    assert out["shop_url"] == "https://shop.example"


def test_discount_code_fields_sanitized():
    from cogs import discount_codes as D
    assert D._CODE_RE.fullmatch("AMEISE-10%")
    for bad in ("KEIN VERSAND", "[x](https://a.b)", "https://a.b", "a" * 40):
        assert not D._CODE_RE.fullmatch(bad)
    assert D._plain("20% [klick](https://evil.example) **jetzt**") == "20% klick jetzt"


def _member_cookie(uid: str) -> str:
    from web.core import security as S
    exp = int(time.time()) + S._MEMBER_TTL
    return f"{uid}.{exp}.{S._member_sign(uid, exp)}"


def test_logout_logs_out_everywhere_but_not_cross_site():
    from aiohttp.test_utils import TestClient, TestServer
    from web import build_app
    from utils import account as A
    from utils.db import init_db

    uid = "880000000000000777"

    async def run():
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        A._PREFS.pop(uid, None)
        async with TestClient(TestServer(build_app(bot))) as c:
            c.session.cookie_jar.update_cookies({"board_member": _member_cookie(uid)})
            await c.get("/map/logout", headers={"Sec-Fetch-Site": "cross-site"}, allow_redirects=False)
            after_cross = A.prefs(uid).get("logout_before")
            c.session.cookie_jar.update_cookies({"board_member": _member_cookie(uid)})
            await c.get("/map/logout", headers={"Sec-Fetch-Site": "same-origin"}, allow_redirects=False)
            after_own = A.prefs(uid).get("logout_before")
        A._PREFS.pop(uid, None)
        return after_cross, after_own

    cross, own = asyncio.run(run())
    assert not cross                    # fremde Seite (<img src=/map/logout>) bewirkt nichts
    assert own                          # eigenes Abmelden: alle Sitzungen ungültig


def test_upvote_cross_site_ignored_and_bad_ids_404():
    from aiohttp.test_utils import TestClient, TestServer
    from web import build_app
    from utils.board_db import board_exec, board_init, board_one
    from utils.db import init_db

    async def run():
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        await board_init()
        sid = await board_exec("INSERT INTO board_submissions (type,title,body,status) "
                               "VALUES ('idea','Cross-Site 5312','x','approved')")
        async with TestClient(TestServer(build_app(bot))) as c:
            await c.post(f"/upvote/{sid}", headers={"Sec-Fetch-Site": "cross-site"}, allow_redirects=False)
            bad = (await c.get("/submission/abc", allow_redirects=False)).status
        n = await board_one("SELECT COUNT(*) AS n FROM board_votes WHERE submission_id=?", (sid,))
        await board_exec("DELETE FROM board_submissions WHERE id=?", (sid,))
        return n["n"], bad

    votes, bad = asyncio.run(run())
    assert votes == 0 and bad == 404


def test_submit_needs_captcha():
    from aiohttp.test_utils import TestClient, TestServer
    from web import build_app
    from utils.board_db import board_init, board_one
    from utils.db import init_db

    async def run():
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        await board_init()
        async with TestClient(TestServer(build_app(bot))) as c:
            page = await (await c.get("/submit")).text()
            r = await c.post("/submit", data={"title": "Ohne Captcha 5312", "type": "idea", "body": "x"},
                             allow_redirects=False)
        n = await board_one("SELECT COUNT(*) AS n FROM board_submissions WHERE title='Ohne Captcha 5312'")
        return page, r.status, n["n"]

    page, status, n = asyncio.run(run())
    assert "name=captcha " in page and "captcha_sig" in page
    assert n == 0                                           # ohne Lösung wird nichts gespeichert


def test_swarm_store_keeps_weather_only_for_same_report():
    from datetime import datetime, timezone
    from utils import swarm as S
    from utils.db import execute_db, init_db

    async def run():
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        now = datetime(2026, 6, 1, 18, 0, tzinfo=timezone.utc)
        p = {"taxa": [{"genus": "Lasius", "species": "niger", "qualifier": ""}],
             "date": "2026-06-01", "time": "18:00", "country": "de"}
        await S.store(bot, 990001, 1, now, p, "rule", 50.0, 8.0, "plz")
        await execute_db(bot, "UPDATE swarm_reports SET w_temp=24.5, w_state=1, w_src='ifs' "
                              "WHERE message_id='990001'", commit=True)
        p["weather"] = "sonnig"                            # Bearbeitung ohne Ort/Zeit-Änderung
        await S.store(bot, 990001, 1, now, p, "rule", 50.0, 8.0, "plz")
        keep = await execute_db(bot, "SELECT w_temp, w_state FROM swarm_reports WHERE message_id='990001'",
                                fetch=True)
        p["time"] = "20:00"                                # andere Uhrzeit → Wetter neu holen
        await S.store(bot, 990001, 1, now, p, "rule", 50.0, 8.0, "plz")
        redo = await execute_db(bot, "SELECT w_state FROM swarm_reports WHERE message_id='990001'", fetch=True)
        await S.remove(bot, 990001)
        return keep[0], redo[0]

    keep, redo = asyncio.run(run())
    assert keep["w_temp"] == 24.5 and keep["w_state"] == 1
    assert redo["w_state"] is None


def test_retention_removes_orphan_seen_rows():
    from utils.db import execute_db, init_db
    from utils.retention import run_retention

    async def run():
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        await execute_db(bot, "INSERT OR IGNORE INTO user_species_watch_seen (user_id, watched_species, product_id) "
                              "VALUES ('orphan-5312', 'lasius niger', 1)", commit=True)
        await run_retention(bot)
        return await execute_db(bot, "SELECT 1 FROM user_species_watch_seen WHERE user_id='orphan-5312'",
                                fetch=True)

    assert not asyncio.run(run())


def test_anonymous_pins_have_no_contact_link():
    src = (ROOT / "web" / "features" / "map.py").read_text(encoding="utf-8")
    assert 'if r["contact_ok"] else ""' not in src
    assert src.count('r["contact_ok"] and r["show_name"]') >= 2


def test_static_assets_not_writable_by_bot():
    conf = (ROOT / "deploy" / "systemd" / "aam-bot.service.d" / "10-hardening.conf").read_text(encoding="utf-8")
    line = next(l for l in conf.splitlines() if l.startswith("ReadWritePaths="))
    assert "/static" not in line
    from utils import map_geodata as M
    assert all(str(dest).startswith(str(M.GEN_DIR)) for *_x, dest in M.SOURCES)


# ── Nachprüfung (ECC auf 5.3.12) ──────────────────────────────────────────────

def test_log_filter_redacts_without_equals_sign_and_not_too_much():
    import logging
    from utils.logging_setup import RedactSecrets, redact
    rec = logging.LogRecord("x", logging.ERROR, __file__, 1, "Fehler: %s",
                            ('{"token": "geheim123"}',), None)
    RedactSecrets().filter(rec)
    assert "geheim123" not in rec.getMessage()
    for ok in ("Bot Benachrichtigungen gesendet", "Bot connected_successfully_now",
               "host a-very-long-subdomain-name-x.abcdef.averyveryverylongdomainsuffixhere.com"):
        assert redact(ok) == ok
    assert "def123" not in redact('{"api_key": "abc\\"def123"}')
    assert "zz" not in redact('{"client_secret": "zz"}')


def test_static_gen_cannot_shadow_code_files(tmp_path, monkeypatch):
    from utils import map_geodata as M
    monkeypatch.setattr(M, "GEN_DIR", tmp_path)
    (tmp_path / "map.js").write_text("alert(1)")
    (tmp_path / "leaflet.js").write_text("//")
    assert M.static_path("map.js") == M.STATIC_DIR / "map.js"          # Code bleibt aus static/
    assert M.static_path("leaflet.js") == tmp_path / "leaflet.js"      # Download aus data/static_gen


def test_domain_like_codes_and_texts_rejected():
    from cogs import discount_codes as D
    for bad in ("evil.com", "shop.de", "a.b.net"):
        assert D._DOMAIN_RE.search(bad)
    assert not D._DOMAIN_RE.search("SOMMER-25")
    assert "evil" not in D._plain("10% auf evil.com/x heute")


def test_availability_chunk_map():
    from utils.availability import split_availability_messages, split_availability_messages_mapped
    entries = ["Kopf"] + [f"Eintrag {i} " + "x" * 50 for i in range(6)]
    chunks, ends = split_availability_messages_mapped(entries, max_length=150)
    assert chunks == split_availability_messages(entries, max_length=150)
    assert len(ends) == len(entries) and ends == sorted(ends) and ends[-1] == len(chunks) - 1
    for i, e in enumerate(entries):                         # Eintrag endet im angegebenen Chunk
        assert e in chunks[ends[i]]


def test_lock_check_extras_and_foreign_index(tmp_path, monkeypatch):
    import update as U
    monkeypatch.setattr(U, "REPO_DIR", str(tmp_path))
    (tmp_path / "requirements.txt").write_text("paket[extra]==1.0\nanderes>=2\n")
    (tmp_path / "requirements.lock").write_text(
        "--extra-index-url https://evil.example/simple\npaket==1.0 \\\n    --hash=sha256:00\n")
    probs = U._lock_problems()
    assert not any(p.startswith("paket:") for p in probs)              # Extras erkannt
    assert any("nicht fest gepinnt" in p for p in probs)
    assert any("Lockfile-Zeile nicht erlaubt" in p for p in probs)


def test_discount_anonymised_even_if_discord_account_gone():
    from utils.account import delete_area
    from utils.db import execute_db, init_db

    class _Bot(BS.FakeBot):
        def get_user(self, _uid):
            return None

        async def fetch_user(self, _uid):
            raise RuntimeError("404 Unknown User")

    async def run():
        bot = _Bot(asyncio.get_running_loop())
        await init_db(bot)
        await execute_db(bot, "INSERT INTO discount_codes (message_id, shop, code, author, author_id) "
                              "VALUES ('m5312','S','ABC5312','alt','770000000000000001')", commit=True)
        _n, failed = await delete_area(bot, "770000000000000001", "all")
        row = await execute_db(bot, "SELECT author, author_id FROM discount_codes WHERE code='ABC5312'", fetch=True)
        await execute_db(bot, "DELETE FROM discount_codes WHERE code='ABC5312'", commit=True)
        return failed, dict(row[0])

    failed, row = asyncio.run(run())
    assert "discount" not in failed and row == {"author": "", "author_id": None}


def test_execute_tx_fn_rolls_back():
    from utils.db import execute_db, execute_tx_fn, init_db

    async def run():
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)

        def _tx(conn):
            conn.execute("INSERT INTO bot_flags (key, value) VALUES ('tx5312', '1')")
            raise ValueError("Abbruch")
        try:
            await execute_tx_fn(bot, _tx)
        except ValueError:
            pass
        return await execute_db(bot, "SELECT 1 FROM bot_flags WHERE key='tx5312'", fetch=True)

    assert not asyncio.run(run())


def test_ai_switch_ignores_stale_read():
    from utils import ai_chat as A
    gen = A._CHAT_GEN[0]
    A.set_chat_enabled(False, "test")
    assert A._CHAT_GEN[0] == gen + 1
    with A._CHAT_LOCK:                       # eine Lesung, die VOR dem Umschalten begann, darf nichts setzen
        stale_gen_ok = A._CHAT_GEN[0] == gen
    assert not stale_gen_ok and A.chat_enabled() is False
    A.set_chat_enabled(True, "test")


# ── 2. ECC-Runde zu 5.3.12 ──────────────────────────────────────────────────

def test_forecast_slot_survives_restart_and_late_ticks():
    from cogs.swarm import _pick_slot
    slots = (6, 9, 12, 15, 18)
    assert _pick_slot(slots, set(), 5) == (None, [])
    assert _pick_slot(slots, set(), 18) == (18, [6, 9, 12, 15])
    assert _pick_slot(slots, {6, 9, 12, 15}, 19) == (18, [])     # Stunde vorbei, Slot 18 noch offen → weiter
    assert _pick_slot(slots, {6, 9, 12, 15, 18}, 20) == (None, [])
    assert _pick_slot(slots, {6}, 13) == (12, [9])


def test_redact_prefixed_names_cookies_and_dicts():
    from utils.logging_setup import redact
    for raw, secret in (("DISCORD_TOKEN=abc123", "abc123"), ("password=hunter2", "hunter2"),
                        ('{"bot_token": "x1y2"}', "x1y2"), ('{"secret_key": "s3cr"}', "s3cr"),
                        ("client_secret: abc9", "abc9"), ('{"api_key": 12345}', "12345"),
                        ("Cookie: aam_s=zz77; x=1", "zz77"), ("Set-Cookie: aam_s=zz88; HttpOnly", "zz88"),
                        ("{'Authorization': 'Basic dXNlcjpwYXNz'}", "dXNlcjpwYXNz"),
                        ("bearer abcdefghijklmnopqrst", "abcdefghijklmnopqrst")):
        assert secret not in redact(raw), raw
    for ok in ("max_tokens=1024 input_tokens: 50", "Erfolge: 3, Bewertung: gut", "keyword=Lasius", "Monkey: 3"):
        assert redact(ok) == ok


def test_lockfile_lines_strict():
    from update import _lock_line_problems
    h = "--hash=sha256:" + "a" * 64
    assert _lock_line_problems(f"foo[a,b]==1.0 \\\n    {h} \\\n    {h}\n    # via bar\n") == []
    for bad in (f"foo==1.0 --global-option=x {h}\n", f"foo @ https://x.example/f.whl {h}\n",
                f"foo==1.* {h}\n", "foo==1.0\n", f"--index-url https://evil.example\nfoo==1.0 {h}\n",
                "foo==1.0 --hash=sha256:00\n"):
        assert _lock_line_problems(bad), bad


def test_domain_check_only_known_endings():
    from cogs import discount_codes as D
    for ok in ("ANT.SALE", "Min.Bestellwert", "SOMMER-25"):
        assert not D._DOMAIN_RE.search(ok), ok
    for bad in ("evil.com", "SAVE10.DE", "shop.de/x"):
        assert D._DOMAIN_RE.search(bad), bad
    assert D._plain("ab 50 € Min.Bestellwert") == "ab 50 € Min.Bestellwert"   # normale Wörter bleiben


def test_leaflet_download_rejected_on_hash_mismatch(tmp_path, monkeypatch):
    from utils import map_geodata as M

    class _R:
        def __init__(self, data):
            self.data = data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return self.data

    monkeypatch.setattr(M, "urlopen", lambda *a, **k: _R(b"alert('fremd')"))
    dest = tmp_path / "leaflet.js"
    out = M._download("https://unpkg.com/leaflet@1.9.4/dist/leaflet.js", dest, True)
    assert out.startswith("✗") and "SHA-256" in out and not dest.exists()
    from urllib.parse import urlparse
    assert set(M.PINNED_SHA256) == {
        d.name for u, d in M.SOURCES if urlparse(u).hostname == "unpkg.com"}



# ── 3. ECC-Runde zu 5.3.12 ──────────────────────────────────────────────────

def test_domain_check_keeps_word_like_codes():
    from cogs import discount_codes as D
    for ok in ("SAVE.IT", "FREE.TO", "X.ME", "SALE.CO"):
        assert not D._DOMAIN_RE.search(ok), ok
    assert D._DOMAIN_RE.search("evil.com") and D._DOMAIN_RE.search("SAVE10.DE")


def test_lockfile_simple_markers_allowed():
    from update import _lock_line_problems, _req_ok
    h = "--hash=sha256:" + "b" * 64
    assert _lock_line_problems(f'colorama==0.4.6 ; sys_platform == "win32" \\\n    {h}\n') == []
    assert _req_ok('foo==1.0; python_version < "3.11" and os_name != "nt"')
    assert not _req_ok('foo==1.0 ; os.system("x")') and not _req_ok("foo>=1.0")
    assert _lock_line_problems(f'foo==1.0 ; python_version < "3.11" --index-url x {h}\n')


def test_redact_is_fast_on_long_lines():
    from utils.logging_setup import redact
    for s in ("token_" * 3300, "a-" * 9900, "token_" * 6000 + "api_key=geheim"):
        t = time.perf_counter()
        out = redact(s)
        assert time.perf_counter() - t < 0.5
        assert "geheim" not in out
    out = redact("x" * 30000 + "ValueError: Ursache am Ende")
    assert "…[gekürzt]…" in out and out.endswith("ValueError: Ursache am Ende")


def test_unpinned_script_download_rejected(tmp_path, monkeypatch):
    from utils import map_geodata as M

    class _R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"//"
    monkeypatch.setattr(M, "urlopen", lambda *a, **k: _R())
    out = M._download("https://unpkg.com/neu@1/neu.js", tmp_path / "neu.js", True)
    assert out.startswith("✗") and not (tmp_path / "neu.js").exists()


def test_discount_retry_when_name_unknown_and_legacy_rows_exist():
    from utils.account import delete_area
    from utils.db import execute_db, init_db

    class _Bot(BS.FakeBot):
        def get_user(self, _uid):
            return None

        async def fetch_user(self, _uid):
            raise RuntimeError("404 Unknown User")

    uid = "770000000000000002"

    async def run():
        bot = _Bot(asyncio.get_running_loop())
        await init_db(bot)
        try:
            await execute_db(bot, "INSERT INTO discount_codes (message_id, shop, code, author, author_id) VALUES "
                                  "('m5312b','S','OLD5312','altname',NULL), ('m5312c','S','NEW5312','x',?)",
                             (uid,), commit=True)
            _n, failed = await delete_area(bot, uid, "discount")
            new = await execute_db(bot, "SELECT author_id FROM discount_codes WHERE code='NEW5312'", fetch=True)
            retry = await execute_db(bot, "SELECT 1 FROM account_delete_retry WHERE user_id=? AND area='discount'",
                                     (uid,), fetch=True)
            return failed, new[0]["author_id"], bool(retry)
        finally:
            await execute_db(bot, "DELETE FROM discount_codes WHERE code IN ('OLD5312','NEW5312')", commit=True)
            await execute_db(bot, "DELETE FROM account_delete_retry WHERE user_id=?", (uid,), commit=True)

    failed, new_author, retry = asyncio.run(run())
    assert "discount" in failed and new_author is None and retry


# ── 4. ECC-Runde zu 5.3.12 ──────────────────────────────────────────────────

def test_lock_marker_smuggling_and_option_names_rejected():
    import update
    assert not update._req_ok('foo==1.0 ; python_version < -"-config-settings=a=b"')
    assert not update._req_ok("--find-links==x")
    assert not update._req_ok("foo==1.0 ;")
    assert not update._req_ok('foo==1.0 ; evil_word == "x"')
    assert update._req_ok('foo==1.0 ; python_version < "3.11"')
    probs = update._lock_line_problems("--find-links==x \\\n    --hash=sha256:" + "a" * 64 + "\n")
    assert probs


def test_lock_read_error_raises_lockerror(tmp_path, monkeypatch):
    import update
    monkeypatch.setattr(update, "REPO_DIR", str(tmp_path))
    (tmp_path / "requirements.txt").write_text("foo==1.0\n")
    (tmp_path / "requirements.lock").write_bytes(b"\xff\xfe\x00kaputt")
    assert update._lock_problems()


def test_dotted_codes_only_without_lowercase_and_star_hash_not_code():
    import cogs.discount_codes as D
    for bad in ("evil.co", "Evil.co", "evil.Co", "a.eviL.co", "promo.me/x", "evil.cc", "shop.dev",
                "x.zip", "Min.Bestellwert", "evil.com", "SAVE10.DE", "SHOP.COM", "EVIL_.COM", "AB*CD", "AB#CD"):
        assert not D._code_ok(bad), bad
    for ok in ("SAVE.IT", "FREE.TO", "ANT.SALE", "SALE.CO", "SAVE10", "AMEISE-10%", "Sommer25"):
        assert D._code_ok(ok), ok
    out = D._plain("10 % bei Evil.co, shop.dev/x und evil.cc")
    assert "vil" not in out and "shop" not in out and "cc" not in out


def test_hash_mismatch_keeps_old_file(tmp_path, monkeypatch):
    from utils import map_geodata as M

    class _R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"alert('fremd')"
    monkeypatch.setattr(M, "urlopen", lambda *a, **k: _R())
    dest = tmp_path / "leaflet.js"
    dest.write_bytes(b"alt")
    out = M._download("https://unpkg.com/leaflet@1.9.4/dist/leaflet.js", dest, True)
    assert "alte Datei bleibt" in out and dest.read_bytes() == b"alt"


def _retry_bot(exc):
    class _Bot(BS.FakeBot):
        def get_user(self, _uid):
            return None

        async def fetch_user(self, _uid):
            raise exc
    return _Bot


def test_discount_deleted_discord_user_is_final():
    import discord
    from utils.account import delete_area
    from utils.db import execute_db, init_db

    class _Resp:
        status = 404
        reason = "Not Found"
    uid = "770000000000000003"

    async def run():
        bot = _retry_bot(discord.NotFound(_Resp(), "Unknown User"))(asyncio.get_running_loop())
        await init_db(bot)
        try:
            await execute_db(bot, "INSERT INTO discount_codes (message_id, shop, code, author, author_id) VALUES "
                                  "('m5312d','S','OLD5312D','altname',NULL), ('m5312e','S','NEW5312E','x',?)",
                             (uid,), commit=True)
            _n, failed = await delete_area(bot, uid, "discount")
            new = await execute_db(bot, "SELECT author_id FROM discount_codes WHERE code='NEW5312E'", fetch=True)
            retry = await execute_db(bot, "SELECT 1 FROM account_delete_retry WHERE user_id=?", (uid,), fetch=True)
            return failed, new[0]["author_id"], bool(retry)
        finally:
            await execute_db(bot, "DELETE FROM discount_codes WHERE code IN ('OLD5312D','NEW5312E')", commit=True)
            await execute_db(bot, "DELETE FROM account_delete_retry WHERE user_id=?", (uid,), commit=True)

    failed, new_author, retry = asyncio.run(run())
    assert "discount" not in failed and new_author is None and not retry


def test_fresh_delete_resets_retry_attempts():
    from utils.account import delete_area
    from utils.db import execute_db, init_db
    uid = "770000000000000004"

    async def run():
        bot = _retry_bot(RuntimeError("Discord nicht erreichbar"))(asyncio.get_running_loop())
        await init_db(bot)
        try:
            await execute_db(bot, "INSERT INTO discount_codes (message_id, shop, code, author, author_id) VALUES "
                                  "('m5312f','S','OLD5312F','altname',NULL)", commit=True)
            await execute_db(bot, "INSERT INTO account_delete_retry (user_id, area, attempts, last_error) "
                                  "VALUES (?, 'discount', 49, 'alt')", (uid,), commit=True)
            await delete_area(bot, uid, "discount", fresh=False)
            kept = await execute_db(bot, "SELECT attempts FROM account_delete_retry WHERE user_id=?", (uid,), fetch=True)
            await delete_area(bot, uid, "discount")
            reset = await execute_db(bot, "SELECT attempts FROM account_delete_retry WHERE user_id=?", (uid,), fetch=True)
            return kept[0]["attempts"], reset[0]["attempts"]
        finally:
            await execute_db(bot, "DELETE FROM discount_codes WHERE code='OLD5312F'", commit=True)
            await execute_db(bot, "DELETE FROM account_delete_retry WHERE user_id=?", (uid,), commit=True)

    kept, reset = asyncio.run(run())
    assert kept == 49 and reset == 0


# ── 5. ECC-Runde zu 5.3.12 ──────────────────────────────────────────────────

def test_redact_open_quote_counts_and_auth_scheme():
    from utils.logging_setup import redact
    assert redact('x token="abc') == 'x token="***"'
    assert redact("token_count: 7") == "token_count: 7"
    assert redact("Authorization: Bearer abcdefghijklmnopqrstuvwxyz") == "Authorization: ***"


def test_traceback_keeps_more_than_message_limit():
    import logging
    from utils.logging_setup import RedactSecrets
    try:
        raise ValueError("x" * 50_000 + " api_key=geheim ENDE")
    except ValueError:
        import sys
        rec = logging.LogRecord("t", logging.ERROR, __file__, 1, "fehler", (), sys.exc_info())
    RedactSecrets().filter(rec)
    assert "[gekürzt]" not in rec.exc_text and "geheim" not in rec.exc_text and rec.exc_text.endswith("ENDE")


def test_same_size_but_different_content_is_replaced(tmp_path, monkeypatch):
    from utils import map_geodata as M
    data = b'{"type": "neu"}'

    class _R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return data
    monkeypatch.setattr(M, "urlopen", lambda *a, **k: _R())
    dest = tmp_path / "x.geojson"
    dest.write_bytes(b'{"type": "alt"}')
    out = M._download("https://example.invalid/x.geojson", dest, False)
    assert out.startswith("✓") and dest.read_bytes() == data
    assert M._download("https://example.invalid/x.geojson", dest, False).startswith("=")


def test_export_marks_discount_incomplete_when_name_unknown():
    from utils.account import export_user
    from utils.db import execute_db, init_db
    uid = "770000000000000005"

    async def run():
        bot = _retry_bot(RuntimeError("Discord nicht erreichbar"))(asyncio.get_running_loop())
        await init_db(bot)
        try:
            await execute_db(bot, "INSERT INTO discount_codes (message_id, shop, code, author, author_id) VALUES "
                                  "('m5312g','S','OLD5312G','irgendwer',NULL)", commit=True)
            return await export_user(bot, uid)
        finally:
            await execute_db(bot, "DELETE FROM discount_codes WHERE code='OLD5312G'", commit=True)

    assert "discount_codes_posted" in asyncio.run(run()).get("incomplete", [])


def test_retry_drops_unknown_area_and_retention_rules():
    from utils.account import retry_pending_deletes
    from utils.db import execute_db, init_db
    from utils import retention
    uid = "770000000000000006"

    async def run():
        bot = _retry_bot(RuntimeError("x"))(asyncio.get_running_loop())
        await init_db(bot)
        await execute_db(bot, "INSERT INTO account_delete_retry (user_id, area, attempts, last_error) "
                              "VALUES (?, 'gibtsnicht', 0, 'alt')", (uid,), commit=True)
        await retry_pending_deletes(bot)
        return await execute_db(bot, "SELECT 1 FROM account_delete_retry WHERE user_id=?", (uid,), fetch=True)

    assert not asyncio.run(run())
    names = {n for n, _sql in retention._RULES}
    assert "fc_runs" in names and "account_delete_retry" not in names   # offene Löschaufträge bleiben


def test_reset_prefs_keeps_logout_marker_from_db():
    from utils import account as A
    from utils.db import execute_db, init_db
    uid = "770000000000000007"

    async def run():
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        try:
            await execute_db(bot, "INSERT OR REPLACE INTO user_prefs (user_id, logout_before) VALUES (?, 12345)",
                             (uid,), commit=True)
            A._PREFS.pop(uid, None)                     # Cache leer wie kurz nach dem Start
            await A._reset_prefs(bot, uid)
            row = await execute_db(bot, "SELECT logout_before FROM user_prefs WHERE user_id=?", (uid,), fetch=True)
            return row[0]["logout_before"] if row else None
        finally:
            await execute_db(bot, "DELETE FROM user_prefs WHERE user_id=?", (uid,), commit=True)
            A._PREFS.pop(uid, None)

    assert asyncio.run(run()) == 12345


# ── 6. ECC-Runde zu 5.3.12 ──────────────────────────────────────────────────

def test_forecast_give_up_flag_set_and_cleared_by_later_success():
    from datetime import datetime
    from cogs import swarm as SW
    from utils.db import execute_db, init_db
    day = "2099-06-01"

    async def run():
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        q = lambda sql, p=(): execute_db(bot, sql, p, fetch=True)  # noqa: E731
        try:
            at18 = datetime(2099, 6, 1, 19, 0)
            await SW._finish_slot(bot, day, 18, SW._FC_MAX_TRIES, None, at18)       # aufgegeben
            failed = await q("SELECT 1 FROM bot_flags WHERE key='fc_failed_18' AND value=?", (day,))
            done = await q("SELECT 1 FROM fc_runs WHERE day=? AND slot=18", (day,))
            await SW._finish_slot(bot, day, 18, SW._FC_MAX_TRIES + 1, {"ok_points": 3, "points": 4}, at18)
            cleared = await q("SELECT 1 FROM bot_flags WHERE key='fc_failed_18' AND value=?", (day,))
            await SW._finish_slot(bot, day, 15, 1, None, at18)                      # 1. Fehlversuch
            open15 = await q("SELECT 1 FROM fc_runs WHERE day=? AND slot=15", (day,))
            return bool(failed), bool(done), bool(cleared), bool(open15)
        finally:
            await execute_db(bot, "DELETE FROM fc_runs WHERE day=?", (day,), commit=True)
            await execute_db(bot, "DELETE FROM bot_flags WHERE key='fc_failed_18'", commit=True)

    failed, done, cleared, open15 = asyncio.run(run())
    assert failed and done and not cleared and not open15


def test_optimize_due_after_missed_sundays():
    from datetime import date
    from cogs.tasks import optimize_due
    assert optimize_due(date(2026, 12, 13), date(2026, 12, 6))          # Sonntag
    assert not optimize_due(date(2026, 12, 14), date(2026, 12, 13))     # Mo nach Lauf am So
    assert optimize_due(date(2026, 12, 14), date(2026, 12, 6))          # So verpasst → Mo
    assert optimize_due(date(2026, 12, 21), date(2026, 12, 8))          # Di-Nachholung, So verpasst
    assert optimize_due(date(2026, 12, 14), None)


def test_fc_runs_retention_sql_runs():
    from utils.db import execute_db, init_db
    from utils.retention import run_retention

    async def run():
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        await execute_db(bot, "INSERT OR IGNORE INTO fc_runs (day, slot) VALUES (date('now','-40 days'), 6), "
                              "(date('now'), 6)", commit=True)
        out = await run_retention(bot)
        left = await execute_db(bot, "SELECT day FROM fc_runs WHERE day < date('now','-30 days')", fetch=True)
        return out, left

    out, left = asyncio.run(run())
    assert out.get("fc_runs", 0) >= 1 and not left


def test_free_text_keeps_words_but_drops_domains():
    from cogs import discount_codes as D
    assert D._plain("gilt ab 1.Bestellung bis 25.Oktober") == "gilt ab 1.Bestellung bis 25.Oktober"
    for bad in ("evil.cc", "Evil.co", "shop.dev/x", "evil。com", "evil．com", "ev​il.com", "discord.gg/x"):
        assert "vil" not in D._plain("x " + bad) and "gg" not in D._plain("x " + bad), bad


def test_redact_any_auth_scheme_and_more_names():
    from utils.logging_setup import redact
    assert redact("Authorization: Token abc123") == "Authorization: ***"
    assert redact("token: Bot abc123") == "token: ***"
    assert redact("password: Basic dXNlcjpwYXNz") == "password: ***"
    assert redact("password=a b c") == "password=***"
    for t in ("session_id=abc", "passphrase=abc", "private_key=abc", "pw=abc"):
        assert "abc" not in redact(t), t
    assert redact("compass=1 bypass=2") == "compass=1 bypass=2"
    long = "x" * 25_000 + " sk-" + "A" * 40
    assert "AAAA" not in redact(long)                       # erst schwärzen, dann kürzen


def test_reset_prefs_uses_one_locked_transaction():
    import inspect
    from utils import account as A
    assert "execute_tx_fn" in inspect.getsource(A._reset_prefs)
