"""Turn downloaded files into analysis-ready objects.

Rules enforced here, because they are the usual source of silently wrong
numbers in this kind of work:

* every area, buffer and distance is computed in `config.CRS_EQUAL_AREA`
  (metres), never in degrees;
* rasters are reprojected to that same CRS before slope or distance work;
* population rasters are *counts per pixel*, so zonal statistics sum them --
  they are never averaged.
"""
from __future__ import annotations

import warnings
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

from . import config as C


# ==========================================================================
# vectors
# ==========================================================================
def load_admin(path: Path | str) -> gpd.GeoDataFrame:
    g = gpd.read_file(path).to_crs(C.CRS_WGS84)
    if "shapeName" in g.columns:
        g = g.rename(columns={"shapeName": "name"})
    return g


def load_markets(rtfp_csv: Path | str) -> gpd.GeoDataFrame:
    """Collapse the RTFP monthly panel to one row per market.

    The raw panel has ~20k monthly observations but only ~83 markets, so any
    per-market geometry must be built from the distinct market list, not the
    panel -- otherwise every buffer is created 240 times over.
    """
    df = pd.read_csv(rtfp_csv, low_memory=False)
    need = {"mkt_name", "adm1_name", "lat", "lon"}
    missing = need - set(df.columns)
    if missing:
        raise KeyError(f"RTFP csv missing columns: {sorted(missing)}")

    agg = {"n_obs": ("price_date", "size")}
    if "c_food_price_index" in df.columns:
        agg["fpi_mean"] = ("c_food_price_index", "mean")
    if "inflation_food_price_index" in df.columns:
        agg["inflation_mean"] = ("inflation_food_price_index", "mean")

    mk = (df.dropna(subset=["lat", "lon"])
            .groupby(["mkt_name", "adm1_name", "lat", "lon"], as_index=False)
            .agg(**agg))
    return gpd.GeoDataFrame(
        mk, geometry=gpd.points_from_xy(mk.lon, mk.lat), crs=C.CRS_WGS84)


def markets_from_frame(df: pd.DataFrame) -> gpd.GeoDataFrame:
    """Same collapse, for a dataframe already in memory."""
    mk = (df.dropna(subset=["lat", "lon"])
            .groupby(["mkt_name", "adm1_name", "lat", "lon"], as_index=False)
            .agg(n_obs=("price_date", "size")))
    return gpd.GeoDataFrame(
        mk, geometry=gpd.points_from_xy(mk.lon, mk.lat), crs=C.CRS_WGS84)


def catchments(markets: gpd.GeoDataFrame,
               radius_m: int = C.MARKET_RADIUS_M) -> gpd.GeoDataFrame:
    """Equal-area buffers around each market. One row per market."""
    eq = markets.to_crs(C.CRS_EQUAL_AREA)
    out = eq.copy()
    out["geometry"] = eq.buffer(radius_m)
    out["catchment_km2"] = out.area / 1e6
    return out


def coverage_summary(markets: gpd.GeoDataFrame, country: gpd.GeoDataFrame,
                     radius_m: int = C.MARKET_RADIUS_M) -> dict:
    """Country area, union of catchments, and the share actually covered.

    `naive_km2` is the figure you get from n * pi * r^2. It overstates coverage
    twice: it double-counts every pair of markets closer than 2r apart, and it
    counts catchment falling outside the border or into the sea.
    """
    poly = country.to_crs(C.CRS_EQUAL_AREA).union_all()
    discs = markets.to_crs(C.CRS_EQUAL_AREA).buffer(radius_m)
    union = discs.union_all()
    inside = union.intersection(poly)
    per = np.pi * radius_m ** 2 / 1e6
    return {
        "radius_km": radius_m / 1000,
        "n_markets": len(markets),
        "n_distinct_coords": markets[["lat", "lon"]].drop_duplicates().shape[0],
        "disc_km2": per,
        "naive_km2": len(markets) * per,
        "union_km2": union.area / 1e6,
        "covered_km2": inside.area / 1e6,
        "country_km2": poly.area / 1e6,
        "pct_covered": 100 * inside.area / poly.area,
        "geometry": inside,
    }


def load_water(rivers: Path | str | None = None,
               lakes: Path | str | None = None,
               osm: Path | str | None = None,
               *, clip_to: gpd.GeoDataFrame | None = None
               ) -> dict[str, gpd.GeoDataFrame]:
    """Load whichever water layers exist and clip them to the country."""
    out: dict[str, gpd.GeoDataFrame] = {}
    bbox = tuple(clip_to.total_bounds) if clip_to is not None else None
    for key, path in (("rivers", rivers), ("lakes", lakes), ("osm", osm)):
        if path is None or not Path(path).exists():
            continue
        try:
            g = gpd.read_file(path, bbox=bbox)
        except Exception:                                     # noqa: BLE001
            g = gpd.read_file(path)
        g = g.to_crs(C.CRS_WGS84)
        if clip_to is not None:
            g = gpd.clip(g, clip_to.union_all())
            g = g[~g.geometry.is_empty & g.geometry.notna()]
        if len(g):
            out[key] = g.reset_index(drop=True)
    return out


