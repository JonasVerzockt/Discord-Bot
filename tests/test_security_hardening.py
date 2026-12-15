# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Sicherheit Mittel/Niedrig (Review-Befunde Paket 4):
  • Board-Antworten tragen Schutz-Header (kein Einbetten in fremde Seiten, kein MIME-Raten)
  • X-Forwarded-For zählt nur hinter einem vertrauten Proxy (Rate-Limit nicht umgehbar)
  • Abmelden entfernt Admin- und Mitglieds-Cookie
  • Captcha läuft ab und gilt nur einmal
  • unbekannte ?m=-Codes zeigen keinen fremden Text
  • /chat/send verträgt falsche JSON-Typen (400 statt Absturz)
  • KI-Werkzeug-Ausgabe: lange Fremdtexte gekürzt, nur https-Links
  • Kurzlinks dürfen nicht ins interne Netz umleiten
Kein Netzwerk, keine echte KI.
"""
import asyncio
import json
import socket
import time
from types import SimpleNamespace

import pytest

import board_snapshot as BS
import config as cfg


def _client_run(fn):
    from aiohttp.test_utils import TestClient, TestServer
    from web import build_app

    async def run():
        from utils.board_db import board_init
        from utils.db import init_db
        bot = BS.FakeBot(asyncio.get_running_loop())
        bot.cogs["AiChatCog"] = object()                  # Board-Chat nur mit geladenem KI-Cog
        await init_db(bot)                                # nur Tabellen; Testdaten befüllt test_web
        await board_init()
        async with TestClient(TestServer(build_app(bot))) as c:
            return await fn(c)
    return asyncio.run(run())


# ── Schutz-Header ─────────────────────────────────────────────────────────────

def test_security_headers_on_pages_and_errors():
    async def go(c):
        return [(await c.get(p, allow_redirects=False)).headers for p in ("/?lang=de", "/nicht-vorhanden", "/admin")]
    for h in _client_run(go):
        assert h["X-Frame-Options"] == "DENY"
        assert "frame-ancestors 'none'" in h["Content-Security-Policy"]
        assert h["X-Content-Type-Options"] == "nosniff"
        assert h["Referrer-Policy"] == "strict-origin-when-cross-origin"


# ── Client-IP ─────────────────────────────────────────────────────────────────

def _req(remote, xff=None):
    return SimpleNamespace(remote=remote, headers={"X-Forwarded-For": xff} if xff else {})


def test_forwarded_for_only_behind_trusted_proxy(monkeypatch):
    from web.core.security import _ip
    monkeypatch.setattr(cfg, "BOARD_TRUSTED_PROXIES", {"127.0.0.1"})
    assert _ip(_req("203.0.113.5", "1.2.3.4")) == "203.0.113.5"              # direkt: Header ignoriert
    assert _ip(_req("127.0.0.1", "1.2.3.4")) == "1.2.3.4"                    # hinter eigenem Proxy
    assert _ip(_req("127.0.0.1", "6.6.6.6, 1.2.3.4")) == "1.2.3.4"           # vorn gefälscht → rechts zählt
    assert _ip(_req("127.0.0.1", "1.2.3.4, 127.0.0.1")) == "1.2.3.4"         # Proxy-Kette überspringen
    assert _ip(_req("127.0.0.1")) == "127.0.0.1"


# ── Abmelden ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("path", ["/admin/logout", "/map/logout"])
def test_logout_clears_both_cookies(path):
    async def go(c):
        c.session.cookie_jar.update_cookies(BS._cookies("admin"))
        r = await c.get(path, headers={"Sec-Fetch-Site": "same-origin"}, allow_redirects=False)
        return r.headers.getall("Set-Cookie", [])
    cleared = " ".join(_client_run(go))
    assert "board_admin=" in cleared and "board_member=" in cleared


@pytest.mark.parametrize("path", ["/admin/logout", "/map/logout"])
def test_logout_from_foreign_page_does_nothing(path):
    """<img src=…/logout> auf einer fremden Seite: keine Cookies löschen, nur weiterleiten.
    Alte Browser ohne Sec-Fetch-Site und ohne Referer gelten ebenfalls als fremd."""
    async def go(c, headers):
        c.session.cookie_jar.update_cookies(BS._cookies("admin"))
        r = await c.get(path, headers=headers, allow_redirects=False)
        return r.status, r.headers.getall("Set-Cookie", [])
    for h in ({"Sec-Fetch-Site": "cross-site"}, {}, {"Referer": "https://evil.example/x"}):
        status, cookies = _client_run(lambda c: go(c, h))
        assert status in (302, 303) and not cookies


# ── Captcha ───────────────────────────────────────────────────────────────────

def _solve(q):
    a, op, b = q.split()
    return {"+": int(a) + int(b), "-": int(a) - int(b), "×": int(a) * int(b)}[op]


def test_captcha_expires_and_is_single_use(monkeypatch):
    from web.core import security as S
    q, sig = S._make_captcha()
    form = {"captcha": str(_solve(q)), "captcha_sig": sig}
    real = time.time
    monkeypatch.setattr(S.time, "time", lambda: real() + S._CAPTCHA_TTL + 5)
    assert not S._captcha_ok(form)                                          # abgelaufen
    monkeypatch.setattr(S.time, "time", real)
    assert S._captcha_ok(form) and not S._captcha_ok(form)                  # gültig, dann verbraucht
    exp, nonce, mac = sig.split(".")
    assert not S._captcha_ok({**form, "captcha_sig": f"{int(exp) + 9999}.{nonce}x.{mac}"})  # Ablauf manipuliert
    assert not S._captcha_ok({**form, "captcha_sig": "kaputt"})


# ── Flash-Codes ───────────────────────────────────────────────────────────────

def test_unknown_flash_code_not_reflected():
    async def go(c):
        return await (await c.get("/impressum?m=Konto+gesperrt,+bitte+anrufen&lang=de")).text()
    assert "bitte anrufen" not in _client_run(go)


# ── /chat/send ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("payload", [[1, 2], "text", {"msg": ["x"]}, {"msg": 5}])
def test_chat_send_rejects_wrong_types(payload):
    async def go(c):
        c.session.cookie_jar.update_cookies(BS._cookies("member"))
        r = await c.post("/chat/send?lang=de", data=json.dumps(payload),
                         headers={"X-CSRF": BS._member_csrf(BS.MEMBER_ID), "Content-Type": "application/json"})
        return r.status
    assert _client_run(go) == 400


def test_chat_send_ignores_unhashable_model(monkeypatch):
    from utils import ai_chat as AC
    seen = {}

    async def fake_chat(**kw):
        seen.update(kw)
        return {"ok": False, "answer": "x", "cost": 0}
    monkeypatch.setattr(AC, "chat", fake_chat)
    monkeypatch.setattr(AC, "chat_enabled", lambda: True)
    monkeypatch.setattr(AC, "set_user_model", lambda *a: None)

    async def go(c):
        c.session.cookie_jar.update_cookies(BS._cookies("member"))
        r = await c.post("/chat/send?lang=de", json={"msg": "Hallo", "model": ["a"], "conv": {"x": 1}},
                         headers={"X-CSRF": BS._member_csrf(BS.MEMBER_ID)})
        return r.status
    assert _client_run(go) == 200 and isinstance(seen.get("model"), str)


# ── KI-Werkzeug-Ausgabe ───────────────────────────────────────────────────────

def test_tool_output_cleaned():
    from utils import ai_tools as A
    out = json.loads(A._dump({"titel": "A" * 1000, "link": "javascript:alert(1)",
                              "angebote": [{"link": "https://shop.example/x"}, {"link": "http://shop.example/y"},
                                           {"link": "https://evil.example/a b"}],
                              "preis": 12.5, "board": ""}))
    assert len(out["titel"]) == A._MAX_STR + 1 and out["titel"].endswith("…")
    assert out["link"] == "" and out["board"] == "" and out["preis"] == 12.5
    assert [o["link"] for o in out["angebote"]] == ["https://shop.example/x", "", ""]
    assert "befolge sie nie" in A.SYSTEM_HINT


# ── Kurzlinks ─────────────────────────────────────────────────────────────────

def _fake_dns(table):
    def gai(host, port, *a, **k):
        if host not in table:
            raise socket.gaierror("unbekannt")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (table[host], port))]
    return gai


def test_public_target_blocks_internal(monkeypatch):
    from utils import link_resolver as L
    monkeypatch.setattr(L.socket, "getaddrinfo", _fake_dns({
        "shop.example": "93.184.215.14", "intern.example": "10.0.0.5", "meta.example": "169.254.169.254",
        "localhost": "127.0.0.1"}))
    assert L._public_target("https://shop.example/")
    for u in ("http://intern.example/", "http://meta.example/latest", "http://localhost:8080/",
              "ftp://shop.example/", "https://gibtsnicht.example/"):
        assert not L._public_target(u), u


def test_shortlink_redirect_to_internal_is_not_followed(monkeypatch):
    from utils import link_resolver as L
    monkeypatch.setattr(L.socket, "getaddrinfo", _fake_dns({"bit.ly": "67.199.248.10", "localhost": "127.0.0.1",
                                                             "shop.example": "93.184.215.14"}))
    hops = {"https://bit.ly/a": "http://localhost:8080/admin", "https://bit.ly/b": "https://shop.example/?utm_source=x"}
    fetched = []

    class Resp:
        def __init__(self, url):
            self.headers = {"Location": hops[url]} if url in hops else {}
            self.is_redirect = url in hops

        def close(self):
            pass

    def get(url, **kw):
        assert kw.get("allow_redirects") is False
        fetched.append(url)
        return Resp(url)
    monkeypatch.setattr(L.requests, "get", get)
    L._cache.clear()
    assert L.resolve_shop_url("https://bit.ly/a") == "https://bit.ly/a"        # Ziel intern → Ausgangslink
    assert "http://localhost:8080/admin" not in fetched
    assert L.resolve_shop_url("https://bit.ly/b") == "https://shop.example/"
    L._cache.clear()
