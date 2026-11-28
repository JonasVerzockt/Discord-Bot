# SPDX-License-Identifier: AGPL-3.0-or-later
"""
KI-Werkzeug shop_info (utils/ai_tools.py): Preisniveau mit Richtung statt nackter Zahl.
Positiv = teurer als der Median der Shops je Art, negativ = günstiger, bis ±2 % = im Schnitt
(gleiche Einordnung wie der Slash-Befehl /shop).
"""
import asyncio
import json

import pytest

from utils import ai_tools as A
from utils import directory as D


@pytest.mark.parametrize("level,verdict", [(28, "teurer"), (3, "teurer"), (2, "im_schnitt"), (0, "im_schnitt"),
                                           (-2, "im_schnitt"), (-3, "guenstiger"), (-40, "guenstiger"),
                                           (None, None)])
def test_price_level_verdict(level, verdict):
    assert D.price_level_verdict(level) == verdict


def _shop(level, n=7):
    return {"name": "Antstore", "domain": "antstore.net", "country": "de", "species_count": 350,
            "offers_count": 400, "instock_count": 59, "exclusive": ["Formica polyctena"],
            "price_level": level, "price_level_n": n}


def _run(monkeypatch, shop):
    monkeypatch.setattr(D, "loaded_reviews", lambda: {"antstore.net": {"avg": 9.13, "count": 52, "last": "16.10.2026"}})
    monkeypatch.setattr(D, "find_shop", lambda q, reviews=None: shop)
    monkeypatch.setattr(D, "partner_of", lambda dom: None)

    async def no_delivery(bot, dom):
        return {"avg": 2.6}
    monkeypatch.setattr(D, "delivery_of", no_delivery)
    return json.loads(asyncio.run(A.run_tool("shop_info", {"shop": "Antstore"})))


def test_shop_info_states_direction(monkeypatch):
    out = _run(monkeypatch, _shop(28))
    assert "preisniveau_prozent_vs_schnitt" not in out                    # alte, mehrdeutige Angabe
    assert out["preisniveau"] == {"einordnung": "teurer", "abweichung_prozent": 28, "verglichene_arten": 7,
                                  "bezug": "günstigster Shop-Preis je Art gegen den Median aller Shops mit dieser Art"}
    assert out["bewertung_schnitt_von_10"] == 9.13 and out["lieferzeit_tage_schnitt"] == 2.6


def test_shop_info_cheaper_and_unknown(monkeypatch):
    out = _run(monkeypatch, _shop(-15, n=4))
    assert out["preisniveau"]["einordnung"] == "guenstiger" and out["preisniveau"]["abweichung_prozent"] == 15
    assert _run(monkeypatch, _shop(None, n=0))["preisniveau"] is None     # zu wenig Vergleich → keine Angabe


def test_tool_description_mentions_direction():
    desc = next(t for t in A.TOOLS if t["name"] == "shop")["description"]
    assert "teurer/guenstiger/im_schnitt" in desc


def test_slash_command_texts_exist_for_every_verdict():
    from utils.localization import l10n
    for key in ("dir_shop_level_avg", "dir_shop_level_below", "dir_shop_level_above"):
        for lang in ("de", "en", "eo"):
            text = l10n.get(key, lang, p=28, n=7)
            assert text != key and "7" in text, (key, lang)


# ── Gebündelte Werkzeuge (art, shop, schwarmflug, termine, markt) ─────────────

import os                                                                    # noqa: E402
from datetime import datetime as _dt, timedelta as _td                       # noqa: E402
from pathlib import Path                                                     # noqa: E402

import board_snapshot as BS                                                  # noqa: E402


def test_tool_set_and_aliases():
    names = [t["name"] for t in A.TOOLS]
    assert names == ["art_suchen", "art", "shop", "schwarmflug", "termine", "markt"]
    for t in A.TOOLS:
        assert t["description"] and t["input_schema"]["type"] == "object"
    assert set(A._ALIASES) == {"angebote", "preisverlauf", "shop_info", "rabattcodes"}


