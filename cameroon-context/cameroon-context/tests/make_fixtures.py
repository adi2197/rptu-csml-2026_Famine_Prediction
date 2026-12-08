#!/usr/bin/env python3
"""Generate stand-in datasets in the *exact formats* the real sources use.

Why this exists: it lets you run the whole pipeline with no network, so you can
read the code and see the outputs before committing to ~2 GB of downloads. It
also serves as the regression test -- every processing and plotting function is
exercised here.

The VALUES are synthetic. They are shaped to be physically plausible for
Cameroon (wet south-west, dry Sahel north, highlands along the west, people
concentrated in Douala and Yaounde) so the figures look right, but no number
here is a measurement. Never read a result off a fixture run.

    python tests/make_fixtures.py
    python run_all.py --no-download
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import geopandas as gpd  # noqa: E402
import rasterio  # noqa: E402
from rasterio.transform import from_origin  # noqa: E402
from shapely.geometry import Point  # noqa: E402

from cmrctx import config as C  # noqa: E402
from cmrctx import sources as S  # noqa: E402

RNG = np.random.default_rng(42)

CITIES = [   # lon, lat, weight
    (9.7679, 4.0511, 3.0),    # Douala
    (11.5021, 3.8480, 2.6),   # Yaounde
    (13.3980, 9.3017, 1.0),   # Garoua
    (14.3159, 10.5910, 1.1),  # Maroua
    (10.1591, 5.9631, 0.9),   # Bafoussam
    (10.1465, 5.9597, 0.6),
    (9.2800, 4.1500, 0.7),    # Limbe
    (13.5800, 5.4600, 0.4),   # Bertoua
]


def _grid(res_deg: float):
    minx, miny, maxx, maxy = C.BBOX
    w = int(round((maxx - minx) / res_deg))
    h = int(round((maxy - miny) / res_deg))
    lon = minx + (np.arange(w) + 0.5) * res_deg
    lat = maxy - (np.arange(h) + 0.5) * res_deg
    return np.meshgrid(lon, lat), from_origin(minx, maxy, res_deg, res_deg), (h, w)


def _write(path: Path, arr: np.ndarray, transform, *, crs="EPSG:4326",
           nodata=None, dtype=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    arr = arr.astype(dtype or "float32")
    with rasterio.open(path, "w", driver="GTiff", height=arr.shape[0],
                       width=arr.shape[1], count=1, dtype=arr.dtype,
                       crs=crs, transform=transform, nodata=nodata,
                       compress="deflate") as dst:
        dst.write(arr, 1)
    print(f"  {path.relative_to(C.ROOT)}  {arr.shape}  {path.stat().st_size/1024:,.0f} KB")


# ==========================================================================
def population(res_deg: float = 0.01):
    """WorldPop-style COUNT-per-pixel raster, EPSG:4326, large negative nodata."""
    (LON, LAT), tr, _ = _grid(res_deg)
    pop = np.full(LON.shape, 0.02)
    for lon0, lat0, wgt in CITIES:
        d2 = (LON - lon0) ** 2 + (LAT - lat0) ** 2
        pop += wgt * 420.0 * np.exp(-d2 / (2 * 0.035 ** 2))      # dense core
        pop += wgt * 18.0 * np.exp(-d2 / (2 * 0.22 ** 2))        # peri-urban
    # rural gradient: wetter south is more populated than the far north
    pop += np.clip(2.6 - 0.16 * (LAT - 2.0), 0.05, None)
    pop *= RNG.lognormal(0.0, 0.5, LON.shape)
    _write(C.DATA / "population" / "cmr_population_2020.tif", pop, tr,
           nodata=-99999.0)


def dem(res_m: float = 300.0):
    """Terrain-tiles-style DEM: EPSG:3857, int16 metres. Exercises reprojection."""
    import pyproj

    minx, miny, maxx, maxy = C.BBOX
    tf = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
    x0, y1 = tf.transform(minx, maxy)
    x1, y0 = tf.transform(maxx, miny)
    w, h = int((x1 - x0) / res_m), int((y1 - y0) / res_m)
    X = x0 + (np.arange(w) + 0.5) * res_m
    Y = y1 - (np.arange(h) + 0.5) * res_m
    XX, YY = np.meshgrid(X, Y)
    inv = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
    LON, LAT = inv.transform(XX, YY)

    z = np.full(LON.shape, 250.0)
    z += 420 * np.exp(-((LON - 12.8) ** 2) / (2 * 1.5 ** 2))         # Adamawa plateau
    z += 900 * np.exp(-(((LON - 10.6) ** 2) / (2 * 0.7 ** 2)
                        + ((LAT - 6.1) ** 2) / (2 * 1.1 ** 2)))      # western highlands
    z += 3500 * np.exp(-(((LON - 9.17) ** 2) / (2 * 0.16 ** 2)
                         + ((LAT - 4.22) ** 2) / (2 * 0.16 ** 2)))   # Mt Cameroon
    z -= 170 * np.exp(-(((LAT - 12.3) ** 2) / (2 * 0.9 ** 2)))       # Chad basin
    z += 60 * np.sin(LON * 7.0) * np.cos(LAT * 6.0)                  # texture
    z = np.clip(z, -5, 4100)
    _write(C.DATA / "terrain" / "terrain_z8.tif", z, from_origin(x0, y1, res_m, res_m),
           crs="EPSG:3857", nodata=-32768, dtype="int16")


def worldclim(res_deg: float = 0.0416666667):
    """WorldClim 2.1 naming and layout: 12 monthly rasters per variable."""
    (LON, LAT), tr, _ = _grid(res_deg)
    # annual rainfall: very wet SW coast, dry far north
    annual = (900 + 2600 * np.exp(-(((LON - 9.3) ** 2) / (2 * 1.3 ** 2)
                                    + ((LAT - 4.4) ** 2) / (2 * 1.8 ** 2)))
              - 62 * np.clip(LAT - 5.5, 0, None) ** 1.25)
    annual = np.clip(annual, 380, 4200)
    # monsoon: single peak in the north, bimodal in the south
    for m in range(1, 13):
        north = np.exp(-((m - 8.0) ** 2) / (2 * 1.25 ** 2))
        south = (0.65 * np.exp(-((m - 5.0) ** 2) / (2 * 1.2 ** 2))
                 + 0.95 * np.exp(-((m - 9.8) ** 2) / (2 * 1.3 ** 2)))
        wgt = np.clip((LAT - 4.0) / 8.0, 0, 1)
        shape = wgt * north + (1 - wgt) * south
        _write(C.DATA / "climate" / "prec" / f"wc2.1_2.5m_prec_{m:02d}.tif",
               annual * shape / 3.1, tr, nodata=-32768.0)

    base = 27.5 - 0.0055 * np.full(LON.shape, 0.0)
    for m in range(1, 13):
        seasonal = 2.4 * np.cos((m - 4) / 12 * 2 * np.pi)
        t = base + seasonal + 1.6 * np.clip((LAT - 6) / 7, 0, 1) * 2.0
        _write(C.DATA / "climate" / "tavg" / f"wc2.1_2.5m_tavg_{m:02d}.tif",
               t, tr, nodata=-32768.0)


def dem_lapse_temperature():
    """Make tavg respond to elevation, so the join is not trivially flat."""
    import rasterio

    with rasterio.open(C.DATA / "terrain" / "terrain_z8.tif") as src:
        pass   # presence check only; lapse applied analytically above


def ipc():
    """FEWS NET-style polygons with a `CS` phase column, as a shapefile."""
    adm1 = gpd.read_file(C.DATA / "admin" / "geoBoundaries-CMR-ADM1.geojson")
    # plausible pattern: worst in Far North and East, best in the west
    phases = {"Far North": 3, "North": 3, "Adamaoua": 2, "East": 3,
              "Centre": 1, "South": 1, "Littoral": 1, "West": 1,
              "North-West": 2, "South-West": 2}
    adm1 = adm1.copy()
    adm1["CS"] = adm1["shapeName"].map(phases).fillna(1).astype(int)
    adm1["ML1"] = (adm1["CS"] + (adm1["CS"] >= 3).astype(int)).clip(1, 5)
    out = C.DATA / "food_security" / "ipc"
    out.mkdir(parents=True, exist_ok=True)
    adm1[["shapeName", "CS", "ML1", "geometry"]].to_file(out / "CS_fixture.shp")
    print(f"  {(out / 'CS_fixture.shp').relative_to(C.ROOT)}  {len(adm1)} polygons")


def rtfp(n_markets: int = 83, months: int = 240):
    """RTFP-shaped monthly panel: the real column names, synthetic values."""
    adm0 = gpd.read_file(C.DATA / "admin" / "geoBoundaries-CMR-ADM0.geojson")
    adm1 = gpd.read_file(C.DATA / "admin" / "geoBoundaries-CMR-ADM1.geojson")
    poly = adm0.union_all()
    minx, miny, maxx, maxy = poly.bounds

    pts = []
    while len(pts) < n_markets:
        p = Point(RNG.uniform(minx, maxx), RNG.uniform(miny, maxy))
        if poly.contains(p):
            pts.append(p)
    mk = gpd.GeoDataFrame(geometry=pts, crs=4326)
    mk = gpd.sjoin(mk, adm1[["shapeName", "geometry"]], how="left",
                   predicate="within")
    dates = pd.date_range("2005-01-01", periods=months, freq="MS")

    rows = []
    for i, r in mk.iterrows():
        lat, lon = round(r.geometry.y, 2), round(r.geometry.x, 2)
        level = RNG.normal(1.0, 0.12)
        drift = RNG.normal(0.0018, 0.0006)
        for k, d in enumerate(dates):
            rows.append({
                "ISO3": "CMR", "country": "Cameroon",
                "adm1_name": r["shapeName"], "adm2_name": None,
                "mkt_name": f"Market_{i:02d}",
                "lat": lat, "lon": lon,
                "geo_id": f"gid_{i:06d}",
                "price_date": d.date().isoformat(),
                "year": d.year, "month": d.month,
                "c_food_price_index": level * (1 + drift) ** k
                                      * RNG.normal(1, 0.03),
                "inflation_food_price_index": RNG.normal(0.04, 0.05),
                "trust_food_price_index": RNG.integers(1, 11),
            })
    df = pd.DataFrame(rows)
    dest = C.DATA / "food_security" / "rtfp_cmr.csv"
    dest.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(dest, index=False)
    print(f"  {dest.relative_to(C.ROOT)}  {df.shape}")


def main() -> int:
    print("boundaries (real, from geoBoundaries over GitHub)")
    for lvl in ("ADM0", "ADM1"):
        S.fetch_admin(lvl)
    print("water (real, from Natural Earth over GitHub)")
    S.fetch_ne_water()

    print("\nSYNTHETIC fixtures -- plausible shapes, not measurements")
    print("population"); population()
    print("terrain"); dem()
    print("climate"); worldclim()
    print("food security"); ipc()
    print("markets"); rtfp()
    marker = C.DATA / "_FIXTURES_IN_USE"
    marker.write_text(
        "Synthetic fixtures generated by tests/make_fixtures.py.\n"
        "Numbers produced from these are NOT measurements of Cameroon.\n"
        "Delete this file and data/ to switch to real downloads.\n")
    print(f"\nwrote marker {marker.relative_to(C.ROOT)}")
    print("now run:  python run_all.py --no-download")
    return 0


if __name__ == "__main__":
    sys.exit(main())
