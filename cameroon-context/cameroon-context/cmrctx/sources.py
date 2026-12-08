"""Download, cache and discovery helpers.

Every fetcher writes into `config.DATA` and returns a local Path (or a
GeoDataFrame / DataFrame for API sources). Downloads are cached: a second call
with the same destination is a no-op unless `refresh=True`.

Nothing here raises on a network failure by itself -- callers in `layers.py`
wrap each theme so that one dead endpoint does not abort the whole run.
"""
from __future__ import annotations

import gzip
import io
import json
import math
import shutil
import zipfile
from pathlib import Path
from typing import Iterable, Sequence

import requests

from . import config as C

USER_AGENT = "cameroon-context/1.0 (research; contact: you@example.com)"
TIMEOUT = 180


# ==========================================================================
# generic download
# ==========================================================================
def download(url: str, dest: Path, *, refresh: bool = False,
             expect_bytes_min: int = 512) -> Path:
    """Stream `url` to `dest`, caching. Returns `dest`.

    Raises requests.HTTPError on a bad status, ValueError on a suspiciously
    small body (catches HTML error pages saved as .tif).
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not refresh and dest.stat().st_size >= expect_bytes_min:
        return dest

    tmp = dest.with_suffix(dest.suffix + ".part")
    with requests.get(url, stream=True, timeout=TIMEOUT,
                      headers={"User-Agent": USER_AGENT}) as r:
        r.raise_for_status()
        with open(tmp, "wb") as fh:
            for chunk in r.iter_content(1 << 20):
                fh.write(chunk)

    if tmp.stat().st_size < expect_bytes_min:
        head = tmp.read_bytes()[:200]
        tmp.unlink()
        raise ValueError(f"{url} returned only {len(head)} bytes: {head[:120]!r}")

    # Git LFS pointer instead of the real file -> retry via the media host.
    if tmp.stat().st_size < 1000 and tmp.read_bytes().startswith(b"version https://git-lfs"):
        tmp.unlink()
        raise ValueError(f"{url} is a Git LFS pointer; use media.githubusercontent.com")

    tmp.replace(dest)
    return dest


def unzip(archive: Path, into: Path, *, pattern: str | None = None) -> list[Path]:
    """Extract `archive` into `into`, optionally only members containing `pattern`."""
    into.mkdir(parents=True, exist_ok=True)
    out: list[Path] = []
    with zipfile.ZipFile(archive) as zf:
        for name in zf.namelist():
            if name.endswith("/"):
                continue
            if pattern and pattern not in name:
                continue
            target = into / Path(name).name
            if not target.exists():
                with zf.open(name) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
            out.append(target)
    return sorted(out)


def gunzip(src: Path, dest: Path) -> Path:
    if dest.exists():
        return dest
    with gzip.open(src, "rb") as fh, open(dest, "wb") as out:
        shutil.copyfileobj(fh, out)
    return dest


# ==========================================================================
# HDX (Humanitarian Data Exchange) -- CKAN API discovery
# ==========================================================================
HDX_API = "https://data.humdata.org/api/3/action/package_search"


def hdx_search(query: str, *, rows: int = 5) -> list[dict]:
    """Search HDX and return a flat list of candidate resources.

    Discovery beats hardcoded paths: HDX reorganises its file layout, but the
    catalogue always reports the current URL. Each dict has
    dataset / name / format / url / size.
    """
    r = requests.get(HDX_API, params={"q": query, "rows": rows},
                     timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    results = r.json().get("result", {}).get("results", [])
    out = []
    for ds in results:
        for res in ds.get("resources", []):
            out.append({
                "dataset": ds.get("name"),
                "dataset_title": ds.get("title"),
                "name": res.get("name"),
                "format": (res.get("format") or "").upper(),
                "url": res.get("url"),
                "size": res.get("size"),
                "last_modified": res.get("last_modified"),
            })
    return out


def hdx_pick(query: str, *, formats: Sequence[str] = ("GEOTIFF", "TIF", "TIFF"),
             contains: str | None = None) -> dict | None:
    """First HDX resource matching a format (and optionally a filename fragment)."""
    for res in hdx_search(query, rows=10):
        if res["format"] not in {f.upper() for f in formats}:
            continue
        if contains and contains.lower() not in (res["name"] or "").lower():
            continue
        if res["url"]:
            return res
    return None


# ==========================================================================
# boundaries
# ==========================================================================
def fetch_admin(level: str = "ADM1", *, refresh: bool = False) -> Path:
    """geoBoundaries ADM0/ADM1/ADM2 for Cameroon as GeoJSON."""
    url = C.SOURCES["admin"]["url"].format(level=level)
    return download(url, C.DATA / "admin" / f"geoBoundaries-CMR-{level}.geojson",
                    refresh=refresh)


# ==========================================================================
# population
# ==========================================================================
def fetch_worldpop(*, refresh: bool = False) -> Path:
    """WorldPop constrained 100 m population count raster for Cameroon.

    Tries the canonical path first, then asks HDX for the current URL.
    """
    dest = C.DATA / "population" / "cmr_population_2020.tif"
    try:
        return download(C.SOURCES["worldpop"]["url"], dest, refresh=refresh,
                        expect_bytes_min=1 << 20)
    except Exception as exc:                                  # noqa: BLE001
        print(f"  direct WorldPop path failed ({exc}); trying HDX discovery")
        res = hdx_pick(C.SOURCES["worldpop"]["hdx_query"])
        if not res:
            raise RuntimeError("no WorldPop GeoTIFF found on HDX") from exc
        print(f"  HDX -> {res['dataset']} / {res['name']}")
        return download(res["url"], dest, refresh=refresh, expect_bytes_min=1 << 20)


# ==========================================================================
# food security
# ==========================================================================
def fetch_fewsnet_ipc(*, refresh: bool = False) -> list[Path]:
    """FEWS NET IPC shapefile package for Cameroon (current + projections)."""
    zpath = C.DATA / "food_security" / "fewsnet_cm_ipc.zip"
    download(C.SOURCES["fewsnet_ipc"]["url"], zpath, refresh=refresh,
             expect_bytes_min=10_000)
    return unzip(zpath, C.DATA / "food_security" / "ipc")


def fetch_rtfp(iso3: str = "CMR", *, refresh: bool = False) -> Path:
    """World Bank Real-Time Food Prices panel for one country, paged."""
    import pandas as pd

    dest = C.DATA / "food_security" / f"rtfp_{iso3.lower()}.csv"
    if dest.exists() and not refresh:
        return dest
    url = C.SOURCES["rtfp"]["url"]
    rows: list[dict] = []
    while True:
        r = requests.get(url, params={"ISO3": iso3, "limit": 1000,
                                      "offset": len(rows)},
                         timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
        r.raise_for_status()
        payload = r.json()
        rows += payload["data"]
        print(f"  RTFP {len(rows):,} / {payload['found']:,}")
        if not payload["data"] or len(rows) >= payload["found"]:
            break
    dest.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(dest, index=False)
    return dest


# ==========================================================================
# terrain -- AWS Terrain Tiles mosaic (no API key)
# ==========================================================================
def _deg2tile(lon: float, lat: float, z: int) -> tuple[int, int]:
    """Web Mercator slippy-tile index for a lon/lat at zoom z."""
    lat = max(min(lat, 85.0511), -85.0511)
    n = 2 ** z
    x = int((lon + 180.0) / 360.0 * n)
    lat_r = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n)
    return max(0, min(n - 1, x)), max(0, min(n - 1, y))


def fetch_terrain(bbox: tuple[float, float, float, float] = C.BBOX,
                  *, zoom: int = 8, refresh: bool = False) -> Path:
    """Mosaic AWS Terrain Tiles covering `bbox` into a single GeoTIFF (EPSG:3857).

    zoom 8 is roughly 300 m per pixel over Cameroon and needs ~60 tiles;
    zoom 9 roughly halves that and quadruples the download.
    """
    import rasterio
    from rasterio.merge import merge

    dest = C.DATA / "terrain" / f"terrain_z{zoom}.tif"
    if dest.exists() and not refresh:
        return dest

    minx, miny, maxx, maxy = bbox
    x0, y0 = _deg2tile(minx, maxy, zoom)      # top-left
    x1, y1 = _deg2tile(maxx, miny, zoom)      # bottom-right
    tiles = [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
    print(f"  terrain: {len(tiles)} tiles at zoom {zoom}")

    tdir = C.CACHE / "terrain_tiles" / str(zoom)
    paths: list[Path] = []
    for i, (x, y) in enumerate(tiles, 1):
        url = C.SOURCES["terrain_tiles"]["url"].format(z=zoom, x=x, y=y)
        p = tdir / f"{x}_{y}.tif"
        try:
            paths.append(download(url, p, expect_bytes_min=256))
        except Exception as exc:                              # noqa: BLE001
            print(f"    tile {x}/{y} skipped: {type(exc).__name__}")
        if i % 20 == 0:
            print(f"    {i}/{len(tiles)}")
    if not paths:
        raise RuntimeError("no terrain tiles downloaded")

    srcs = [rasterio.open(p) for p in paths]
    try:
        mosaic, transform = merge(srcs)
        meta = srcs[0].meta.copy()
        meta.update(height=mosaic.shape[1], width=mosaic.shape[2],
                    transform=transform, compress="deflate", predictor=2)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with rasterio.open(dest, "w", **meta) as dst:
            dst.write(mosaic)
    finally:
        for s in srcs:
            s.close()
    return dest


def copernicus_dem_tiles(bbox: tuple[float, float, float, float] = C.BBOX
                         ) -> list[str]:
    """URLs for the Copernicus GLO-90 1-degree tiles covering `bbox`.

    Higher resolution than terrain tiles (~90 m) but a much larger download;
    offered as an opt-in alternative rather than the default.
    """
    minx, miny, maxx, maxy = bbox
    urls = []
    tpl = C.SOURCES["copernicus_dem"]["url"]
    for lat in range(math.floor(miny), math.ceil(maxy)):
        for lon in range(math.floor(minx), math.ceil(maxx)):
            urls.append(tpl.format(ns="N" if lat >= 0 else "S", lat=abs(lat),
                                   ew="E" if lon >= 0 else "W", lon=abs(lon)))
    return urls


# ==========================================================================
# water
# ==========================================================================
def fetch_ne_water(*, refresh: bool = False) -> dict[str, Path]:
    """Natural Earth rivers and lakes (small, public domain, always available)."""
    out = {}
    for key, fname in (("rivers", "ne_10m_rivers.geojson"),
                       ("lakes", "ne_10m_lakes.geojson")):
        out[key] = download(C.SOURCES[f"ne_{key}"]["url"],
                            C.DATA / "water" / fname, refresh=refresh)
    return out


OVERPASS_WATER_QL = """
[out:json][timeout:600];
area["ISO3166-1"="CM"][admin_level=2]->.cmr;
(
  way["waterway"~"^(river|stream|canal)$"](area.cmr);
  way["natural"="water"](area.cmr);
  relation["natural"="water"](area.cmr);
);
out geom;
"""


def fetch_osm_water(*, refresh: bool = False) -> Path:
    """OSM waterways and water bodies for Cameroon via Overpass, as GeoJSON.

    Much denser than Natural Earth, which carries only the ~12 largest rivers.
    Overpass is rate-limited; the result is cached, so fetch once.
    """
    dest = C.DATA / "water" / "osm_water.geojson"
    if dest.exists() and not refresh:
        return dest

    r = requests.post(C.SOURCES["osm_water"]["url"],
                      data={"data": OVERPASS_WATER_QL},
                      timeout=900, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    payload = r.json()

    feats = []
    for el in payload.get("elements", []):
        geom = el.get("geometry")
        if not geom:
            continue
        coords = [[p["lon"], p["lat"]] for p in geom]
        if len(coords) < 2:
            continue
        tags = el.get("tags", {})
        closed = coords[0] == coords[-1] and len(coords) >= 4
        is_area = tags.get("natural") == "water" and closed
        feats.append({
            "type": "Feature",
            "properties": {"osm_id": el.get("id"),
                           "waterway": tags.get("waterway"),
                           "natural": tags.get("natural"),
                           "name": tags.get("name")},
            "geometry": {"type": "Polygon" if is_area else "LineString",
                         "coordinates": [coords] if is_area else coords},
        })

    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    print(f"  OSM water: {len(feats):,} features")
    return dest


def fetch_jrc_surface_water(*, refresh: bool = False) -> list[Path]:
    """JRC Global Surface Water occurrence tiles covering Cameroon (10-deg grid)."""
    out = []
    for lon, lat in ((0, 10), (10, 10), (0, 20), (10, 20)):
        url = C.SOURCES["jrc_surface_water"]["url"].format(lon=lon, lat=lat)
        dest = C.DATA / "water" / f"jrc_occurrence_{lon}E_{lat}N.tif"
        try:
            out.append(download(url, dest, refresh=refresh,
                                expect_bytes_min=1 << 20))
        except Exception as exc:                              # noqa: BLE001
            print(f"  JRC tile {lon}E_{lat}N skipped: {type(exc).__name__}")
    return out


# ==========================================================================
# climate
# ==========================================================================
def fetch_worldclim(var: str = "prec", *, refresh: bool = False) -> list[Path]:
    """WorldClim 2.1 monthly normals: 12 GeoTIFFs for `var` (prec | tavg)."""
    key = f"worldclim_{var}"
    if key not in C.SOURCES:
        raise KeyError(f"unknown WorldClim variable {var!r}")
    zpath = C.DATA / "climate" / f"wc2.1_2.5m_{var}.zip"
    download(C.SOURCES[key]["url"], zpath, refresh=refresh,
             expect_bytes_min=1 << 20)
    return unzip(zpath, C.DATA / "climate" / var, pattern=".tif")


def fetch_chirps_month(year: int, month: int, *, refresh: bool = False) -> Path:
    """One CHIRPS monthly rainfall GeoTIFF for Africa."""
    url = C.SOURCES["chirps"]["url"].format(year=year, month=month)
    gz = C.CACHE / "chirps" / f"chirps-{year}.{month:02d}.tif.gz"
    tif = C.DATA / "climate" / "chirps" / f"chirps-{year}.{month:02d}.tif"
    if tif.exists() and not refresh:
        return tif
    download(url, gz, refresh=refresh, expect_bytes_min=10_000)
    tif.parent.mkdir(parents=True, exist_ok=True)
    return gunzip(gz, tif)


def open_meteo_daily(lat: float, lon: float, start: str, end: str,
                     *, daily: Iterable[str] = ("temperature_2m_mean",
                                                "precipitation_sum")):
    """Daily ERA5 reanalysis for one point. No API key. Returns a DataFrame.

    This is the layer that joins cleanly onto a monthly price panel: pull the
    series for each market, resample to month, merge on (market, year, month).
    """
    import pandas as pd

    r = requests.get(C.SOURCES["open_meteo"]["url"],
                     params={"latitude": lat, "longitude": lon,
                             "start_date": start, "end_date": end,
                             "daily": ",".join(daily), "timezone": "UTC"},
                     timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    block = r.json()["daily"]
    df = pd.DataFrame(block)
    df["time"] = pd.to_datetime(df["time"])
    return df.rename(columns={"time": "date"})