def distance_to_water(points: gpd.GeoDataFrame,
                      water: dict[str, gpd.GeoDataFrame]) -> pd.Series:
    """Straight-line distance in km from each point to the nearest water feature.

    Computed in the equal-area metric CRS. This is Euclidean distance, not a
    hydrological or travel distance -- read it as "how near is surface water",
    not "how far to walk for water".
    """
    if not water:
        return pd.Series(np.nan, index=points.index, name="dist_water_km")
    parts = [g.to_crs(C.CRS_EQUAL_AREA).geometry for g in water.values()]
    allw = gpd.GeoSeries(pd.concat(parts, ignore_index=True),
                         crs=C.CRS_EQUAL_AREA)
    union = allw.union_all()
    pts = points.to_crs(C.CRS_EQUAL_AREA)
    return pd.Series(pts.distance(union).values / 1000.0,
                     index=points.index, name="dist_water_km")


# ==========================================================================
# rasters
# ==========================================================================
def clip_raster(src_path: Path | str, country: gpd.GeoDataFrame,
                dest: Path | str, *, nodata: float | None = None) -> Path:
    """Crop and mask a raster to the country outline, keeping its native CRS."""
    import rasterio
    from rasterio.mask import mask as rio_mask

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(src_path) as src:
        shapes = country.to_crs(src.crs).geometry.values
        arr, transform = rio_mask(src, shapes, crop=True, filled=True,
                                  nodata=nodata if nodata is not None else src.nodata)
        meta = src.meta.copy()
        meta.update(height=arr.shape[1], width=arr.shape[2], transform=transform,
                    compress="deflate")
        if nodata is not None:
            meta["nodata"] = nodata
        with rasterio.open(dest, "w", **meta) as dst:
            dst.write(arr)
    return dest


def reproject_raster(src_path: Path | str, dest: Path | str,
                     dst_crs: str = C.CRS_EQUAL_AREA,
                     *, resolution: float | None = None) -> Path:
    """Reproject a raster, e.g. to the metric equal-area CRS before slope work."""
    import rasterio
    from rasterio.warp import calculate_default_transform, reproject, Resampling

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(src_path) as src:
        transform, width, height = calculate_default_transform(
            src.crs, dst_crs, src.width, src.height, *src.bounds,
            resolution=resolution)
        meta = src.meta.copy()
        meta.update(crs=dst_crs, transform=transform, width=width,
                    height=height, compress="deflate")
        with rasterio.open(dest, "w", **meta) as dst:
            for b in range(1, src.count + 1):
                reproject(source=rasterio.band(src, b),
                          destination=rasterio.band(dst, b),
                          src_transform=src.transform, src_crs=src.crs,
                          dst_transform=transform, dst_crs=dst_crs,
                          resampling=Resampling.bilinear)
    return dest


def read_raster(path: Path | str, band: int = 1):
    """Return (array as float with nodata as NaN, rasterio dataset profile, bounds)."""
    import rasterio

    with rasterio.open(path) as src:
        arr = src.read(band).astype("float64")
        if src.nodata is not None:
            arr[arr == src.nodata] = np.nan
        return arr, src.profile, src.bounds


def sample_at_points(path: Path | str, points: gpd.GeoDataFrame,
                     *, band: int = 1, name: str = "value") -> pd.Series:
    """Nearest-pixel raster value at each point. NaN where nodata or off-grid."""
    import rasterio

    with rasterio.open(path) as src:
        pts = points.to_crs(src.crs)
        coords = [(geom.x, geom.y) for geom in pts.geometry]
        vals = [v[0] for v in src.sample(coords, indexes=band)]
        nodata = src.nodata
    out = pd.Series(np.asarray(vals, dtype="float64"), index=points.index, name=name)
    if nodata is not None:
        out = out.mask(out == nodata)
    return out