def _db_run(coro_fn):
    async def go():
        from utils.db import init_db, execute_db
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        return await coro_fn(bot, execute_db)
    return asyncio.run(go())


def _today():
    from utils.timez import BERLIN
    return _dt.now(BERLIN).date()


def test_art_saison(monkeypatch):
    from utils import season as SEA
    sp = {"name": "Lasius niger", "key": "lasius niger", "offers": [], "shops": []}

    async def fake_art(name):
        return sp
    monkeypatch.setattr(A, "_art", fake_art)
    SEA._cache.update(at=0.0, days=None)

    async def c(bot, db):
        await db(bot, "DELETE FROM species_stock_daily", commit=True)
        rows = []
        for i in range(420):
            d = _today() - _td(days=i)
            rows.append((d.isoformat(), "*", 1))
            if 3 <= d.month <= 6:
                rows.append((d.isoformat(), "lasius niger", 2))
        from utils.db import execute_many
        await execute_many(bot, "INSERT INTO species_stock_daily(day, species_key, shops) VALUES (?,?,?)", rows)
        out = json.loads(await A.run_tool("art", {"art": "Lasius niger", "ansicht": "saison"}))
        await db(bot, "DELETE FROM species_stock_daily", commit=True)
        return out
    out = _db_run(c)
    SEA._cache.update(at=0.0, days=None)
    assert out["art_der_verfuegbarkeit"] == "saisonal" and out["zeitraeume"] == ["März bis Juni"]
    assert out["anteil_tage_lagernd_je_monat"]["April"] == 100 and out["anteil_tage_lagernd_je_monat"]["August"] == 0


SHOPS = {"_meta": {"fetched_at": "2026-11-28T08:00:00+00:00"},
         "1": {"id": 1, "name": "ShopDE", "country": "de", "url": "https://de.example", "products": [
             {"id": 11, "species": "Messor barbarus", "title": "Messor barbarus", "min_price": 20, "max_price": 20,
              "currency_iso": "EUR", "in_stock": True, "is_active": True, "antcheck_url": "https://ac/11"}]},
         "2": {"id": 2, "name": "ShopCH", "country": "ch", "url": "https://ch.example", "products": [
             {"id": 21, "species": "Messor barbarus", "title": "Messor barbarus", "min_price": 30, "max_price": 30,
              "currency_iso": "CHF", "in_stock": True, "is_active": True, "antcheck_url": "https://ac/21"}]},
         "3": {"id": 3, "name": "ShopAT", "country": "at", "url": "https://at.example", "products": [
             {"id": 31, "species": "Messor barbarus", "title": "Messor barbarus", "min_price": 25, "max_price": 25,
              "currency_iso": "EUR", "in_stock": True, "is_active": True, "antcheck_url": "https://ac/31"}]}}


@pytest.fixture()
def shops_file(monkeypatch):
    f = Path(os.environ["SHOPS_DATA_FILE"])
    orig = f.read_text(encoding="utf-8")
    f.write_text(json.dumps(SHOPS), encoding="utf-8")
    sp = {"name": "Messor barbarus", "key": "messor barbarus", "offers": [], "shops": []}

    async def fake_art(name):
        return sp
    monkeypatch.setattr(A, "_art", fake_art)
    yield
    f.write_text(orig, encoding="utf-8")


def test_art_by_shop_country(shops_file):
    async def c(bot, db):
        return json.loads(await A.run_tool("art", {"art": "Messor barbarus", "shop_laender": ["DE", "at"]}))
    out = _db_run(c)
    assert sorted(o["shop"] for o in out["angebote"]) == ["ShopAT", "ShopDE"]
    assert {o["land"] for o in out["angebote"]} == {"de", "at"} and out["filter"] == {"shop_laender": ["de", "at"]}


