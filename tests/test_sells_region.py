"""/sells mit Regionsfilter: leere Ergebnisse nennen die Region und prüfen gegen,
ob es ohne Filter lagernde Angebote gibt (5.4.0)."""
import asyncio

import pytest

from cogs import sells as S


def _shop(name, country, in_stock, price=12.0):
    return {
        "name": name, "country": country, "url": "", "average_rating": None,
        "products": [{
            "id": f"{name}-1", "species": "Camponotus nicobarensis", "title": "Kolonie",
            "in_stock": in_stock, "is_active": True, "min_price": price, "max_price": price,
            "currency_iso": "EUR", "variants": [],
        }],
    }


class _Ctx:
    author = type("A", (), {"id": 1})()
    guild = None          # DM: kein Kanal-Check in allowed_channel
    guild_id = None
    channel_id = None
    bot = None

    def __init__(self):
        self.sent = []
        self.followup = self

    async def defer(self):
        pass

    async def respond(self, *a, **k):
        self.sent.append(a[0] if a else k)

    async def send(self, content=None, **k):
        self.sent.append(content if content is not None else k.get("embed").description)


@pytest.fixture
def run(monkeypatch):
    def _run(shops, species="Camponotus nicobarensis", country=None):
        async def _lang(*a, **k):
            return "de"

        async def _noop(*a, **k):
            return None

        async def _shops(*a, **k):
            return shops

        async def _expand(bot, regions):
            return [r.lower() for r in regions]

        monkeypatch.setattr(S, "get_user_lang", _lang)
        monkeypatch.setattr(S, "ensure_rates", _noop)
        monkeypatch.setattr(S, "load_shop_data", _shops)
        monkeypatch.setattr(S, "expand_regions", _expand)
        monkeypatch.setattr(S.species_catalog, "validation_message", lambda *a, **k: None)
        monkeypatch.setattr(S.species_catalog, "check", lambda *a, **k: None)
        from utils import price_signal
        monkeypatch.setattr(price_signal, "signals", lambda pids: {})
        monkeypatch.setattr(S, "get_shop_warnings", lambda *a, **k: [])
        ctx = _Ctx()
        cog = S.SellsCog(bot=None)
        asyncio.run(S.SellsCog.sells.callback(cog, ctx, species, country, False))
        return ctx.sent

    return _run


def test_no_stock_in_region_names_region_and_counts_elsewhere(run):
    out = run({"a": _shop("CH-Shop", "ch", False), "b": _shop("DE-Shop", "de", True)},
              country="ch")
    assert len(out) == 1
    msg = out[0]
    assert "in der Region 🇨🇭" in msg and "(CH)" in msg
    assert "Ohne Regionsfilter gibt es 1 lagerndes Angebot: 🇩🇪" in msg


def test_species_only_outside_region_names_region(run):
    out = run({"b": _shop("DE-Shop", "de", True), "c": _shop("AT-Shop", "at", True)},
              country="ch")
    msg = out[0]
    assert msg.startswith("❌ In der Region 🇨🇭")
    assert "2 lagernde Angebote: 🇦🇹 🇩🇪" in msg


def test_nothing_anywhere_says_so(run):
    out = run({"a": _shop("CH-Shop", "ch", False), "b": _shop("DE-Shop", "de", False)},
              country="ch")
    assert "Auch ohne Regionsfilter ist aktuell nichts lagernd." in out[0]


def test_priceless_offers_elsewhere_do_not_count(run):
    out = run({"a": _shop("CH-Shop", "ch", False), "b": _shop("DE-Shop", "de", True, price=0)},
              country="ch")
    assert "Auch ohne Regionsfilter" in out[0]


def test_eu_region_label(run):
    out = run({"a": _shop("CH-Shop", "ch", True)}, country="eu")
    assert "Region EU keine" in out[0] and "1 lagerndes Angebot: 🇨🇭" in out[0]


def test_without_region_text_unchanged(run):
    out = run({"b": _shop("DE-Shop", "de", False)})
    assert out == ["🔍 Für „Camponotus nicobarensis“ wurden Arten gefunden, "
                   "aber aktuell sind keine Angebote lagernd."]