def zonal_sum(path: Path | str, polygons: gpd.GeoDataFrame,
              *, name: str = "sum", all_touched: bool = False) -> pd.Series:
    """Sum raster pixel values inside each polygon.

    Correct for population COUNT rasters (WorldPop `_ppp_` products), where a
    pixel value is people per pixel. For a density raster you would multiply by
    pixel area instead; for a continuous field you would average.

    Edge pixels are included whole, so for 100 m pixels inside a 5 km buffer
    expect roughly a 1-2 % boundary effect.
    """
    import rasterio
    from rasterio.mask import mask as rio_mask

    out: list[float] = []
    with rasterio.open(path) as src:
        polys = polygons.to_crs(src.crs)
        for geom in polys.geometry:
            if geom is None or geom.is_empty:
                out.append(np.nan)
                continue
            try:
                arr, _ = rio_mask(src, [geom], crop=True, filled=True,
                                  all_touched=all_touched)
            except ValueError:            # polygon entirely outside the raster
                out.append(np.nan)
                continue
            a = arr[0].astype("float64")
            if src.nodata is not None:
                a[a == src.nodata] = np.nan
            a[a < 0] = np.nan             # WorldPop uses large negative nodata
            out.append(float(np.nansum(a)))
    return pd.Series(out, index=polygons.index, name=name)


def slope_degrees(dem_path: Path | str, dest: Path | str) -> Path:
    """Slope in degrees from a DEM already in a metric CRS.

    Reproject the DEM to `config.CRS_EQUAL_AREA` first. Computing slope on a
    Web Mercator DEM overstates it by 1/cos(latitude), and on a degree-based
    DEM the result is meaningless.
    """
    import rasterio

    with rasterio.open(dem_path) as src:
        if src.crs is None or src.crs.is_geographic:
            raise ValueError("DEM must be in a projected metric CRS; "
                             "run reproject_raster() first")
        z = src.read(1).astype("float64")
        if src.nodata is not None:
            z[z == src.nodata] = np.nan
        xres, yres = abs(src.transform.a), abs(src.transform.e)
        meta = src.meta.copy()

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        dzdy, dzdx = np.gradient(z, yres, xres)
    slope = np.degrees(np.arctan(np.hypot(dzdx, dzdy)))

    meta.update(dtype="float32", count=1, nodata=-9999.0, compress="deflate")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(dest, "w", **meta) as dst:
        dst.write(np.nan_to_num(slope, nan=-9999.0).astype("float32"), 1)
    return dest


def hillshade(z: np.ndarray, *, azimuth: float = 315.0, altitude: float = 45.0,
              xres: float = 1.0, yres: float = 1.0,
              z_factor: float = 1.0) -> np.ndarray:
    """Standard Horn hillshade in 0-1, for shading a terrain map."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        dzdy, dzdx = np.gradient(z * z_factor, yres, xres)
    slope = np.arctan(np.hypot(dzdx, dzdy))
    aspect = np.arctan2(-dzdx, dzdy)
    az, alt = np.radians(360.0 - azimuth + 90.0), np.radians(altitude)
    shaded = (np.sin(alt) * np.cos(slope)
              + np.cos(alt) * np.sin(slope) * np.cos(az - aspect))
    return np.clip((shaded + 1) / 2, 0, 1)


def worldclim_monthly_at_points(tif_dir: Path | str, points: gpd.GeoDataFrame,
                                *, prefix: str) -> pd.DataFrame:
    """12 monthly WorldClim values per point, as columns m01..m12.

    `prefix` is e.g. 'wc2.1_2.5m_prec' or 'wc2.1_2.5m_tavg'.
    """
    tif_dir = Path(tif_dir)
    cols = {}
    for m in range(1, 13):
        hits = sorted(tif_dir.glob(f"{prefix}_{m:02d}.tif"))
        if not hits:
            continue
        cols[f"m{m:02d}"] = sample_at_points(hits[0], points, name=f"m{m:02d}")
    if not cols:
        raise FileNotFoundError(f"no {prefix}_MM.tif files in {tif_dir}")
    return pd.DataFrame(cols, index=points.index)


def ipc_at_points(ipc: gpd.GeoDataFrame, points: gpd.GeoDataFrame,
                  *, phase_col: str | None = None) -> pd.Series:
    """IPC acute food insecurity phase at each market, by spatial join.

    FEWS NET names the phase column differently between vintages (CS, ML1, ML2,
    overall_phase...), so the column is auto-detected unless given.
    """
    if phase_col is None:
        for cand in ("CS", "overall_phase", "ipc_phase", "ML1", "phase"):
            if cand in ipc.columns:
                phase_col = cand
                break
    if phase_col is None:
        raise KeyError(f"no phase column found in {list(ipc.columns)}")
    joined = gpd.sjoin(points.to_crs(C.CRS_WGS84),
                       ipc.to_crs(C.CRS_WGS84)[[phase_col, "geometry"]],
                       how="left", predicate="within")
    s = joined[phase_col].groupby(level=0).first()
    return s.reindex(points.index).rename("ipc_phase")
