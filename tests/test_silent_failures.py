# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Stille Fehler (Paket 9) – Fehler dürfen nicht wie „alles gut“ oder „gibt es nicht“ aussehen:
  • iNat-Sammelabfrage mit HTTP 404 → Fehler (nicht „alle Beobachtungen gelöscht“)
  • Jahresrückblick: nicht ermittelbare Werte werden ausgeblendet, nicht als 0 gezeigt
  • shops_data.json leer/kaputt → letzter guter Stand bleibt
  • /run_jobs: Fehler, die eine Schleife nur loggt, werden mitgeschnitten
"""
import asyncio
import json
import logging
import os
from pathlib import Path


class _Resp:
    def __init__(self, status):
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def json(self):
        return {"results": []}


class _Session:
    def __init__(self, status):
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def get(self, *a, **kw):
        return _Resp(self.status)


def test_inat_batch_404_is_an_error(monkeypatch):
    import utils.inat as I
    monkeypatch.setattr(I.aiohttp, "ClientSession", lambda *a, **kw: _Session(404))
    assert asyncio.run(I.fetch_observations([1, 2, 3])) is None          # nicht {} = „alle gelöscht“
    assert asyncio.run(I._get("/users/5", {}, not_found_ok=True)) == {"results": []}


def test_year_review_hides_unknown_values():
    from cogs.year_review import community_embed
    d = {"year": 2026, "reviews": {"count": None, "avg": None, "most": [], "best": []},
         "new_species": None, "new_shops": None, "drops": [], "fastest": None, "codes": 4,
         "keepers": None, "events": 2, "achievements": None, "commands": None, "notifications": 7,
         "inat": None, "swarm": {"n": 0}}
    e = community_embed(d, "de")
    text = "\n".join(f"{f.name}\n{f.value}" for f in e.fields)
    assert "None" not in text
    names = [f.name for f in e.fields]
    assert len(names) == 3                       # Markt (Codes) + Community + persönlicher Hinweis
    assert "4" in text and "7" in text


def test_year_review_mask_unknown():
    from utils import year_review as YR
    assert YR.mask(None) == "–" and YR.mask(2) == "< 3" and YR.mask(1200) == "1.200"


def test_empty_or_broken_shop_file_keeps_last_state():
    from utils import availability as A
    f = Path(os.environ["SHOPS_DATA_FILE"])
    original = f.read_text(encoding="utf-8")
    try:
        f.write_text(json.dumps({"_meta": {}, "1": {"id": 1, "name": "ShopDE", "products": []}}),
                     encoding="utf-8")
        good = A._load_shops_json()
        assert list(good) == ["1"]
        f.write_text(json.dumps({"_meta": {}}), encoding="utf-8")          # leer
        assert list(A._load_shops_json()) == ["1"]
        f.write_text('{"_meta": {}, "1": {', encoding="utf-8")             # halb geschrieben
        assert list(A._load_shops_json()) == ["1"]
    finally:
        f.write_text(original, encoding="utf-8")
        A._shops_cache.update(key=None, data=None)


def test_run_jobs_error_capture():
    from cogs.admin import _ErrorCapture
    cap = _ErrorCapture()
    root = logging.getLogger()
    root.addHandler(cap)
    try:
        logging.getLogger("x").warning("nur Warnung")
        logging.getLogger("x").error("❌ Schleife kaputt")
    finally:
        root.removeHandler(cap)
    assert cap.errors == ["❌ Schleife kaputt"]
