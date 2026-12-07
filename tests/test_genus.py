# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Gattungsname statt Art (z. B. „/art acanthomyrmex“):
  • Übersicht der angebotenen Arten der Gattung + Angebote ohne genaue Art („sp.“)
  • Gattung bekannt, aber nirgends angeboten → eigene, richtige Meldung
  • kein Gattungsname → wie bisher (None)
  • /art und das KI-Werkzeug art nutzen die Übersicht
"""
import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

import board_snapshot as BS
from utils import directory as D


def _p(pid, species, canonical=None, stock=True, price=50):
    return {"id": pid, "species": species, "canonical_species": canonical, "title": species,
            "min_price": price, "max_price": price, "currency_iso": "EUR", "in_stock": stock,
            "is_active": True, "antcheck_url": f"https://antcheck.example/{pid}", "variants": []}


SHOPS = {"_meta": {"fetched_at": "2026-12-03T08:00:00+00:00"},
         "1": {"id": 1, "name": "Antomas", "country": "es", "url": "https://antomas.example", "products": [
             _p(1, "Acanthomyrmex sp - Hormiga Cabezona"),
             _p(2, "Lasius niger", "Lasius niger")]},
         "2": {"id": 2, "name": "My Home Nature", "country": "hk", "url": "https://mhn.example", "products": [
             _p(3, "Ant colony Acanthomyrmex glabfemoralis", "Acanthomyrmex glabfemoralis"),
             _p(4, "Acanthomyrmex mizunoi", "Acanthomyrmex mizunoi", stock=False)]},
         "3": {"id": 3, "name": "ShopDE", "country": "de", "url": "https://de.example", "products": [
             _p(5, "Acanthomyrmex glabfemoralis", "Acanthomyrmex glabfemoralis")]}}


@pytest.fixture()
def shops(monkeypatch):
    f = Path(os.environ["SHOPS_DATA_FILE"])
    orig = f.read_text(encoding="utf-8")
    f.write_text(json.dumps(SHOPS), encoding="utf-8")
    D._cache.update(at=0.0, data=None)
    from utils import species_catalog
    known = {"acanthomyrmex": "Acanthomyrmex", "lasius": "Lasius", "messor": "Messor"}
    monkeypatch.setattr(species_catalog, "resolve_genus", lambda raw: known.get((raw or "").lower()))
    yield
    f.write_text(orig, encoding="utf-8")
    D._cache.update(at=0.0, data=None)


def test_overview_lists_species_and_unspecific(shops):
    ov = D.genus_overview("acanthomyrmex")
    assert ov["genus"] == "Acanthomyrmex" and ov["known"]
    assert [(x["name"], x["shops"], x["instock"]) for x in ov["species"]] == [
        ("Acanthomyrmex glabfemoralis", 2, 2), ("Acanthomyrmex mizunoi", 1, 0)]
    assert [o["shop"] for o in ov["unspecific"]] == ["Antomas"]
    assert D.genus_overview("Acanthomyrmex") is not None                     # Groß/klein egal


def test_known_genus_without_offers_and_non_genus(shops):
    ov = D.genus_overview("Messor")
    assert ov == {"genus": "Messor", "species": [], "unspecific": [], "known": True}
    assert D.genus_overview("Xyzzy") is None
    assert D.genus_overview("Lasius niger") is None                          # zwei Wörter = Art
    assert D.genus_overview("") is None


def test_unknown_catalog_but_offered(shops, monkeypatch):
    from utils import species_catalog
    monkeypatch.setattr(species_catalog, "resolve_genus", lambda raw: None)   # Artenliste fehlt
    ov = D.genus_overview("acanthomyrmex")
    assert ov and not ov["known"] and len(ov["species"]) == 2


def test_genus_reply_texts(shops):
    from cogs.directory import _genus_reply
    out = _genus_reply(D.genus_overview("acanthomyrmex"), "de")
    e = out["embed"]
    assert e.title == "🐜 Gattung Acanthomyrmex"
    assert "**2** Arten" in e.description and "**1** lagernd" in e.description and "**1** Angebote" in e.description
    body = "\n".join(f.value for f in e.fields)
    assert "Acanthomyrmex glabfemoralis" in body and "2 Shops, 2 lagernd" in body and "/sells Acanthomyrmex" in body
    none = _genus_reply(D.genus_overview("messor"), "en")
    assert "content" in none and "genus **Messor**" in none["content"] and "not offered" in none["content"]


class _Ctx:
    def __init__(self):
        self.author = SimpleNamespace(id=1)
        self.guild_id = None
        self.guild = None
        self.channel = SimpleNamespace(id=1)
        self.sent = []
        self.followup = SimpleNamespace(send=self._send)

    async def defer(self):
        pass

    async def _send(self, content=None, embed=None, **kw):
        self.sent.append(embed.title if embed else content)


def test_art_command_uses_genus_overview(shops):
    from cogs.directory import DirectoryCog

    async def go():
        from utils.db import init_db
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        cog = DirectoryCog.__new__(DirectoryCog)
        cog.bot = bot
        ctx = _Ctx()
        await cog.art.callback(cog, ctx, "acanthomyrmex")
        await cog.art.callback(cog, ctx, "messor")
        return ctx.sent
    sent = asyncio.run(go())
    assert sent[0] == "🐜 Genus Acanthomyrmex"                                # Standardsprache en
    assert "genus **Messor**" in sent[1] and "no species" not in sent[1].lower()


def test_ai_tool_art_genus(shops):
    from utils import ai_tools as A
    out = json.loads(asyncio.run(A.run_tool("art", {"art": "Acanthomyrmex"})))
    assert out["gattung"] == "Acanthomyrmex" and out["arten_im_angebot"] == 2
    assert out["arten"][0]["art"] == "Acanthomyrmex glabfemoralis"
    assert out["angebote_ohne_genaue_art"][0]["shop"] == "Antomas"
    art = json.loads(asyncio.run(A.run_tool("art", {"art": "Acanthomyrmex glabfemoralis"})))
    assert art["art"] == "Acanthomyrmex glabfemoralis" and "gattung" not in art   # Art bleibt Art


# ── Echter Fall: Angebote OHNE canonical_species (Art fehlt in der Artenliste) ─

UNLISTED = {"_meta": {"fetched_at": "2026-12-03T08:00:00+00:00"},
            "1": {"id": 1, "name": "Antomas", "country": "es", "url": "https://antomas.example", "products": [
                _p(1, "Acanthomyrmex sp - Hormiga Cabezona"), _p(2, "acanthomyrmex sp")]},
            "2": {"id": 2, "name": "My Home Nature", "country": "hk", "url": "https://mhn.example", "products": [
                _p(3, "Ant colony Acanthomyrmex glabfemoralis"), _p(4, "Acanthomyrmex mizunoi", stock=False)]},
            "3": {"id": 3, "name": "ShopDE", "country": "de", "url": "https://de.example", "products": [
                _p(5, "Acanthomyrmex glabfemoralis"), _p(6, "Lasius niger", "Lasius niger")]}}


@pytest.fixture()
def unlisted(shops):
    f = Path(os.environ["SHOPS_DATA_FILE"])
    f.write_text(json.dumps(UNLISTED), encoding="utf-8")
    D._cache.update(at=0.0, data=None)
    yield


def test_overview_reads_species_from_shop_names(unlisted):
    ov = D.genus_overview("Acanthomyrmex")
    assert [(x["name"], x["shops"], x["instock"]) for x in ov["species"]] == [
        ("Acanthomyrmex glabfemoralis", 2, 2), ("Acanthomyrmex mizunoi", 1, 0)]
    assert sorted(o["pid"] for o in ov["unspecific"]) == [1, 2]            # nur die echten „sp“


def test_genus_with_sp_suffix(unlisted):
    for q in ("acanthomyrmex sp.", "Acanthomyrmex sp", "Acanthomyrmex spp."):
        ov = D.genus_overview(q)
        assert ov and ov["genus"] == "Acanthomyrmex" and len(ov["species"]) == 2, q
    assert D.genus_overview("Acanthomyrmex glabfemoralis") is None          # echte Art bleibt Art


def test_art_finds_species_missing_from_catalog(unlisted):
    sp = D.find_species("acanthomyrmex glabfemoralis")
    assert sp and sp["name"] == "Acanthomyrmex glabfemoralis" and sp["unlisted"]
    assert sp["shops"] == ["de.example", "mhn.example"] and len(sp["offers"]) == 2
    assert D.find_species("Acanthomyrmex sp") is None
    assert D.find_species("Acanthomyrmex gibtsnicht") is None
    assert D.find_species("Lasius niger")["name"] == "Lasius niger"          # Index unverändert


def test_raw_binomial():
    assert D._raw_binomial("Ant colony Acanthomyrmex glabfemoralis", "acanthomyrmex") == ("Acanthomyrmex", "glabfemoralis")
    assert D._raw_binomial("Acanthomyrmex sp - Hormiga", "Acanthomyrmex") == ("Acanthomyrmex", "sp.")
    assert D._raw_binomial("ACANTHOMYRMEX Queen", "acanthomyrmex") == ("Acanthomyrmex", "sp.")
    assert D._raw_binomial("Lasius niger", "acanthomyrmex") is None


@pytest.mark.parametrize("title,genus,want", [
    ("Messor colony 5 workers", "messor", ("Messor", "sp.")),          # keine Schein-Art „colony“
    ("Camponotus 5 queens", "camponotus", ("Camponotus", "sp.")),
    ("Lasius starter set", "lasius", ("Lasius", "sp.")),
    ("Messor Kolonie mit Brut", "messor", ("Messor", "sp.")),
    ("Lasius niger Kolonie", "lasius", ("Lasius", "niger")),
    ("Messor structor mit Brut", "messor", ("Messor", "structor")),
])
def test_raw_binomial_ignores_trade_words(title, genus, want):
    assert D._raw_binomial(title, genus) == want


def test_art_command_for_unlisted_species(unlisted):
    from cogs.directory import DirectoryCog

    async def go():
        from utils.db import init_db
        bot = BS.FakeBot(asyncio.get_running_loop())
        await init_db(bot)
        cog = DirectoryCog.__new__(DirectoryCog)
        cog.bot = bot
        ctx = _Ctx()
        await cog.art.callback(cog, ctx, "acanthomyrmex glabfemoralis")
        await cog.art.callback(cog, ctx, "acanthomyrmex sp.")
        return ctx.sent
    sent = asyncio.run(go())
    assert sent == ["🐜 Acanthomyrmex glabfemoralis", "🐜 Genus Acanthomyrmex"]
