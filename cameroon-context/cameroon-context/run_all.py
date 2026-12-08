#!/usr/bin/env python3
"""Build the Cameroon context dataset and every figure.

    python -m cmrctx.check_sources        # 1. what is reachable from here?
    python run_all.py                     # 2. download, analyse, plot
    python run_all.py --themes terrain water --no-download

Each theme is independent: if one endpoint is dead, that theme is skipped with
a warning and everything else still runs. Downloads are cached under data/, so
re-running is cheap.
"""
from __future__ import annotations

import argparse
import sys
import traceback
import warnings
from pathlib import Path

import geopandas as gpd
import pandas as pd

from cmrctx import analyze as A
from cmrctx import config as C
from cmrctx import layers as L
from cmrctx import plots as V
from cmrctx import sources as S

warnings.filterwarnings("ignore", category=RuntimeWarning)
warnings.filterwarnings("ignore", message=".*centroid.*")


def step(label: str):
    print(f"\n{'=' * 68}\n{label}\n{'=' * 68}")


def attempt(label: str, fn, *args, **kwargs):
    """Run fn, report failure, return None instead of raising."""
    try:
        return fn(*args, **kwargs)
    except Exception as exc:                                  # noqa: BLE001
        print(f"  [skip] {label}: {type(exc).__name__}: {exc}")
        if "--debug" in sys.argv:
            traceback.print_exc()
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--themes", nargs="+", default=list(C.THEMES),
                    choices=list(C.THEMES))
    ap.add_argument("--no-download", action="store_true",
                    help="use only what is already cached under data/")
    ap.add_argument("--zoom", type=int, default=8,
                    help="terrain tile zoom: 8 ~300 m (70 tiles), 9 ~150 m (247)")
    ap.add_argument("--rtfp", type=Path, default=None,
                    help="existing RTFP csv; downloaded if omitted")
    ap.add_argument("--weather", action="store_true",
                    help="also pull the per-market ERA5 weather panel (slow)")
    ap.add_argument("--weather-start", default="2007-01-01")
    ap.add_argument("--weather-end", default="2024-12-31")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args(argv)

    dl = not args.no_download
    themes = set(args.themes)

    fixtures = (C.DATA / "_FIXTURES_IN_USE").exists()
    if fixtures:
        print("!" * 68)
        print("SYNTHETIC FIXTURE DATA IS IN USE (data/_FIXTURES_IN_USE exists).")
        print("Figures and tables from this run are shaped like Cameroon but")
        print("are NOT measurements. Delete data/ before reporting any number.")
        print("!" * 68)

    # ---------------- boundaries (always needed) -------------------------
    step("boundaries")
    adm0_p = attempt("ADM0", S.fetch_admin, "ADM0") if dl else \
        C.DATA / "admin" / "geoBoundaries-CMR-ADM0.geojson"
    adm1_p = attempt("ADM1", S.fetch_admin, "ADM1") if dl else \
        C.DATA / "admin" / "geoBoundaries-CMR-ADM1.geojson"
    if not adm0_p or not Path(adm0_p).exists():
        print("cannot continue without the country outline")
        return 1
    country = L.load_admin(adm0_p)
    adm1 = L.load_admin(adm1_p) if adm1_p and Path(adm1_p).exists() else None
    print(f"  country area (geodesic-equivalent, equal-area CRS): "
          f"{country.to_crs(C.CRS_EQUAL_AREA).area.sum()/1e6:,.0f} km2")
    if adm1 is not None:
        print(f"  {len(adm1)} regions")

    # ---------------- markets --------------------------------------------
    step("markets (RTFP panel)")
    rtfp = args.rtfp
    if rtfp is None and dl:
        rtfp = attempt("RTFP download", S.fetch_rtfp, "CMR")
    if rtfp is None:
        guess = C.DATA / "food_security" / "rtfp_cmr.csv"
        rtfp = guess if guess.exists() else None
    markets = None
    if rtfp and Path(rtfp).exists():
        markets = attempt("load markets", L.load_markets, rtfp)
    if markets is None:
        print("  no market panel -- maps will be drawn without markets")
    else:
        print(f"  {len(markets)} markets, "
              f"{markets[['lat','lon']].drop_duplicates().shape[0]} distinct coords")

    # ---------------- population -----------------------------------------
    pop_tif = None
    if "population" in themes:
        step("population")
        if dl:
            pop_tif = attempt("WorldPop", S.fetch_worldpop)
        else:
            g = C.DATA / "population" / "cmr_population_2020.tif"
            pop_tif = g if g.exists() else None
        if pop_tif:
            pop_tif = attempt("clip population to country", L.clip_raster,
                              pop_tif, country,
                              C.DATA / "population" / "cmr_pop_clipped.tif") or pop_tif

    # ---------------- food security ---------------------------------------
    ipc = None
    if "food_security" in themes:
        step("food security")
        shp = []
        if dl:
            shp = attempt("FEWS NET IPC", S.fetch_fewsnet_ipc) or []
        else:
            shp = sorted((C.DATA / "food_security" / "ipc").glob("*.shp"))
        cand = [p for p in shp if str(p).endswith(".shp")]
        # prefer the current-situation layer over the projections
        cand.sort(key=lambda p: ("CS" not in p.name.upper(), p.name))
        for p in cand:
            ipc = attempt(f"read {p.name}", gpd.read_file, p)
            if ipc is not None and len(ipc):
                print(f"  IPC layer: {p.name} ({len(ipc)} polygons, "
                      f"columns {list(ipc.columns)[:6]})")
                break

    # ---------------- terrain ---------------------------------------------
    dem_tif = slope_tif = None
    if "terrain" in themes:
        step("terrain")
        raw = attempt("terrain tiles", S.fetch_terrain, C.BBOX, zoom=args.zoom) \
            if dl else (C.DATA / "terrain" / f"terrain_z{args.zoom}.tif")
        if raw and Path(raw).exists():
            dem_tif = attempt("clip DEM", L.clip_raster, raw, country,
                              C.DATA / "terrain" / "dem_clipped.tif")
            if dem_tif:
                dem_eq = attempt("reproject DEM to metric CRS",
                                 L.reproject_raster, dem_tif,
                                 C.DATA / "terrain" / "dem_laea.tif")
                if dem_eq:
                    slope_tif = attempt("slope", L.slope_degrees, dem_eq,
                                        C.DATA / "terrain" / "slope_laea.tif")

    # ---------------- water -----------------------------------------------
    water: dict[str, gpd.GeoDataFrame] = {}
    if "water" in themes:
        step("water")
        ne = attempt("Natural Earth water", S.fetch_ne_water) if dl else {
            "rivers": C.DATA / "water" / "ne_10m_rivers.geojson",
            "lakes": C.DATA / "water" / "ne_10m_lakes.geojson"}
        osm = attempt("OSM water (Overpass)", S.fetch_osm_water) if dl else \
            (C.DATA / "water" / "osm_water.geojson")
        water = attempt("load water layers", L.load_water,
                        (ne or {}).get("rivers"), (ne or {}).get("lakes"), osm,
                        clip_to=country) or {}
        for k, v in water.items():
            print(f"  {k}: {len(v):,} features")

    # ---------------- climate ---------------------------------------------
    prec_dir = tavg_dir = None
    if "climate" in themes:
        step("climate")
        if dl:
            attempt("WorldClim precipitation", S.fetch_worldclim, "prec")
            attempt("WorldClim temperature", S.fetch_worldclim, "tavg")
        for var, holder in (("prec", "prec_dir"), ("tavg", "tavg_dir")):
            d = C.DATA / "climate" / var
            if d.exists() and any(d.glob("*.tif")):
                if holder == "prec_dir":
                    prec_dir = d
                else:
                    tavg_dir = d
                print(f"  {var}: {len(list(d.glob('*.tif')))} monthly rasters")

    # ---------------- market attribute table ------------------------------
    table = None
    if markets is not None:
        step("market attribute table")
        table = A.build_market_table(
            markets, population_tif=pop_tif, dem_tif=dem_tif,
            slope_tif=slope_tif, water=water, worldclim_prec_dir=prec_dir,
            worldclim_tavg_dir=tavg_dir, ipc=ipc)
        out_csv = C.OUT / "market_context.csv"
        table.to_csv(out_csv, index=False)
        print(f"  {len(table)} rows x {len(table.columns)} columns -> {out_csv}")
        print("  columns:", ", ".join(table.columns))

        cov = A.coverage_table(markets, country)
        cov.to_csv(C.OUT / "coverage_by_radius.csv", index=False)
        print("\n" + cov[["radius_km", "n_markets", "naive_km2", "union_km2",
                          "covered_km2", "country_km2", "pct_covered"]]
              .round(2).to_string(index=False))

        if adm1 is not None:
            summ = L.coverage_summary(markets, country)
            name_col = "name" if "name" in adm1.columns else adm1.columns[0]
            reg = A.region_coverage(markets, adm1, summ["geometry"],
                                    name_col=name_col)
            reg.to_csv(C.OUT / "coverage_by_region.csv")
            print("\n" + reg.round(2).to_string())

    # ---------------- weather panel ---------------------------------------
    if args.weather and markets is not None:
        step("per-market weather panel (ERA5 via Open-Meteo)")
        monthly = attempt("weather panel", A.weather_panel, markets,
                          args.weather_start, args.weather_end)
        if monthly is not None and len(monthly):
            monthly.to_csv(C.OUT / "weather_monthly.csv", index=False)
            print(f"  {len(monthly):,} market-months -> weather_monthly.csv")
            if rtfp and Path(rtfp).exists():
                joined = attempt("join prices and weather",
                                 A.join_prices_and_weather, rtfp, monthly)
                if joined is not None:
                    joined.to_csv(C.OUT / "prices_with_weather.csv", index=False)
                    print(f"  {len(joined):,} rows -> prices_with_weather.csv")

    # ---------------- figures ---------------------------------------------
    step("figures")
    if pop_tif:
        attempt("population figure", V.plot_population, pop_tif, country, adm1,
                markets, out=C.OUT / "01_population.png")
    if ipc is not None and len(ipc):
        attempt("food security figure", V.plot_food_security, ipc, country,
                adm1, markets, out=C.OUT / "02_food_security.png")
    elif table is not None:
        attempt("food security proxy figure", V.plot_food_security_fallback,
                table, country, adm1, out=C.OUT / "02_food_security_proxy.png")
    if dem_tif:
        attempt("terrain figure", V.plot_terrain, dem_tif, country, adm1,
                markets, out=C.OUT / "03_terrain.png")
    if slope_tif:
        attempt("slope figure", V.plot_slope, slope_tif, country, adm1,
                out=C.OUT / "04_slope.png")
    if water:
        attempt("water figure", V.plot_water, water, country, adm1, markets,
                out=C.OUT / "05_water.png")
    if prec_dir or tavg_dir:
        attempt("climate figure", V.plot_climate, prec_dir, tavg_dir, country,
                adm1, markets, out=C.OUT / "06_climate.png")
    if prec_dir and markets is not None:
        pm = attempt("rainfall at markets", L.worldclim_monthly_at_points,
                     prec_dir, markets, prefix="wc2.1_2.5m_prec")
        if pm is not None:
            big = (markets.assign(_p=pm.sum(axis=1).values)
                          .nlargest(2, "_p")["mkt_name"].tolist())
            small = markets.assign(_p=pm.sum(axis=1).values)\
                           .nsmallest(1, "_p")["mkt_name"].tolist()
            attempt("seasonality figure", V.plot_rainfall_seasonality, pm,
                    markets["mkt_name"], highlight=big + small,
                    out=C.OUT / "07_rainfall_seasonality.png")
    if markets is not None:
        attempt("coverage figure", V.plot_coverage, markets, country, adm1,
                out=C.OUT / "08_market_coverage.png")
        if table is not None:
            attempt("market profile figure", V.plot_market_profiles, table,
                    out=C.OUT / "09_market_profiles.png")
    attempt("overview figure", V.plot_overview, country, adm1, markets,
            population_tif=pop_tif, dem_tif=dem_tif, water=water, ipc=ipc,
            prec_dir=prec_dir, out=C.OUT / "00_overview.png")

    step("done")
    if fixtures:
        print("REMINDER: this run used synthetic fixtures, not real data.\n")
    print(f"outputs in {C.OUT}")
    for p in sorted(C.OUT.glob("*")):
        print(f"  {p.name:36s} {p.stat().st_size/1024:,.0f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
