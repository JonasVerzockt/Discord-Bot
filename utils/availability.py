# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Jonas Beier
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.

"""
utils/availability.py - AntCheck-Verfügbarkeitspruefung.

Liest shops_data.json (erzeugt von grabber.py) und prüft ob eine Art/Gattung
verfügbar ist. Produkte sind direkt in shops_data.json eingebettet.
"""
import os
import re
import html
import json
import logging
import threading
from config import SHOPS_DATA_FILE


_HTML_TAG_RE = re.compile(r"<[^>]+>")


def strip_html(text) -> str:
    """Entfernt HTML-Tags, dekodiert Entities und normalisiert Whitespace –
    schützt Anzeigenamen/Beschreibungen aus Shop-Daten vor rohem HTML."""
    if not text:
        return ""
    cleaned = _HTML_TAG_RE.sub(" ", str(text))
    cleaned = html.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()

logger = logging.getLogger(__name__)


def normalize_species_name(name: str) -> str:
    """Normalisiert Artnamen (nur eigenständige cf./sp./aff. entfernen, Leerzeichen
    reduzieren). Wichtig: nur als GANZES Token entfernen – sonst würde „affiche"
    (FR Merch) zu „iche" oder das echte Epitheton „affinis" zu „inis" verstümmelt."""
    name = re.sub(r"(?<!\w)(cf|sp|aff)\.?(?!\w)", " ", name, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", name).strip().lower()


# ── Merch-Erkennung ───────────────────────────────────────────────────────────
# Reale Shop-Angebote für LEBENDE Ameisen haben oft „unsaubere" species-Felder:
#   • Zusatz in Klammern:      „Odontomachus cf. monticola (Schnappkiefer)"
#   • Präfixe/Beschreibungen:  „Ant colony odontomachus monticola"
#   • cf./sp./aff.:            „Odontomachus cf. monticola"
# Ein rein struktureller Filter (exakter Match / Wortzahl-Cap) verwirft solche
# legitimen Angebote fälschlich. Merch dagegen (Sticker, Präparate, Poster …)
# unterscheidet sich zuverlässig durch charakteristische Nomen – daher ein
# gezielter Negativ-Filter NUR gegen Merch, statt echte Artnamen strukturell zu
# erraten. Neue Merch-Begriffe können hier einfach ergänzt werden.
#
# Mehrsprachig (DE/EN + PL/FR, da die Shops international sind – ANTSHOP AT,
# ANTSTORE, AntOnTop/PL, Esprit Fourmis/FR, AntAntics/UK, My Home Nature/HK …)
# und zusammengeführt mit der ursprünglichen Liste aus v1.0.1 (u.a. „set",
# „geschenk"). Neue Begriffe/Sprachen einfach ergänzen.
_MERCH_TOKENS = frozenset({
    # ── Aufkleber / Papier / Druck ──────────────────────────────
    "sticker", "stickers", "stickerbogen", "aufkleber", "aufkleberbogen",
    "poster", "postkarte", "postkarten", "postcard", "lesezeichen",
    "leinwand", "kunstdruck", "druck", "print", "malbuch", "sammelkarte",
    "sammelkarten", "kalender", "calendar",
    "naklejka", "naklejki", "nalepka", "plakat", "pocztówka", "zakładka",   # PL
    "autocollant", "autocollants", "affiche", "calendrier", "marque-page",  # FR
    # ── Präparate / Deko / Sammler ──────────────────────────────
    "präparat", "praeparat", "präparate", "praeparate", "präpariert",
    "preparat", "préparation", "metamorphose",
    "figur", "figuren", "figurine", "figurka", "modell", "model", "modèle",
    "puzzle", "magnet", "magnes", "aimant",
    "plüsch", "plush", "peluche", "stofftier",
    # ── Kleidung / Tassen / Zubehör-Merch ───────────────────────
    "tasse", "becher", "kaffeebecher", "mug", "kubek",
    "shirt", "tshirt", "t-shirt", "koszulka", "chemise",
    "hoodie", "pullover", "sweater", "sweat", "bluza",
    "mousepad", "mauspad",
    "schlüsselanhänger", "keychain", "keyring", "anhänger", "breloczek",
    "brelok", "porte-clés", "porte-cles",
    "pin", "button", "anstecker", "badge", "przypinka",
    "patch", "naszywka", "écusson", "plakietka",
    "gadget", "gadżet",
    # ── Bücher / Gutscheine ─────────────────────────────────────
    "buch", "book", "büchlein", "heft", "książka", "livre",
    "gutschein", "geschenkgutschein", "geschenk", "voucher",
    # ── Sets / Kits (Zubehör statt lebende Kolonie) ─────────────
    "set", "zestaw", "kit", "coffret",
    # ── Niederländisch (NL) – Antmerchant, Esthetic Ants, … ─────
    "mok", "beker", "trui", "boek", "puzzel", "magneet", "sleutelhanger",
    "ansichtkaart", "knuffel", "speld", "cadeaubon", "cadeau", "preparaat",
    "figuur", "figuurtje", "muismat", "poster",
    # ── Spanisch (ES) – Ant Dimension, Antderground, … ──────────
    "pegatina", "pegatinas", "adhesivo", "póster", "cartel", "postal",
    "taza", "camiseta", "sudadera", "libro", "calendario", "imán", "iman",
    "llavero", "rompecabezas", "figura", "chapa", "parche", "cupón", "cupon",
    "regalo", "marcapáginas", "marcapaginas", "preparación", "preparacion",
    # ── Ungarisch (HU) – AntSite ────────────────────────────────
    "matrica", "poszter", "bögre", "póló", "polo", "könyv", "naptár",
    "mágnes", "kulcstartó", "kitűző", "kirakó", "ajándék", "képeslap",
})


def is_merch(species: str) -> bool:
    """True, wenn das species/Titel-Feld auf Merch/Präparat statt eine lebende
    Kolonie hindeutet (charakteristisches Nomen aus _MERCH_TOKENS).

    Tokenisiert an allen Nicht-Wort-Zeichen (auch Bindestrich), damit auch
    zusammengesetzte Merch-Begriffe wie „Aufkleber-Set" erkannt werden."""
    toks = re.findall(r"[a-z0-9äöüßà-ÿ]+", normalize_species_name(species or ""))
    return any(w in _MERCH_TOKENS for w in toks)


# „Starke" Merch-Tokens = eindeutige Waren OHNE die mehrdeutigen (set/kit/…), die
# auch in echten Kolonie-Titeln vorkommen können („Starter-Set", „Zucht-Kit").
# Werden zusätzlich auf Titel + Varianten-Titel angewandt (siehe is_merch_product).
_MERCH_AMBIGUOUS = frozenset({"set", "kit", "zestaw", "coffret"})
_MERCH_STRONG = _MERCH_TOKENS - _MERCH_AMBIGUOUS


def _has_token(text: str, tokens: frozenset) -> bool:
    toks = re.findall(r"[a-z0-9äöüßà-ÿ]+", normalize_species_name(text or ""))
    return any(w in tokens for w in toks)


def is_merch_product(product: dict) -> bool:
    """Produktweiter Merch-Filter (für /sells & /offers).

    Grund: Bei manchem Merch (z.B. Postern) trägt das ``species``-Feld nur die reine
    Art (‚Myrmecocystus mexicanus'), das Merch-Wort steht ausschließlich im
    Produkt-/Varianten-Titel (‚Poster – … – 70×50'). Daher:
      • ``species``-Feld gegen das VOLLE Token-Set prüfen (wie bisher, inkl. set/kit),
      • ``title`` + Varianten-Titel zusätzlich gegen die STARKE Teilmenge
        (ohne set/kit …), damit ‚Poster' & Co. greifen, ohne echte ‚Set/Kit'-Kolonien
        fälschlich auszuschließen."""
    if is_merch(product.get("species", "")):
        return True
    titles = [product.get("title", "")]
    titles += [v.get("title", "") for v in (product.get("variants") or [])]
    return _has_token(" ".join(t for t in titles if t), _MERCH_STRONG)


def matches_species_query(field_species: str, query: str) -> bool:
    """Match für /sells – inklusiv für reale Shop-Felder, aber ohne Merch.

    Merch (Sticker/Präparat/…) wird zuerst per is_merch ausgeschlossen. Danach:
      • Gattungssuche (ein Wort): die Gattung kommt als Token im Feld vor
        (deckt „Ant colony Camponotus singularis" ebenso ab wie „Camponotus …").
      • Artsuche (Binomen): der Suchbegriff kommt als zusammenhängende Phrase an
        Wortgrenzen vor – so matchen „Odontomachus monticola" auch in
        „Odontomachus cf. monticola (Schnappkiefer)" und „Ant colony odontomachus
        monticola", nicht aber ein zufälliges Teilwort.
    """
    if is_merch(field_species):
        return False
    nf = normalize_species_name(field_species)
    nq = normalize_species_name(query)
    if not nf or not nq:
        return False
    if " " not in nq:                      # Gattung / einzelnes Wort
        return nq in nf.split() or nf.startswith(nq + " ")
    return f" {nq} " in f" {nf} "          # Binomen als zusammenhängende Phrase


def is_live_ant_species(species: str) -> bool:
    """Für query-lose Kontexte (/offers): True für jedes echte Ameisen-Angebot,
    d.h. ein nicht-leeres species-Feld, das NICHT nach Merch aussieht.

    Bewusst inklusiv – „Ant colony odontomachus monticola" o.Ä. sollen erscheinen;
    nur Merch/Präparate werden herausgefiltert."""
    s = normalize_species_name(species or "")
    if not s:
        return False
    return not is_merch(species)


def format_rating(rating) -> str:
    """Formatiert eine Shopbewertung als 'Stern 4.75' oder 'kein Rating'."""
    try:
        return f"⭐ {float(rating):.2f}"
    except (TypeError, ValueError):
        return "❌"


def available_variants(product: dict) -> list:
    """
    Nur lagernde, aktive Varianten eines Produkts (aus shops_data.json).
    Steht allen Consumern zur Verfuegung (z.B. /sells fuer Einzelpreise).
    Leere Liste, wenn das Produkt (noch) keine Varianten hat.
    """
    return [
        v for v in (product.get("variants") or [])
        if v.get("in_stock") and v.get("is_active")
    ]


def _hard_split_entry(entry: str, max_length: int) -> list[str]:
    """Zerlegt EINEN (evtl. überlangen) Eintrag an Zeilenumbrüchen in Stücke <= max_length.
    Notfalls wird eine einzelne, zu lange Zeile hart geschnitten – so ist NIE ein Stück
    länger als max_length (verhindert Discord-HTTP-400 'content > 2000')."""
    if len(entry) <= max_length:
        return [entry]
    pieces, cur = [], ""
    for line in entry.split("\n"):
        while len(line) > max_length:
            if cur:
                pieces.append(cur.rstrip("\n")); cur = ""
            pieces.append(line[:max_length]); line = line[max_length:]
        if cur and len(cur) + len(line) + 1 > max_length:
            pieces.append(cur.rstrip("\n")); cur = ""
        cur += line + "\n"
    if cur.strip():
        pieces.append(cur.rstrip("\n"))
    return pieces


def split_availability_messages(entries: list[str], max_length: int = 2000) -> list[str]:
    """Teilt eine Liste von Availability-Einträgen in Discord-taugliche Chunks (jeder <= max_length)."""
    return split_availability_messages_mapped(entries, max_length)[0]


def split_availability_messages_mapped(entries: list[str], max_length: int = 2000) -> tuple[list[str], list[int]]:
    """Wie split_availability_messages, zusätzlich je Eintrag der Index des Chunks, in dem er
    ENDET (ein Eintrag ist erst zugestellt, wenn alle Chunks bis dahin gesendet sind)."""
    chunks, current, current_len, last = [], [], 0, []
    for entry in entries:
        for part in _hard_split_entry(entry, max_length):
            part_len = len(part) + 2
            if current and current_len + part_len > max_length:
                chunks.append("\n\n".join(current))
                current, current_len = [], 0
            current.append(part)
            current_len += part_len
        last.append(len(chunks))
    if current:
        chunks.append("\n\n".join(current))
    return chunks, last


# Cache: shops_data.json wird nur bei geänderter Datei (mtime+Größe) neu geparst.
# Die gecachte Struktur wird NICHT mutiert – Aufrufer, die Felder ergänzen
# (load_shop_data), kopieren die Shop-Dicts vorher flach.
_shops_cache_lock = threading.Lock()
_shops_cache: dict = {"key": None, "data": None}


def ensure_url_scheme(url: str) -> str:
    """Ergänzt fehlendes http(s):// (z.B. 'antstore.net' → 'https://antstore.net'),
    damit Discord die URL als klickbaren Link erkennt. Leer → ''."""
    u = (url or "").strip()
    if not u:
        return ""
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    return u


def _load_shops_json() -> dict:
    """Lädt shops_data.json (gecacht per mtime+Größe) und gibt {shop_id: shop_dict}
    zurück (ohne _meta). Rückgabe ist der geteilte Cache – nicht mutieren!"""
    try:
        st = os.stat(SHOPS_DATA_FILE)
        key = (st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        logger.error(f"❌ shops_data.json nicht gefunden: {SHOPS_DATA_FILE}")
        return {}
    except OSError as e:
        logger.error(f"❌ Fehler beim Zugriff auf shops_data.json: {e}")
        return {}

    with _shops_cache_lock:
        if _shops_cache["data"] is not None and _shops_cache["key"] == key:
            return _shops_cache["data"]
        try:
            with open(SHOPS_DATA_FILE, encoding="utf-8") as f:
                raw = json.load(f)
        except Exception as e:
            # z. B. halb geschriebene Datei – letzten guten Stand weiter nutzen
            logger.error(f"❌ Fehler beim Laden von shops_data.json: {e}"
                         + (" – nutze letzten Stand" if _shops_cache["data"] else ""))
            return _shops_cache["data"] or {}

        if isinstance(raw, dict):
            result = {k: v for k, v in raw.items() if k != "_meta" and isinstance(v, dict)}
        else:
            result = {}
            for shop in raw:
                if isinstance(shop, dict) and "id" in shop:
                    result[str(shop["id"])] = shop

        if not result:
            # Leere Datei ist ein Fehler (Grabber-Lauf kaputt), kein „es gibt keine Shops“
            logger.error("❌ shops_data.json enthält keine Shops (%d Bytes)"
                         + (" – nutze letzten Stand" if _shops_cache["data"] else ""), st.st_size)
            return _shops_cache["data"] or {}

        _shops_cache["key"] = key
        _shops_cache["data"] = result
        logger.debug("🗂️ shops_data.json neu geparst (%d Shops)", len(result))
        return result


async def load_shop_data(bot) -> dict:
    """
    Lädt shops_data.json und ergaenzt Bewertungen aus der DB.
    Gibt {shop_id_str: shop_dict} zurück.
    """
    from utils.db import execute_db

    cached = await bot.loop.run_in_executor(None, _load_shops_json)
    if not cached:
        return {}
    # Flache Kopie je Shop, damit der Rating/URL-Merge den Cache nicht verändert
    # (verschachtelte Listen wie "products" werden nur gelesen, bleiben geteilt).
    shops = {sid: dict(shop) for sid, shop in cached.items()}

    rows = await execute_db(bot, "SELECT id, average_rating, url_override FROM shops", fetch=True)
    for r in rows:
        sid = str(r["id"])
        if sid not in shops:
            continue
        if r["average_rating"] is not None:
            shops[sid]["average_rating"] = r["average_rating"]
        if r["url_override"]:
            shops[sid]["url"] = r["url_override"]

    return shops


async def expand_regions(bot, regions: list[str]) -> list[str]:
    """Ersetzt 'eu' durch alle EU-Ländercodes aus der DB."""
    from utils.db import execute_db

    regions = [r.strip().lower() for r in regions]
    if "eu" not in regions:
        return regions

    rows = await execute_db(bot, "SELECT code FROM eu_countries", fetch=True)
    eu_codes = [r["code"].lower() for r in rows]
    regions = [r for r in regions if r != "eu"] + eu_codes
    return list(set(regions))


def _search_terms(search_term: str) -> set[str]:
    """Normalisierte Suchbegriffe inkl. AntCat-kanonisierter Form (Synonym→akzeptiert),
    damit auch der aktuelle Name greift, wenn der User/DB-Eintrag einen anderen hat."""
    terms = {normalize_species_name(search_term)}
    try:
        from utils import species_catalog          # lazy: vermeidet Zirkularimport
        canon = species_catalog.canonical(search_term)
        if canon:
            terms.add(normalize_species_name(canon))
    except Exception:
        pass
    return {t for t in terms if t}


def _product_names(product: dict) -> list[str]:
    """Normalisierte Namen eines Produkts: Rohfeld + (falls vorhanden) canonical_species."""
    names = [normalize_species_name(product.get("species", ""))]
    cs = (product.get("canonical_species") or "").strip()
    if cs:
        names.append(normalize_species_name(cs))
    return [n for n in names if n]


async def species_exists(bot, search_term: str) -> bool:
    """Prüft ob eine Art/Gattung in shops_data.json vorkommt (Roh- oder canonical-Name)."""
    shops = await bot.loop.run_in_executor(None, _load_shops_json)
    terms = _search_terms(search_term)
    is_genus = " " not in normalize_species_name(search_term).strip()

    for shop in shops.values():
        for product in shop.get("products", []):
            if is_merch_product(product):   # Merch/Präparate (auch Poster o.Ä. im Titel) ignorieren
                continue
            for title in _product_names(product):
                if is_genus:
                    if any(title.startswith(t + " ") for t in terms):
                        return True
                elif title in terms:
                    return True
    return False


async def check_availability_for_species(
    bot,
    species_or_genus: str,
    regions: list[str],
    user_id: str | None = None,
    ch_mode: bool = False,
    ch_shops: set | None = None,
    excluded_species_list: set | None = None,
    require_stock: bool = True,
) -> list[dict]:
    """
    Prüft Verfügbarkeit einer Art/Gattung in den gegebenen Regionen.

    require_stock=True (Default): nur lagernde, aktive Produkte.
    require_stock=False: ALLE passenden Produkte (auch ausverkauft/inaktiv) – für
    art-genaues Seen-Pruning nötig. Jedes dict enthält 'in_stock'/'is_active'.

    Returns:
        Liste von Produkten (dicts mit species, shop_name, in_stock, is_active, …)
    """
    from utils.db import execute_db

    if excluded_species_list is None:
        excluded_species_list = set()

    blacklisted = set()
    if user_id is not None:
        rows = await execute_db(
            bot,
            "SELECT shop_id FROM user_shop_blacklist WHERE user_id=?",
            (user_id,),
            fetch=True,
        )
        blacklisted = {str(r["shop_id"]) for r in rows}

    shop_data = await load_shop_data(bot)

    # Suchbegriffe inkl. AntCat-kanonischer Form (Synonym→akzeptiert), damit auch
    # veraltet benannte Shop-Angebote (Rohfeld ODER canonical_species) getroffen werden.
    search_terms = _search_terms(species_or_genus)
    is_genus = " " not in normalize_species_name(species_or_genus).strip()
    region_set = {r.lower() for r in regions}

    results = []
    for shop_id_str, shop_info in shop_data.items():
        if shop_id_str in blacklisted:
            continue

        if ch_mode:
            if shop_id_str not in (ch_shops or set()):   # leere CH-Liste = kein Shop, nicht alle
                continue
        else:
            if shop_info.get("country", "").lower() not in region_set:
                continue

        for product in shop_info.get("products", []):
            species = product.get("species", "").strip()
            if is_merch_product(product):        # Merch/Präparate (auch Poster o.Ä. im Titel) nie als „verfügbar" melden
                continue

            match = False
            for title in _product_names(product):   # Rohfeld + canonical_species
                if is_genus:
                    hit = next((t for t in search_terms if title.startswith(t + " ")), None)
                    if hit:
                        part = title.split()[1] if len(title.split()) > 1 else ""
                        if part not in excluded_species_list:
                            match = True
                            break
                elif title in search_terms:
                    match = True
                    break

            if match:
                p_in_stock  = bool(product.get("in_stock", False))
                p_is_active = bool(product.get("is_active", False))
                # Standard: nur lagerverfügbare, aktive Produkte. Bei require_stock=
                # False werden ALLE Treffer zurückgegeben (fürs art-genaue Pruning).
                if require_stock and not (p_in_stock and p_is_active):
                    logger.debug(
                        f"🔍 Produkt {product.get('id')} ({species}) bei "
                        f"{shop_info.get('name', shop_id_str)}: nicht lagernd/aktiv – übersprungen"
                    )
                    continue

                results.append({
                    "id":           product.get("id"),
                    "species":      species,
                    "shop_name":    shop_info.get("name", ""),
                    "min_price":    product.get("min_price"),
                    "max_price":    product.get("max_price"),
                    "currency_iso": product.get("currency_iso"),
                    "antcheck_url": product.get("antcheck_url"),
                    "shop_url":     shop_info.get("url"),
                    "shop_id":      shop_id_str,
                    "rating":       shop_info.get("average_rating"),
                    "variants":     product.get("variants") or [],
                    "in_stock":     p_in_stock,
                    "is_active":    p_is_active,
                })

    return results