def test_art_delivery_to_switzerland(shops_file):
    async def c(bot, db):
        await db(bot, "DELETE FROM ch_delivery_shops", commit=True)
        await db(bot, "INSERT INTO ch_delivery_shops (shop_id) VALUES (1)", commit=True)
        out = json.loads(await A.run_tool("art", {"art": "Messor barbarus", "lieferung_ch": True}))
        await db(bot, "DELETE FROM ch_delivery_shops", commit=True)
        return out
    out = _db_run(c)
    assert sorted(o["shop"] for o in out["angebote"]) == ["ShopCH", "ShopDE"]      # AT liefert nicht in die CH
    assert out["filter"] == "liefert in die Schweiz"


def test_markt_overview(shops_file):
    out = json.loads(asyncio.run(A.run_tool("markt", {})))
    assert set(out) >= {"shops", "angebote_aktiv", "arten", "preise_eur", "meistverbreitete_arten", "board"}
    assert isinstance(out["preise_eur"], dict)


async def _swarm_seed(bot, db):
    from utils import swarm as S
    for t in ("swarm_reports", "fc_pred", "fc_points"):
        await db(bot, f"DELETE FROM {t}", commit=True)
    now = _dt.now().astimezone()
    base = [("2024-07-10", "Lasius", "niger", "BY", "18:00", 24), ("2025-07-12", "Lasius", "niger", "BY", "19:00", 26),
            ("2025-07-20", "Lasius", "niger", "BW", "17:00", 22), ("2025-07-21", "Lasius", "flavus", "BY", "16:00", 23)]
    mid = 9500000000000000
    for d, g, sp, rg, tm, temp in base:
        mid += 1
        await S.store(bot, mid, 77, now, {"taxa": [{"genus": g, "species": sp, "qualifier": ""}], "date": d, "time": tm,
                                          "temp": temp, "country": "de", "region": rg, "place": "Geheimweg 3"}, "rule")
    today = _today().isoformat()
    for i in range(3):
        mid += 1
        await S.store(bot, mid, 78, now, {"taxa": [{"genus": "Messor", "species": "barbarus", "qualifier": ""}],
                                          "date": today, "time": "15:00", "country": "de", "region": "BY",
                                          "place": "Musterstraße 1"}, "rule")
    await db(bot, "INSERT INTO fc_points (key, lat, lon, country, region, kind) VALUES "
                  "('48.1,11.5', 48.1, 11.5, 'de', 'BY', 'grid'), ('48.7,9.1', 48.7, 9.1, 'de', 'BW', 'grid')", commit=True)
    await db(bot, "INSERT INTO fc_pred (key, day, taxon, p, level, h_from, h_to, temp, run_at) VALUES "
                  "('48.1,11.5', ?, 'Lasius niger', 0.9, 3, 17, 20, 25, 'x'), "
                  "('48.7,9.1', ?, 'Lasius niger', 0.5, 1, 16, 19, 21, 'x'), "
                  "('48.1,11.5', ?, 'Messor', 0.6, 2, 14, 18, 25, 'x')", (today, today, today), commit=True)


def test_schwarmflug_prognose():
    async def c(bot, db):
        await _swarm_seed(bot, db)
        all_ = json.loads(await A.run_tool("schwarmflug", {"modus": "prognose"}))
        by = json.loads(await A.run_tool("schwarmflug", {"modus": "prognose", "region": "Baden-Württemberg"}))
        bad = json.loads(await A.run_tool("schwarmflug", {"modus": "prognose", "region": "Atlantis"}))
        return all_, by, bad
    all_, by, bad = _db_run(c)
    ln = next(e for e in all_["chancen"] if e["taxon"] == "Lasius niger")
    assert ln["stufe"] == "sehr_gut" and ln["regionen"][0] == "Bayern" and ln["zeitfenster"] == "17–20 Uhr"
    assert by["region"] == "Baden-Württemberg" and [e["taxon"] for e in by["chancen"]] == ["Lasius niger"]
    assert by["chancen"][0]["stufe"] == "moeglich"
    assert "fehler" in bad


