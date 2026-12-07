# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Datenqualität bei Ausfällen:
  • Grabber: Shop nicht abrufbar → letzter Stand bleibt; zu viele Ausfälle → Datei unverändert;
    Varianten-Ausfall → Varianten des letzten Laufs, kein Preis-Tracking
  • Geodaten: ein Land fehlt → vollständige alte Datei bleibt
Kein Netzwerk: alle Abrufe sind ersetzt.
"""
import io
import json
import zipfile

import pytest


@pytest.fixture()
def grab(tmp_path, monkeypatch):
    import grabber as G
    out = tmp_path / "shops_data.json"
    monkeypatch.setattr(G, "OUTPUT_FILE", out)
    monkeypatch.setattr(G, "API_KEY", "x")
    tracked = []
    monkeypatch.setattr(G, "_track_prices", lambda shop_map: tracked.append(1) or (0, 0, 0, 0, 0))
    monkeypatch.setattr(G, "PRICE_HISTORY_DB", tmp_path / "ph.db")
    state = {"down": set(), "variants": True}

    def fetch(url):
        if url == G.SHOPS_URL:
            return [{"id": i, "name": f"Shop{i}", "country": "de"} for i in (1, 2, 3)]
        if url == G.VARIANTS_URL:
            if not state["variants"]:
                raise RuntimeError("Varianten down")
            return [{"id": 900 + i, "product_id": 100 + i, "title": "Königin", "price": "20",
                     "in_stock": True, "is_active": True} for i in (1, 2, 3)]
        sid = int(url.split("shop_id=")[1].split("&")[0])
        if sid in state["down"]:
            raise RuntimeError("Shop down")
        return [{"id": 100 + sid, "species_name": "Lasius niger", "min_price": 20, "max_price": 20,
                 "in_stock": True, "is_active": True}]
    monkeypatch.setattr(G, "_fetch_json", fetch)
    return G, out, state, tracked


def _load(out):
    return json.loads(out.read_text(encoding="utf-8"))


def test_failed_shop_keeps_last_products(grab):
    G, out, state, tracked = grab
    G.main()
    state["down"] = {2}
    G.main()
    d = _load(out)
    assert [p["id"] for p in d["2"]["products"]] == [102]                    # letzter Stand
    assert d["_meta"]["failed_shops"] == ["2"] and d["_meta"]["product_count"] == 3


def test_too_many_failures_keep_file(grab):
    G, out, state, tracked = grab
    G.main()
    before = out.read_text(encoding="utf-8")
    state["down"] = {1, 2}
    with pytest.raises(SystemExit):
        G.main()
    assert out.read_text(encoding="utf-8") == before


def test_variant_outage_reuses_last_and_skips_tracking(grab):
    G, out, state, tracked = grab
    G.main()
    assert len(tracked) == 1
    state["variants"] = False
    G.main()
    d = _load(out)
    assert d["_meta"]["variants_failed"] is True
    assert [v["id"] for v in d["1"]["products"][0]["variants"]] == [901]      # nicht „alle entfallen“
    assert len(tracked) == 1                                                  # Preis-Tracking ausgelassen


# ── Geodaten ─────────────────────────────────────────────────────────────────

def _zip(cc, plz):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{cc}.txt", f"{cc}\t{plz}\tOrt\tLand\tR1\t\t\t\t\t50.0\t8.0\n")
    return buf.getvalue()


class _Resp:
    def __init__(self, data):
        self.data = data

    def read(self):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_plz_partial_keeps_complete_file(tmp_path, monkeypatch):
    from utils import map_geodata as M
    monkeypatch.setattr(M, "DATA_DIR", str(tmp_path))
    down = set()

    def urlopen(req, timeout=None):
        url = req.full_url
        cc = url.rsplit("/", 1)[1].split(".")[0]
        if cc in down:
            raise OSError("geonames down")
        return _Resp(_zip(cc, {"DE": "10115", "AT": "1010", "CH": "8001", "LI": "9490"}[cc]))
    monkeypatch.setattr(M, "urlopen", urlopen)
    assert M._build_plz(True).startswith("✓")
    dest = tmp_path / "plz_dach.csv"
    full = dest.read_text(encoding="utf-8")
    assert "1010" in full
    down.add("AT")
    msg = M._build_plz(True)
    assert msg.startswith("✗") and "alte Datei bleibt" in msg
    assert dest.read_text(encoding="utf-8") == full                           # AT nicht verloren


def test_plz_first_partial_build_marked_stale(tmp_path, monkeypatch):
    from utils import map_geodata as M
    monkeypatch.setattr(M, "DATA_DIR", str(tmp_path))

    def urlopen(req, timeout=None):
        cc = req.full_url.rsplit("/", 1)[1].split(".")[0]
        if cc == "AT":
            raise OSError("down")
        return _Resp(_zip(cc, "12345"))
    monkeypatch.setattr(M, "urlopen", urlopen)
    assert "⚠" in M._build_plz(False)
    assert (tmp_path / "plz_dach.csv").stat().st_mtime == 0                  # nächster Lauf baut neu
    assert not M._build_plz(False).startswith("=")


def test_geodata_refresh_retries_after_errors(monkeypatch):
    import asyncio
    import cogs.map_tasks as MT
    from utils import geo, map_geodata
    calls = []
    results = [["✓ leaflet.js", "✗ plz_dach.csv: unvollständig (AT: down), alte Datei bleibt"], ["✓ alles"]]
    monkeypatch.setattr(map_geodata, "refresh", lambda: calls.append(1) or results[len(calls) - 1])
    monkeypatch.setattr(geo, "load", lambda: None)
    monkeypatch.setattr(MT, "_GEODATA_RETRY_S", 0)
    cog = MT.MapTasksCog.__new__(MT.MapTasksCog)

    async def go():
        await cog.geodata_refresh.coro(cog)
        await cog._geodata_retry
    asyncio.run(go())
    assert len(calls) == 2                                                    # einmal erneut versucht
