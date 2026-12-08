"""Market-level attribute table and the weather panel that joins onto prices.

The point of this module: turn six separate map layers into one tidy table with
a row per market, so the context data can actually be used as features next to
the RTFP price series rather than just looked at.
"""
from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

from . import config as C
from . import layers as L


def nearest_neighbour_km(markets: gpd.GeoDataFrame) -> pd.Series:
    """Distance to the closest *other* market, in km. A crude market-density proxy."""
    eq = markets.to_crs(C.CRS_EQUAL_AREA)
    xy = np.c_[eq.geometry.x.values, eq.geometry.y.values]
    d = np.hypot(xy[:, 0][:, None] - xy[:, 0][None, :],
                 xy[:, 1][:, None] - xy[:, 1][None, :])
    np.fill_diagonal(d, np.inf)
    return pd.Series(d.min(axis=1) / 1000.0, index=markets.index,
                     name="nearest_mkt_km")


def distance_to_cities_km(markets: gpd.GeoDataFrame,
                          cities: dict[str, tuple[float, float]] | None = None
                          ) -> pd.DataFrame:
    """Distance from each market to the main consumption centres.

    Defaults to Douala (port and largest city) and Yaounde (capital): the two
    poles most food flows in Cameroon are priced against.
    """
    cities = cities or {"douala": (4.0511, 9.7679), "yaounde": (3.8480, 11.5021)}
    eq = markets.to_crs(C.CRS_EQUAL_AREA)
    out = {}
    for name, (lat, lon) in cities.items():
        pt = gpd.GeoSeries(gpd.points_from_xy([lon], [lat]), crs=C.CRS_WGS84)
        pt = pt.to_crs(C.CRS_EQUAL_AREA).iloc[0]
        out[f"dist_{name}_km"] = eq.distance(pt).values / 1000.0
    return pd.DataFrame(out, index=markets.index)


def build_market_table(
    markets: gpd.GeoDataFrame,
    *,
    population_tif: Path | str | None = None,
    dem_tif: Path | str | None = None,
    slope_tif: Path | str | None = None,
    water: dict[str, gpd.GeoDataFrame] | None = None,
    worldclim_prec_dir: Path | str | None = None,
    worldclim_tavg_dir: Path | str | None = None,
    ipc: gpd.GeoDataFrame | None = None,
    radii_m: tuple[int, ...] = (C.MARKET_RADIUS_M,) + C.EXTRA_RADII_M,
) -> pd.DataFrame:
    """One row per market, one column per context variable.

    Every argument is optional: pass whatever downloaded cleanly and the rest
    of the columns are simply absent. That keeps a single dead endpoint from
    costing you the whole table.
    """
    tbl = pd.DataFrame({
        "mkt_name": markets["mkt_name"].values,
        "adm1_name": markets["adm1_name"].values,
        "lat": markets["lat"].values,
        "lon": markets["lon"].values,
    }, index=markets.index)
    if "n_obs" in markets.columns:
        tbl["n_obs"] = markets["n_obs"].values

    # --- population in each catchment radius -----------------------------
    if population_tif is not None and Path(population_tif).exists():
        for r in radii_m:
            cat = L.catchments(markets, r)
            km = r // 1000
            tbl[f"pop_{km}km"] = L.zonal_sum(population_tif, cat,
                                             name=f"pop_{km}km").values
            tbl[f"popdens_{km}km"] = (tbl[f"pop_{km}km"]
                                      / (np.pi * (r / 1000) ** 2))

    # --- terrain ---------------------------------------------------------
    if dem_tif is not None and Path(dem_tif).exists():
        tbl["elev_m"] = L.sample_at_points(dem_tif, markets, name="elev_m").values
    if slope_tif is not None and Path(slope_tif).exists():
        s = L.sample_at_points(slope_tif, markets, name="slope_deg")
        tbl["slope_deg"] = s.mask(s <= -9000).values

    # --- water -----------------------------------------------------------
    if water:
        tbl["dist_water_km"] = L.distance_to_water(markets, water).values

    # --- climate normals -------------------------------------------------
    if worldclim_prec_dir is not None and Path(worldclim_prec_dir).exists():
        try:
            p = L.worldclim_monthly_at_points(worldclim_prec_dir, markets,
                                              prefix="wc2.1_2.5m_prec")
            tbl["prec_annual_mm"] = p.sum(axis=1).values
            tbl["prec_wettest_mm"] = p.max(axis=1).values
            tbl["prec_driest_mm"] = p.min(axis=1).values
            # coefficient of variation across months: rainfall seasonality
            tbl["prec_seasonality"] = (p.std(axis=1) / p.mean(axis=1)).values
            tbl["dry_months"] = (p < 50).sum(axis=1).values   # <50 mm convention
        except FileNotFoundError:
            pass
    if worldclim_tavg_dir is not None and Path(worldclim_tavg_dir).exists():
        try:
            t = L.worldclim_monthly_at_points(worldclim_tavg_dir, markets,
                                              prefix="wc2.1_2.5m_tavg")
            tbl["tavg_c"] = t.mean(axis=1).values
            tbl["t_range_c"] = (t.max(axis=1) - t.min(axis=1)).values
        except FileNotFoundError:
            pass

    # --- food security ---------------------------------------------------
    if ipc is not None and len(ipc):
        try:
            tbl["ipc_phase"] = L.ipc_at_points(ipc, markets).values
        except KeyError:
            pass

    # --- accessibility ---------------------------------------------------
    tbl["nearest_mkt_km"] = nearest_neighbour_km(markets).values
    tbl = tbl.join(distance_to_cities_km(markets))

    return tbl.sort_values("mkt_name").reset_index(drop=True)