def test_schwarmflug_steckbrief_and_privacy():
    async def c(bot, db):
        await _swarm_seed(bot, db)
        art = json.loads(await A.run_tool("schwarmflug", {"modus": "steckbrief", "art": "lasius niger"}))
        gat = json.loads(await A.run_tool("schwarmflug", {"modus": "steckbrief", "art": "Lasius"}))
        none = json.loads(await A.run_tool("schwarmflug", {"modus": "steckbrief"}))
        return art, gat, none
    art, gat, none = _db_run(c)
    assert art["meldungen"] == 3 and art["jahre"] == 2 and art["haeufigste_regionen"][0] == "Bayern"
    assert art["hauptflugzeit"] == "Anfang Juli bis Mitte Juli"
    assert art["temperatur_c"] is None and art["uhrzeit"] is None          # Spannen erst ab 4 Meldungen
    assert gat["meldungen"] == 4 and gat["taxon"] == "Lasius"
    assert gat["temperatur_c"] == "23–26" and gat["uhrzeit"] == "17–19 Uhr"
    assert "fehler" in none
    assert "Geheimweg" not in json.dumps(art) and "77" not in json.dumps(art)


def test_schwarmflug_aktuell_only_regions():
    async def c(bot, db):
        await _swarm_seed(bot, db)
        out = json.loads(await A.run_tool("schwarmflug", {"modus": "aktuell", "tage": 2}))
        other = json.loads(await A.run_tool("schwarmflug", {"modus": "aktuell", "region": "Zürich"}))
        return out, other
    out, other = _db_run(c)
    assert out["meldungen"] == 3
    assert out["je_art_und_region"] == [{"taxon": "Messor barbarus", "region": "Bayern", "anzahl": 3,
                                         "zuletzt": _today().isoformat()}]
    dump = json.dumps(out)
    assert "Musterstraße" not in dump and "78" not in dump and "author" not in dump
    assert other["meldungen"] == 0


def test_termine_public_upcoming_only():
    async def c(bot, db):
        await db(bot, "DELETE FROM map_events", commit=True)
        soon = (_dt.now() + _td(days=10)).strftime("%Y-%m-%dT10:00")
        later = (_dt.now() + _td(days=40)).strftime("%Y-%m-%dT10:00")
        past = (_dt.now() - _td(days=40)).strftime("%Y-%m-%dT10:00")
        rows = [("Ameisenbörse Köln", "fair", "de", soon, "approved", "geheim-1"),
                ("Stammtisch Wien", "meetup", "at", later, "approved", "geheim-2"),
                ("Alte Börse", "fair", "de", past, "approved", "geheim-3"),
                ("Noch nicht frei", "fair", "de", soon, "pending", "geheim-4")]
        for t, ty, c_, st, status, by in rows:
            await db(bot, "INSERT INTO map_events (title, type, country, start_at, status, venue, plz, submitted_by) "
                          "VALUES (?,?,?,?,?,'Halle 1','50667',?)", (t, ty, c_, st, status, by), commit=True)
        all_ = json.loads(await A.run_tool("termine", {}))
        at = json.loads(await A.run_tool("termine", {"land": "AT"}))
        one = json.loads(await A.run_tool("termine", {"anzahl": 1}))
        await db(bot, "DELETE FROM map_events", commit=True)
        return all_, at, one
    all_, at, one = _db_run(c)
    assert [e["titel"] for e in all_["termine"]] == ["Ameisenbörse Köln", "Stammtisch Wien"]
    assert all_["termine"][0]["ort"] == "50667 Halle 1" and "geheim" not in json.dumps(all_)
    assert [e["titel"] for e in at["termine"]] == ["Stammtisch Wien"]
    assert len(one["termine"]) == 1 and one["weitere"] == 1


def test_old_tool_names_still_work(monkeypatch):
    monkeypatch.setattr(D, "loaded_reviews", lambda: {})
    monkeypatch.setattr(D, "find_shop", lambda q, reviews=None: {"name": "X", "domain": "x.de"})

    async def no_codes(bot, dom):
        return []
    monkeypatch.setattr(D, "active_codes", no_codes)
    assert json.loads(asyncio.run(A.run_tool("rabattcodes", {"shop": "X"}))) == {"shop": "X", "codes": []}
