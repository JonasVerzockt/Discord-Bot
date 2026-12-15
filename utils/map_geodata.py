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
utils/map_geodata.py – Besorgt ALLE für die Halter-Karte nötigen Geodaten,
vollautomatisch und ohne externe Tools (kein ogr2ogr, keine amtlichen ZIPs).

Quellen (alle offen lizenziert, stabile Direkt-URLs):
  • Leaflet (BSD-2)                     -> data/static_gen/leaflet.js|css  (Kartenbibliothek)
  • Leaflet.markercluster (MIT)         -> data/static_gen/leaflet.markercluster.js + MarkerCluster*.css
  • geoBoundaries ADM1 (Lizenz je Land, s. BOUNDARY_CREDITS) -> data/static_gen/*_bundeslaender/kantone.geojson
  • GeoNames PLZ-Dumps (CC BY 4.0)      -> data/plz_dach.csv (PLZ+Ort+Region+Koordinaten)
  • GeoNames Länder-Dumps (CC BY 4.0)   -> data/static_gen/map_cities.json (Orte ab 50.000 Einw. + Hauptstädte)

Aufruf aus dem Bot: `refresh()` (blockierendes I/O -> im Thread ausführen, s. cogs/map_tasks).
Attribution steht im Footer der Kartenseite. Ohne diese Dateien läuft der Bot mit dem
groben PLZ-Leitziffer-Fallback aus utils/geo.py weiter.
"""
import csv
import io
import json
import logging
import hashlib
import os
import math
import time
import zipfile
from pathlib import Path
from urllib.request import urlopen, Request

from config import BASE_DIR, DATA_DIR

logger = logging.getLogger(__name__)

STATIC_DIR = Path(BASE_DIR) / "static"
# Heruntergeladene Kartendateien liegen in data/ (beschreibbar), nicht in static/: so bleibt
# der Code-Ordner static/ (map.js, …) für den gehärteten Bot-Dienst schreibgeschützt.
GEN_DIR = Path(DATA_DIR) / "static_gen"


def static_path(name: str) -> Path:
    """Pfad einer statischen Datei. Nur die vom Bot HERUNTERGELADENEN Kartendateien (SOURCES,
    map_cities.json) kommen aus data/static_gen/ (ältere Installationen: noch static/).
    Alles andere (map.js, intro.js, CSS …) immer aus dem schreibgeschützten static/: eine
    Datei gleichen Namens in data/ kann Code-Dateien so nicht überdecken."""
    if name in _gen_names():
        p = GEN_DIR / name
        if p.exists():
            return p
    return STATIC_DIR / name


def _gen_names() -> frozenset[str]:
    return frozenset([dest.name for _u, dest in SOURCES] + [CITIES_FILE.name])
_UA = {"User-Agent": "AAM-Bot map-data fetch (+https://board.jonasants.de)"}

# Direkt-Downloads (url -> Zielpfad).
# WICHTIG: geoBoundaries liegt als Git-LFS -> echten Inhalt über media.githubusercontent.com/media
# laden (raw.githubusercontent.com liefert nur den LFS-Zeiger). Alternativ die geoBoundaries-API.
# Fester Stand (Commit) statt "main", damit sich Umrisse nicht unbemerkt ändern (wie bei Leaflet die
# Version). Neuer Stand: `git ls-remote https://github.com/wmgeolab/geoBoundaries.git refs/heads/main`,
# dann hier eintragen und tests/test_geodata_real.py auf dem Server laufen lassen.
GEOBOUNDARIES_COMMIT = "8ce2700661a28ee944350e2b329bbabb58d2ff83"     # Stand 27.11.2026
_GEO = f"https://media.githubusercontent.com/media/wmgeolab/geoBoundaries/{GEOBOUNDARIES_COMMIT}/releaseData/gbOpen"
SOURCES: list[tuple[str, Path]] = [
    ("https://unpkg.com/leaflet@1.9.4/dist/leaflet.js",  GEN_DIR / "leaflet.js"),
    ("https://unpkg.com/leaflet@1.9.4/dist/leaflet.css", GEN_DIR / "leaflet.css"),
    # Pin-Clustering: Leaflet.markercluster (MIT), Version fest gepinnt.
    ("https://unpkg.com/leaflet.markercluster@1.5.3/dist/leaflet.markercluster.js", GEN_DIR / "leaflet.markercluster.js"),
    ("https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.css",         GEN_DIR / "MarkerCluster.css"),
    ("https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.Default.css", GEN_DIR / "MarkerCluster.Default.css"),
    (f"{_GEO}/DEU/ADM1/geoBoundaries-DEU-ADM1_simplified.geojson", GEN_DIR / "de_bundeslaender.geojson"),
    (f"{_GEO}/AUT/ADM1/geoBoundaries-AUT-ADM1_simplified.geojson", GEN_DIR / "at_bundeslaender.geojson"),
    (f"{_GEO}/CHE/ADM1/geoBoundaries-CHE-ADM1_simplified.geojson", GEN_DIR / "ch_kantone.geojson"),
    # Liechtenstein: ADM1 = Gemeinden; ADM0 als Landesumriss als Fallback.
    (f"{_GEO}/LIE/ADM1/geoBoundaries-LIE-ADM1_simplified.geojson", GEN_DIR / "li_gemeinden.geojson"),
    (f"{_GEO}/LIE/ADM0/geoBoundaries-LIE-ADM0_simplified.geojson", GEN_DIR / "li_land.geojson"),
]

# Quellenangaben der Umrisse. geoBoundaries bündelt nur – die Lizenz kommt vom jeweiligen Bereitsteller
# (laut den geoBoundaries-Metadaten des gepinnten Stands). Daraus bauen Karte und Schwarmflug-Seite ihren
# Fußtext (boundary_credit_html). Pflichtangaben laut Lizenztext:
#   DE dl-de/by-2-0 (govdata.de/dl-de/by-2-0): Bereitsteller, Lizenzvermerk mit Link, Verweis auf den
#      Datensatz, Hinweis auf Änderung (die Umrisse sind vereinfacht)
#   AT CC BY-SA 2.0: Urheber, Lizenz-Link, Änderungen angeben, Weitergabe unter gleichen Bedingungen
#   CH swisstopo OGD: Quellenangabe „©swisstopo“ Pflicht
#   LI OpenStreetMap (ODbL): OpenStreetMap und Mitwirkende nennen, auf /copyright verlinken
# meta_license = Text in boundaryLicense der Metadaten; weicht er ab (neuer Pin), meldet refresh() das.
BOUNDARY_CREDITS: list[dict] = [
    {"cc": "de", "meta": "DEU/ADM1", "meta_license": "Data license Germany - Attribution - Version 2.0",
     "by": "BKG", "by_url": "https://gdz.bkg.bund.de/index.php/default/digitale-geodaten/verwaltungsgebiete/"
                            "nuts-gebiete-1-250-000-stand-31-12-nuts250-31-12.html",
     "license": "dl-de/by-2-0", "license_url": "https://www.govdata.de/dl-de/by-2-0", "changed": True},
    {"cc": "at", "meta": "AUT/ADM1", "meta_license": "Creative Commons Attribution-ShareAlike 2.0",
     "by": "BEV", "by_url": "https://www.bev.gv.at/Services/Produkte/Kataster-und-Verzeichnisse/Verwaltungsgrenzen.html",
     "license": "CC BY-SA 2.0", "license_url": "https://creativecommons.org/licenses/by-sa/2.0/", "changed": True},
    {"cc": "ch", "meta": "CHE/ADM1", "meta_license": "Federal Office of Topography swisstopo License",
     "by": "swisstopo", "by_url": "https://www.swisstopo.admin.ch/de/nutzungsbedingungen-kostenlose-geodaten-und-geodienste",
     "license": "", "license_url": "", "changed": False},
    {"cc": "li", "meta": "LIE/ADM0", "meta_license": "Open Data Commons Open Database License 1.0",
     "by": "OSM", "by_url": "https://www.openstreetmap.org/copyright",
     "license": "ODbL", "license_url": "https://opendatacommons.org/licenses/odbl/", "changed": False},
    {"cc": "li", "meta": "LIE/ADM1", "meta_license": "Open Data Commons Open Database License 1.0", "dup": True},
]
META_DIR = Path(DATA_DIR) / "geo_meta"


def _meta_url(meta: str) -> str:
    iso, adm = meta.split("/")
    return f"{_GEO}/{iso}/{adm}/geoBoundaries-{iso}-{adm}-metaData.json"


def check_licenses(meta_dir: Path = META_DIR) -> list[str]:
    """Vergleicht die Lizenz in den heruntergeladenen Metadaten mit BOUNDARY_CREDITS.
    Rückgabe: Abweichungen (leer = Quellenangaben passen). Fehlende Metadaten zählen nicht."""
    errs = []
    for c in BOUNDARY_CREDITS:
        f = Path(meta_dir) / (c["meta"].replace("/", "_") + ".json")
        try:
            lic = (json.loads(f.read_text(encoding="utf-8")).get("boundaryLicense") or "").strip()
        except (OSError, ValueError):
            continue
        if lic != c["meta_license"]:
            errs.append(f"{c['meta']}: Lizenz laut Metadaten „{lic}“, Quellenangabe nennt „{c['meta_license']}“")
    return errs


_CREDIT_WORDS = {
    "de": {"osm": "OpenStreetMap-Mitwirkende", "changed": "vereinfacht", "via": "aufbereitet von"},
    "en": {"osm": "OpenStreetMap contributors", "changed": "simplified", "via": "compiled by"},
    "eo": {"osm": "kontribuantoj de OpenStreetMap", "changed": "simpligita", "via": "kompilita de"},
}


def boundary_credit_html(lang: str = "de") -> str:
    """Quellenangabe der Umrisse als HTML (Links), z. B.
    „DE © BKG (dl-de/by-2-0, vereinfacht) · AT © BEV (CC BY-SA 2.0, vereinfacht) · CH © swisstopo ·
    LI © OpenStreetMap-Mitwirkende (ODbL) · aufbereitet von geoBoundaries“."""
    from html import escape as esc
    w = _CREDIT_WORDS.get(lang, _CREDIT_WORDS["de"])

    def a(url, text):
        return f'<a href="{esc(url)}" target=_blank rel=noopener>{esc(text)}</a>'
    parts = []
    for c in BOUNDARY_CREDITS:
        if c.get("dup"):
            continue
        who = w["osm"] if c["by"] == "OSM" else c["by"]
        extra = [a(c["license_url"], c["license"])] if c["license"] else []
        if c["changed"]:
            extra.append(esc(w["changed"]))
        parts.append(f"{c['cc'].upper()} © {a(c['by_url'], who)}" + (f" ({', '.join(extra)})" if extra else ""))
    parts.append(f"{esc(w['via'])} {a('https://www.geoboundaries.org', 'geoBoundaries')}")
    return " · ".join(parts)


# GeoNames-PLZ-Dumps: pro Land ein ZIP mit PLZ + Ort + Region + Koordinaten.
GEONAMES = {"de": "DE", "at": "AT", "ch": "CH", "li": "LI"}
GEONAMES_URL = "https://download.geonames.org/export/zip/{cc}.zip"
PLZ_MAX_AGE_DAYS = 25

# Städte als Orientierungspunkte: GeoNames-Länderdumps (gleiche Lizenz CC BY wie die PLZ-Daten).
# Spalten (tab-getrennt): geonameid, name, asciiname, alternatenames, lat, lon, feature class,
# feature code, country code, cc2, admin1..4, population, elevation, dem, timezone, mod. date.
CITIES_URL = "https://download.geonames.org/export/dump/{cc}.zip"
CITIES_MIN_POP = 100_000
CITY_CODES = {"PPL", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLC"}   # ohne PPLX (Stadtteile)
CITIES_FILE = GEN_DIR / "map_cities.json"


# Feste SHA-256 der ausgelieferten Skripte/Stile (Inhalt kann sich beim CDN nicht still ändern).
# leaflet.js/.css = offizielle SRI-Werte (leafletjs.com/install.html, „Leaflet 1.9“);
# markercluster: identisch von unpkg.com und cdn.jsdelivr.net geladen. Neue Version → hier neu eintragen.
PINNED_SHA256: dict[str, str] = {
    "leaflet.js": "db49d009c841f5ca34a888c96511ae936fd9f5533e90d8b2c4d57596f4e5641a",
    "leaflet.css": "a7837102824184820dfa198d1ebcd109ff6d0ff9a2672a074b9a1b4d147d04c6",
    "leaflet.markercluster.js": "1e4e1d22972a3926f48598e0caf14e3fe7049835d428a344fed4f9e3665b3508",
    "MarkerCluster.css": "614dea0a98ff3f4ead74f04918f6b1d1b9ba435c25b5fc23b21a394d1e3e4d87",
    "MarkerCluster.Default.css": "61258232d98d64dc2a7b1e02130d67421bc5b9bda5994eef70228ff97570c170",
}


def _download(url: str, dest: Path, force: bool) -> str:
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urlopen(Request(url, headers=_UA), timeout=60) as r:
            data = r.read()
    except Exception as e:
        return f"✗ {dest.name} ({e})" if not dest.exists() else f"✗ {dest.name} ({e}, alte Datei bleibt)"
    want = PINNED_SHA256.get(dest.name)
    if want is None and dest.suffix in (".js", ".css"):
        return f"✗ {dest.name} (kein fester SHA-256 in PINNED_SHA256 – nicht übernommen)"
    if want and hashlib.sha256(data).hexdigest() != want:
        return (f"✗ {dest.name} (SHA-256 passt nicht zur festen Version – nicht übernommen"
                + (", alte Datei bleibt)" if dest.exists() else ")"))
    if not force and dest.exists():
        try:
            old = dest.read_bytes()
        except OSError:
            old = None
        if old == data:                          # Inhalt vergleichen, nicht nur die Größe
            return f"= {dest.name} unverändert"
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(dest)
    return f"✓ {dest.name} ({len(data)} B)"


def _partial(dest: Path, errs: list) -> str | None:
    """Ein Land fehlt: vorhandene vollständige Datei behalten statt sie durch eine
    lückenhafte zu ersetzen (sonst fehlt z. B. AT für PLZ_MAX_AGE_DAYS Tage)."""
    if errs and dest.exists():
        return f"✗ {dest.name}: unvollständig ({'; '.join(errs)}), alte Datei bleibt"
    return None


def _mark_stale(dest: Path) -> None:
    """Lückenhafte Erstdatei: als veraltet markieren, damit der nächste Lauf neu baut."""
    try:
        os.utime(dest, (0, 0))
    except OSError:
        pass


def _build_plz(force: bool) -> str:
    """Baut data/plz_dach.csv aus den GeoNames-PLZ-Dumps (idempotent, mtime-geprüft)."""
    dest = Path(DATA_DIR) / "plz_dach.csv"
    if not force and dest.exists():
        age = (time.time() - dest.stat().st_mtime) / 86400
        if age < PLZ_MAX_AGE_DAYS:
            return f"= plz_dach.csv aktuell ({age:.0f} Tage)"
    rows, seen, errs = [], set(), []
    for cc, CC in GEONAMES.items():
        try:
            with urlopen(Request(GEONAMES_URL.format(cc=CC), headers=_UA), timeout=90) as r:
                raw = r.read()
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                text = z.read(f"{CC}.txt").decode("utf-8")
        except Exception as e:
            errs.append(f"{CC}: {e}"); continue
        for line in text.splitlines():
            f = line.split("\t")
            if len(f) < 11 or not f[1].strip():
                continue
            key = (cc, f[1].strip())
            if key in seen:
                continue
            try:
                lat, lon = float(f[9]), float(f[10])
            except ValueError:
                continue
            seen.add(key)
            rows.append({"country": cc, "plz": f[1].strip(), "place": f[2].strip(),
                         "region_code": f[4].strip(), "region_name": f[3].strip(),
                         "lat": round(lat, 5), "lon": round(lon, 5)})
    if not rows:
        return f"✗ plz_dach.csv: keine GeoNames-Daten ({'; '.join(errs)})"
    kept = _partial(dest, errs)
    if kept:
        return kept
    Path(DATA_DIR).mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".csv.tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["country", "plz", "place",
                           "region_code", "region_name", "lat", "lon"])
        w.writeheader(); w.writerows(rows)
    tmp.replace(dest)
    if errs:
        _mark_stale(dest)
    suffix = f" (⚠ {'; '.join(errs)})" if errs else ""
    return f"✓ plz_dach.csv: {len(rows)} PLZ (GeoNames){suffix}"


def _city_tier(code: str, pop: int) -> int:
    """Zoom-Stufe: 0 = immer sichtbar … 3 = erst weit hineingezoomt."""
    if code == "PPLC" or pop >= 500_000:
        return 0
    if code == "PPLA" or pop >= 200_000:
        return 1
    if pop >= 100_000:
        return 2
    return 3


LOCAL_NAME_RADIUS_KM = 15     # deutscher Name nur, wenn ein gleichnamiger PLZ-Ort so nah liegt


def _local_names() -> dict:
    """PLZ-Orte je Land: {country: {ortsname: [(lat, lon), …]}} (deutsche/lokale Schreibweise)."""
    out: dict = {}
    try:
        with open(Path(DATA_DIR) / "plz_dach.csv", encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                name = (row.get("place") or "").strip()
                try:
                    ll = (float(row["lat"]), float(row["lon"]))
                except (KeyError, ValueError):
                    continue
                if name:
                    out.setdefault(row["country"], {}).setdefault(name, []).append(ll)
    except FileNotFoundError:
        pass
    return out


def _near_count(points, lat: float, lon: float, km: float) -> int:
    """Anzahl Punkte im Umkreis von *km* (einfache Näherung, für DACH ausreichend genau)."""
    kx = 111.32 * math.cos(math.radians(lat))
    n = 0
    for plat, plon in points:
        if ((plat - lat) * 111.32) ** 2 + ((plon - lon) * kx) ** 2 <= km * km:
            n += 1
    return n


def _local_name(f, lat: float, lon: float, local: dict | None) -> str:
    """GeoNames-„name“ ist oft englisch (Vienna, Munich). Gewählt wird der Kandidat (Name oder
    Alternativname), zu dem die MEISTEN gleichnamigen PLZ-Orte im Umkreis liegen – so wird aus
    „Vienna“ „Wien“ (viele Wiener PLZ) und nicht ein gleichnamiges Dorf woanders."""
    name = f[1].strip()
    if not local:
        return name
    best, best_n = name, 0
    for cand in [name, f[2].strip()] + [a.strip() for a in f[3].split(",")]:
        pts = local.get(cand)
        if not pts:
            continue
        n = _near_count(pts, lat, lon, LOCAL_NAME_RADIUS_KM)
        if n > best_n:
            best, best_n = cand, n
    return best


def parse_cities(lines, cc: str, local: dict | None = None) -> list[dict]:
    """Filtert Zeilen eines GeoNames-Dumps auf Orte ab CITIES_MIN_POP plus Haupt-/Landeshauptstädte.

    GeoNames markiert vereinzelt mehrere Orte eines Bundeslandes als Verwaltungssitz (PPLA),
    z. B. Perchtoldsdorf neben St. Pölten in Niederösterreich. Deshalb gilt je Land und
    Bundesland/Kanton (admin1) nur der einwohnerstärkste PPLA als Landeshauptstadt."""
    rows = []
    for line in lines:
        f = line.rstrip("\n").split("\t")
        if len(f) < 15 or f[6] != "P" or f[7] not in CITY_CODES:
            continue
        try:
            pop = int(f[14] or 0)
            lat, lon = float(f[4]), float(f[5])
        except ValueError:
            continue
        rows.append((f, pop, lat, lon))
    # je admin1 nur den größten PPLA als Hauptstadt werten
    capital = {}
    for f, pop, lat, lon in rows:
        if f[7] == "PPLA" and pop > capital.get(f[10], (-1, None))[0]:
            capital[f[10]] = (pop, f[0])
    out = []
    for f, pop, lat, lon in rows:
        code = f[7]
        if code == "PPLA" and capital.get(f[10], (0, None))[1] != f[0]:
            code = "PPL"                                   # zweiter „Sitz“ im selben Bundesland
        if pop < CITIES_MIN_POP and code not in ("PPLC", "PPLA"):
            continue
        out.append({"n": _local_name(f, lat, lon, local), "lat": round(lat, 4), "lon": round(lon, 4),
                    "p": pop, "t": _city_tier(code, pop), "c": cc})
    return out


def _build_cities(force: bool) -> str:
    """Baut data/static_gen/map_cities.json aus den GeoNames-Länderdumps (DE/AT/CH/LI)."""
    if not force and CITIES_FILE.exists():
        age = (time.time() - CITIES_FILE.stat().st_mtime) / 86400
        if age < PLZ_MAX_AGE_DAYS:
            return f"= {CITIES_FILE.name} aktuell ({age:.0f} Tage)"
    local = _local_names()
    cities, errs = [], []
    for cc, CC in GEONAMES.items():
        try:
            with urlopen(Request(CITIES_URL.format(cc=CC), headers=_UA), timeout=180) as r:
                raw = r.read()
            with zipfile.ZipFile(io.BytesIO(raw)) as z, z.open(f"{CC}.txt") as fh:
                cities += parse_cities(io.TextIOWrapper(fh, encoding="utf-8"), cc, local.get(cc))
        except Exception as e:
            errs.append(f"{CC}: {e}")
    if not cities:
        return f"✗ {CITIES_FILE.name}: keine GeoNames-Daten ({'; '.join(errs)})"
    kept = _partial(CITIES_FILE, errs)
    if kept:
        return kept
    # Doppelte (gleicher Name, ~gleicher Ort) entfernen, größte zuerst (für Überlappungen).
    seen, uniq = set(), []
    for c in sorted(cities, key=lambda c: -c["p"]):
        k = (c["n"], round(c["lat"], 1), round(c["lon"], 1))
        if k not in seen:
            seen.add(k); uniq.append(c)
    tmp = CITIES_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"cities": uniq}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(CITIES_FILE)
    if errs:
        _mark_stale(CITIES_FILE)
    suffix = f" (⚠ {'; '.join(errs)})" if errs else ""
    return f"✓ {CITIES_FILE.name}: {len(uniq)} Orte (GeoNames){suffix}"


def refresh(force: bool = False) -> list[str]:
    """Lädt Leaflet + geoBoundaries-GeoJSON und baut die PLZ-CSV aus GeoNames.
    Blockierendes I/O – aus dem Bot via asyncio.to_thread aufrufen. Wirft nicht."""
    out = []
    for url, dest in SOURCES:
        try:
            out.append(_download(url, dest, force))
        except Exception as e:
            out.append(f"✗ {dest.name} ({e})")
    for c in BOUNDARY_CREDITS:              # Lizenz-Metadaten mitladen (nur für check_licenses)
        try:
            r = _download(_meta_url(c["meta"]), META_DIR / (c["meta"].replace("/", "_") + ".json"), force)
        except Exception as e:
            r = f"✗ Lizenzdaten {c['meta']} ({e})"
        if r.startswith("✗"):
            out.append("⚠ " + r[2:])              # sichtbar, aber kein Abbruch (alte Datei bleibt)
    for e in check_licenses():
        out.append(f"⚠ Quellenangabe prüfen: {e}")
    try:
        out.append(_build_plz(force))
    except Exception as e:
        out.append(f"✗ plz_dach.csv ({e})")
    try:
        out.append(_build_cities(force))      # nach der PLZ-CSV (liefert die lokalen Ortsnamen)
    except Exception as e:
        out.append(f"✗ {CITIES_FILE.name} ({e})")
    return out