def weather_panel(markets: gpd.GeoDataFrame, start: str, end: str,
                  *, variables=("temperature_2m_mean", "precipitation_sum"),
                  pause_s: float = 0.4) -> pd.DataFrame:
    """Monthly weather per market from Open-Meteo's ERA5 archive.

    Returns tidy rows (mkt_name, year, month, ...) ready to merge onto the RTFP
    panel on ['mkt_name', 'year', 'month']. One HTTP call per market, so 83
    markets over 20 years takes a couple of minutes; cache the result.
    """
    import time

    from .sources import open_meteo_daily

    frames = []
    for i, row in markets.iterrows():
        try:
            d = open_meteo_daily(row["lat"], row["lon"], start, end,
                                 daily=variables)
        except Exception as exc:                              # noqa: BLE001
            print(f"  {row['mkt_name']}: {type(exc).__name__}, skipped")
            continue
        d["mkt_name"] = row["mkt_name"]
        frames.append(d)
        if (i + 1) % 10 == 0:
            print(f"  weather {i + 1}/{len(markets)}")
        time.sleep(pause_s)                    # be polite to a free API

    if not frames:
        return pd.DataFrame()

    daily = pd.concat(frames, ignore_index=True)
    daily["year"] = daily["date"].dt.year
    daily["month"] = daily["date"].dt.month

    how = {v: ("sum" if v.endswith("_sum") else "mean") for v in variables}
    monthly = (daily.groupby(["mkt_name", "year", "month"], as_index=False)
                    .agg(how))
    return monthly


def join_prices_and_weather(rtfp_csv: Path | str, monthly: pd.DataFrame,
                            *, price_cols=("c_food_price_index",)
                            ) -> pd.DataFrame:
    """Merge the monthly weather panel onto the RTFP price panel.

    This is the join that makes the context layers useful: it lets you ask
    whether a rainfall shock in month t moves prices in month t+k.
    """
    df = pd.read_csv(rtfp_csv, low_memory=False)
    keep = ["mkt_name", "adm1_name", "lat", "lon", "price_date", "year", "month"]
    keep += [c for c in price_cols if c in df.columns]
    df = df[[c for c in keep if c in df.columns]].copy()
    if monthly.empty:
        return df
    return df.merge(monthly, on=["mkt_name", "year", "month"], how="left")


def coverage_table(markets: gpd.GeoDataFrame, country: gpd.GeoDataFrame,
                   radii_m: tuple[int, ...] = (5_000, 10_000, 25_000)
                   ) -> pd.DataFrame:
    """Share of Cameroon within reach of a market, at several service radii."""
    rows = []
    for r in radii_m:
        s = L.coverage_summary(markets, country, r)
        s.pop("geometry")
        rows.append(s)
    return pd.DataFrame(rows)


def region_coverage(markets: gpd.GeoDataFrame, adm1: gpd.GeoDataFrame,
                    covered_geom, *, name_col: str = "name") -> pd.DataFrame:
    """Per-region area, covered area and market count.

    Markets are counted by spatial join, never by name: RTFP labels regions in
    French ("Nord", "Extreme-Nord") while geoBoundaries uses English
    ("North", "Far North"), so a name merge silently drops most of them.
    """
    a1 = adm1.to_crs(C.CRS_EQUAL_AREA)
    cov = gpd.GeoDataFrame(geometry=[covered_geom], crs=C.CRS_EQUAL_AREA)
    inter = gpd.overlay(a1[[name_col, "geometry"]], cov, how="intersection")

    tbl = pd.DataFrame({
        "region_km2": a1.set_index(name_col).area / 1e6,
        "covered_km2": inter.dissolve(name_col).area / 1e6,
    }).fillna(0.0)
    tbl["pct_covered"] = 100 * tbl["covered_km2"] / tbl["region_km2"]

    joined = gpd.sjoin(markets.to_crs(C.CRS_EQUAL_AREA),
                       a1[[name_col, "geometry"]], how="left",
                       predicate="within")
    tbl["n_markets"] = (joined.groupby(name_col).size()
                              .reindex(tbl.index).fillna(0).astype(int))
    tbl["mkt_per_10k_km2"] = 1e4 * tbl["n_markets"] / tbl["region_km2"]
    return tbl.sort_values("pct_covered", ascending=False)
