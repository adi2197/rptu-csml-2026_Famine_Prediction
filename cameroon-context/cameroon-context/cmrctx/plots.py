"""One figure per theme, plus a combined overview.

Every function takes whatever layers exist and skips what is missing, so a
partial download still produces the figures it can. Each returns the matplotlib
Figure and, when given `out`, saves a PNG.
"""
from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import BoundaryNorm, LogNorm, Normalize
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from . import config as C
from . import layers as L
from . import palette as P

plt.rcParams.update(P.mpl_style())


# ==========================================================================
# shared helpers
# ==========================================================================
def _basemap(ax, country: gpd.GeoDataFrame,
             adm1: gpd.GeoDataFrame | None = None, *, labels: bool = False):
    """Country outline, optional regions, no axis furniture."""
    if adm1 is not None:
        adm1.plot(ax=ax, facecolor="none", edgecolor=P.INK_MUTED,
                  linewidth=0.5, zorder=4)
        if labels:
            for _, r in adm1.iterrows():
                c = r.geometry.representative_point()
                ax.annotate(r.get("name", ""), (c.x, c.y), fontsize=7,
                            ha="center", color=P.INK_2, zorder=6)
    country.boundary.plot(ax=ax, edgecolor=P.INK, linewidth=1.1, zorder=5)
    ax.set_axis_off()
    return ax


def _markets(ax, markets: gpd.GeoDataFrame, *, size: float = 16,
             color: str | None = None, label: str = "RTFP market"):
    markets.to_crs(C.CRS_WGS84).plot(
        ax=ax, color=color or P.MARKET, markersize=size,
        edgecolor=P.MARKET_EDGE, linewidth=0.5, zorder=7)
    return Line2D([], [], marker="o", linestyle="none", markersize=5,
                  markerfacecolor=color or P.MARKET,
                  markeredgecolor=P.MARKET_EDGE, label=label)


def _raster_4326(path: Path | str) -> Path:
    """Cached copy of a raster in EPSG:4326, so it overlays the vector layers."""
    import rasterio

    path = Path(path)
    with rasterio.open(path) as src:
        if src.crs and src.crs.to_epsg() == 4326:
            return path
    dest = C.CACHE / "display" / f"{path.stem}_4326.tif"
    if dest.exists():
        return dest
    return L.reproject_raster(path, dest, dst_crs="EPSG:4326")


def _country_mask(shape, transform, country) -> np.ndarray:
    """True where a pixel falls OUTSIDE the country, for masking display rasters.

    Without this, a windowed or hillshaded raster paints its full rectangle and
    the map bleeds into Nigeria, Chad and the Atlantic.
    """
    from rasterio.features import geometry_mask

    return geometry_mask([country.to_crs(C.CRS_WGS84).union_all()],
                         out_shape=shape, transform=transform, invert=False)


def _show(ax, path: Path | str, *, cmap, norm, zorder=2, alpha=1.0):
    """imshow a raster with its geographic extent."""
    arr, _, bounds = L.read_raster(_raster_4326(path))
    im = ax.imshow(arr, cmap=cmap, norm=norm, alpha=alpha, zorder=zorder,
                   extent=(bounds.left, bounds.right, bounds.bottom, bounds.top),
                   interpolation="nearest", origin="upper")
    return im, arr


def _cbar(fig, ax, im, label: str):
    cb = fig.colorbar(im, ax=ax, fraction=0.035, pad=0.02)
    cb.set_label(label, fontsize=9, color=P.INK_2)
    cb.outline.set_visible(False)
    cb.ax.tick_params(labelsize=8, color=P.GRID, labelcolor=P.INK_MUTED)
    return cb


def _save(fig, out: Path | str | None):
    if out:
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out, dpi=150, bbox_inches="tight", facecolor=P.SURFACE)
        print(f"  wrote {out}")
    return fig


# ==========================================================================
# 1. population distribution
# ==========================================================================
def plot_population(population_tif, country, adm1=None, markets=None,
                    *, out=None):
    """Population count per pixel, log-scaled.

    Population is log-scaled because it spans five orders of magnitude between
    empty forest and central Douala; on a linear ramp the whole country reads
    as zero and only two cities are visible.
    """
    fig, ax = plt.subplots(figsize=(7.5, 9))
    arr, _, _ = L.read_raster(_raster_4326(population_tif))
    finite = arr[np.isfinite(arr) & (arr > 0)]
    vmax = float(np.nanpercentile(finite, 99.9)) if finite.size else 1.0
    norm = LogNorm(vmin=max(finite.min(), 0.1) if finite.size else 0.1,
                   vmax=max(vmax, 1.0))
    im, _ = _show(ax, population_tif, cmap=P.SEQ_BLUE, norm=norm)
    _basemap(ax, country, adm1)
    handles = []
    if markets is not None:
        handles.append(_markets(ax, markets))
    _cbar(fig, ax, im, "people per pixel (log)")
    total = float(np.nansum(np.where(arr > 0, arr, 0)))
    ax.set_title(f"Cameroon population distribution\n"
                 f"{total/1e6:.1f} million people", loc="left")
    if handles:
        ax.legend(handles=handles, loc="lower left")
    return _save(fig, out)


# ==========================================================================
# 2. food security
# ==========================================================================
def plot_food_security(ipc, country, adm1=None, markets=None,
                       *, phase_col=None, out=None):
    """IPC acute food insecurity phase, in the official IPC colours."""
    if phase_col is None:
        for cand in ("CS", "overall_phase", "ipc_phase", "ML1", "phase"):
            if cand in ipc.columns:
                phase_col = cand
                break
    if phase_col is None:
        raise KeyError(f"no IPC phase column in {list(ipc.columns)}")

    g = ipc.to_crs(C.CRS_WGS84).copy()
    g["_phase"] = pd.to_numeric(g[phase_col], errors="coerce")
    g = g[g["_phase"].between(1, 5)]

    fig, ax = plt.subplots(figsize=(7.5, 9))
    for phase, colour in P.IPC_PHASE.items():
        sub = g[g["_phase"] == phase]
        if len(sub):
            sub.plot(ax=ax, facecolor=colour, edgecolor=P.SURFACE,
                     linewidth=0.4, zorder=2)
    _basemap(ax, country, adm1)
    handles = [Patch(facecolor=P.IPC_PHASE[p], edgecolor=P.INK_MUTED,
                     linewidth=0.4, label=P.IPC_LABEL[p])
               for p in sorted(P.IPC_PHASE) if (g["_phase"] == p).any()]
    if markets is not None:
        handles.append(_markets(ax, markets, color=P.INK))
    ax.legend(handles=handles, loc="lower left", title="IPC phase",
              title_fontsize=8.5)
    ax.set_title("Acute food insecurity (IPC phase classification)", loc="left")
    return _save(fig, out)


def plot_food_security_fallback(markets_table, country, adm1=None, *, out=None):
    """When IPC is unavailable: price level per market as a food-access proxy.

    This is a weaker signal than IPC -- a price index says what food costs, not
    whether people can get it -- so it is labelled as a proxy, not as IPC.
    """
    col = next((c for c in ("fpi_mean", "inflation_mean") if c in markets_table), None)
    if col is None:
        raise KeyError("need fpi_mean or inflation_mean in the market table")
    g = gpd.GeoDataFrame(markets_table,
                         geometry=gpd.points_from_xy(markets_table.lon,
                                                     markets_table.lat),
                         crs=C.CRS_WGS84)
    fig, ax = plt.subplots(figsize=(7.5, 9))
    _basemap(ax, country, adm1)
    sc = ax.scatter(g.geometry.x, g.geometry.y, c=g[col], cmap=P.SEQ_ORANGE,
                    s=52, edgecolor=P.SURFACE, linewidth=0.6, zorder=7)
    _cbar(fig, ax, sc, col)
    ax.set_title("Food price level by market (proxy for food access)\n"
                 "IPC phase data unavailable", loc="left")
    return _save(fig, out)


# ==========================================================================
# 3. terrain and elevation
# ==========================================================================
def plot_terrain(dem_tif, country, adm1=None, markets=None, *, out=None):
    """Elevation with a hillshade underneath, so relief is readable."""
    fig, ax = plt.subplots(figsize=(7.5, 9))
    arr, prof, bounds = L.read_raster(_raster_4326(dem_tif))
    extent = (bounds.left, bounds.right, bounds.bottom, bounds.top)

    # cell size in metres, roughly, for a sensible vertical exaggeration
    yres_m = abs(prof["transform"].e) * 111_320
    xres_m = abs(prof["transform"].a) * 111_320 * np.cos(np.radians(7.4))
    hs = L.hillshade(np.nan_to_num(arr, nan=0.0), xres=xres_m, yres=yres_m,
                     z_factor=4.0)
    outside = _country_mask(arr.shape, prof["transform"], country)
    hs = np.ma.masked_where(outside, hs)

    # Elevation carries magnitude on a single warm hue at full opacity; the
    # hillshade goes ON TOP at low alpha as pure relief. The other way round --
    # a grey ramp over a grey hillshade -- puts both signals in the same
    # channel and the result reads as mud.
    finite = arr[np.isfinite(arr)]
    norm = Normalize(vmin=float(np.nanpercentile(finite, 1)) if finite.size else 0,
                     vmax=float(np.nanpercentile(finite, 99)) if finite.size else 1)
    im = ax.imshow(np.ma.masked_invalid(arr), cmap=P.SEQ_ORANGE, norm=norm,
                   extent=extent, origin="upper", zorder=2,
                   interpolation="bilinear")
    ax.imshow(hs, cmap="gray", extent=extent, origin="upper", alpha=0.32,
              zorder=3, interpolation="bilinear")
    _basemap(ax, country, adm1)
    handles = []
    if markets is not None:
        # Markets are red everywhere else, but red on a warm ramp is the one
        # place that separation fails; near-black with a white ring reads on
        # every step of it.
        handles.append(_markets(ax, markets, color=P.INK))
    _cbar(fig, ax, im, "elevation (m)")
    if finite.size:
        ax.set_title(f"Terrain and elevation\n"
                     f"{finite.min():,.0f}-{finite.max():,.0f} m, "
                     f"mean {finite.mean():,.0f} m", loc="left")
    if handles:
        ax.legend(handles=handles, loc="lower left")
    return _save(fig, out)


def plot_slope(slope_tif, country, adm1=None, *, out=None):
    """Slope in degrees -- the terrain variable that actually limits farming."""
    fig, ax = plt.subplots(figsize=(7.5, 9))
    arr, _, bounds = L.read_raster(_raster_4326(slope_tif))
    arr = np.where(arr <= -9000, np.nan, arr)
    bounds_deg = [0, 2, 5, 10, 20, 30, 90]
    norm = BoundaryNorm(bounds_deg, P.SEQ_GREY.N)
    im = ax.imshow(np.ma.masked_invalid(arr), cmap=P.SEQ_GREY, norm=norm,
                   extent=(bounds.left, bounds.right, bounds.bottom, bounds.top),
                   origin="upper", zorder=2, interpolation="nearest")
    _basemap(ax, country, adm1)
    cb = _cbar(fig, ax, im, "slope (degrees)")
    cb.set_ticks(bounds_deg)
    ax.set_title("Slope", loc="left")
    return _save(fig, out)


# ==========================================================================
# 4. water resources
# ==========================================================================
def plot_water(water: dict[str, gpd.GeoDataFrame], country, adm1=None,
               markets=None, *, out=None):
    """Rivers, lakes and the markets' distance to the nearest of them."""
    fig, ax = plt.subplots(figsize=(7.5, 9))
    _basemap(ax, country, adm1)
    handles = []

    if "lakes" in water:
        water["lakes"].plot(ax=ax, facecolor=P.WATER_FILL,
                            edgecolor=P.WATER_LINE, linewidth=0.5, zorder=3)
        handles.append(Patch(facecolor=P.WATER_FILL, edgecolor=P.WATER_LINE,
                             label="lakes and reservoirs"))
    if "osm" in water:
        osm = water["osm"]
        lines = osm[osm.geometry.geom_type.isin(["LineString", "MultiLineString"])]
        polys = osm[osm.geometry.geom_type.isin(["Polygon", "MultiPolygon"])]
        if len(polys):
            polys.plot(ax=ax, facecolor=P.WATER_FILL, edgecolor="none", zorder=3)
        if len(lines):
            lines.plot(ax=ax, color=P.WATER_LINE, linewidth=0.35, alpha=0.8,
                       zorder=3)
            handles.append(Line2D([], [], color=P.WATER_LINE, linewidth=1.2,
                                  label="OSM waterways"))
    if "rivers" in water:
        water["rivers"].plot(ax=ax, color=P.WATER_LINE, linewidth=1.6, zorder=4)
        handles.append(Line2D([], [], color=P.WATER_LINE, linewidth=1.8,
                              label="major rivers"))
        for _, r in water["rivers"].iterrows():
            nm = r.get("name")
            if not nm or r.geometry.is_empty:
                continue
            pt = r.geometry.interpolate(0.5, normalized=True)
            ax.annotate(nm, (pt.x, pt.y), fontsize=6.5, color=P.WATER_LINE,
                        ha="center", zorder=8)

    if markets is not None:
        handles.append(_markets(ax, markets))
    if handles:
        ax.legend(handles=handles, loc="lower left")
    ax.set_title("Surface water resources", loc="left")
    return _save(fig, out)


# ==========================================================================
# 5. climate
# ==========================================================================
def plot_climate(prec_dir=None, tavg_dir=None, country=None, adm1=None,
                 markets=None, *, out=None):
    """Annual rainfall and mean temperature side by side.

    Two separate single-hue panels rather than one two-colour map: rainfall and
    temperature are different measures on different scales, and overlaying them
    would be the dual-axis mistake in map form.
    """
    import rasterio

    panels = []
    if prec_dir is not None and Path(prec_dir).exists():
        tifs = sorted(Path(prec_dir).glob("wc2.1_*_prec_*.tif"))
        if tifs:
            panels.append(("prec", tifs, P.SEQ_BLUE, "annual rainfall (mm)"))
    if tavg_dir is not None and Path(tavg_dir).exists():
        tifs = sorted(Path(tavg_dir).glob("wc2.1_*_tavg_*.tif"))
        if tifs:
            panels.append(("tavg", tifs, P.SEQ_ORANGE, "mean temperature (C)"))
    if not panels:
        raise FileNotFoundError("no WorldClim rasters found")

    fig, axes = plt.subplots(1, len(panels), figsize=(6.6 * len(panels), 8.4))
    axes = np.atleast_1d(axes)

    for ax, (kind, tifs, cmap, label) in zip(axes, panels):
        stack = []
        for t in tifs:
            with rasterio.open(t) as src:
                win = src.window(*country.total_bounds)
                a = src.read(1, window=win, boundless=True,
                             fill_value=src.nodata if src.nodata else np.nan)
                a = a.astype("float64")
                if src.nodata is not None:
                    a[a == src.nodata] = np.nan
                tr = src.window_transform(win)
            stack.append(a)
        arr = np.nansum(stack, axis=0) if kind == "prec" else np.nanmean(stack, axis=0)
        arr[~np.isfinite(arr)] = np.nan
        arr[_country_mask(arr.shape, tr, country)] = np.nan
        h, w = arr.shape
        ext = (tr.c, tr.c + w * tr.a, tr.f + h * tr.e, tr.f)

        mask = gpd.GeoSeries([country.union_all()], crs=C.CRS_WGS84)
        finite = arr[np.isfinite(arr)]
        norm = Normalize(vmin=float(np.nanpercentile(finite, 2)),
                         vmax=float(np.nanpercentile(finite, 98)))
        im = ax.imshow(np.ma.masked_invalid(arr), cmap=cmap, norm=norm,
                       extent=ext, origin="upper", zorder=2,
                       interpolation="bilinear")
        mask.boundary.plot(ax=ax, edgecolor=P.INK, linewidth=1.1, zorder=5)
        if adm1 is not None:
            adm1.plot(ax=ax, facecolor="none", edgecolor=P.INK_MUTED,
                      linewidth=0.5, zorder=4)
        if markets is not None:
            _markets(ax, markets, size=11)
        ax.set_xlim(country.total_bounds[0], country.total_bounds[2])
        ax.set_ylim(country.total_bounds[1], country.total_bounds[3])
        ax.set_axis_off()
        ax.set_title("rainfall" if kind == "prec" else "temperature", loc="left")
        _cbar(fig, ax, im, label)

    fig.suptitle("Climate normals, WorldClim 2.1 (1970-2000)", x=0.08,
                 ha="left", fontsize=12, color=P.INK)
    return _save(fig, out)


def plot_rainfall_seasonality(prec_at_markets: pd.DataFrame,
                              market_names: pd.Series,
                              *, highlight: list[str] | None = None, out=None):
    """Monthly rainfall curve per market, with a few named for reference.

    All markets are drawn as a faint ensemble; at most three are highlighted and
    directly labelled, because a legend with 83 entries is not a legend.
    """
    fig, ax = plt.subplots(figsize=(8.2, 4.6))
    months = np.arange(1, 13)
    vals = prec_at_markets.to_numpy(dtype="float64")

    for row in vals:
        ax.plot(months, row, color=P.GREY_STEPS[2], linewidth=0.8, alpha=0.55,
                zorder=2)
    med = np.nanmedian(vals, axis=0)
    ax.plot(months, med, color=P.INK, linewidth=2.4, zorder=5)
    ax.annotate("national median", (12, med[-1]), xytext=(4, 2),
                textcoords="offset points", fontsize=8.5, color=P.INK,
                va="bottom")

    highlight = (highlight or [])[:3]
    for i, nm in enumerate(highlight):
        hits = np.flatnonzero(market_names.values == nm)
        if not hits.size:
            continue
        row = vals[hits[0]]
        colour = P.CATEGORICAL[i]
        ax.plot(months, row, color=colour, linewidth=2.2, zorder=6)
        ax.annotate(nm, (12, row[-1]), xytext=(4, 0),
                    textcoords="offset points", fontsize=8.5, color=colour,
                    va="center")

    ax.set_xticks(months)
    ax.set_xticklabels(list("JFMAMJJASOND"))
    ax.set_xlabel("month")
    ax.set_ylabel("rainfall (mm)")
    ax.set_xlim(0.7, 13.6)
    ax.set_title(f"Rainfall seasonality at {len(vals)} markets", loc="left")
    ax.spines[["top", "right"]].set_visible(False)
    return _save(fig, out)


# ==========================================================================
# 6. market coverage
# ==========================================================================
def plot_coverage(markets, country, adm1=None, *,
                  radii_m=(5_000, 10_000, 25_000), out=None):
    """Catchment map at the 5 km radius, plus coverage at wider radii."""
    fig = plt.figure(figsize=(12.4, 8.6))
    gs = fig.add_gridspec(2, 2, width_ratios=[1.15, 1], height_ratios=[1.3, 1],
                          wspace=0.12, hspace=0.3)
    ax_map = fig.add_subplot(gs[:, 0])
    ax_bar = fig.add_subplot(gs[0, 1])
    ax_reg = fig.add_subplot(gs[1, 1])

    summ = L.coverage_summary(markets, country, C.MARKET_RADIUS_M)
    _basemap(ax_map, country, adm1)
    gpd.GeoSeries([summ["geometry"]], crs=C.CRS_EQUAL_AREA).to_crs(C.CRS_WGS84)\
       .plot(ax=ax_map, facecolor=P.MARKET, edgecolor=P.MARKET, linewidth=1.6,
             alpha=0.75, zorder=3)
    _markets(ax_map, markets, size=7, color=P.INK)
    ax_map.set_title(
        f"{C.MARKET_RADIUS_M//1000} km market catchments\n"
        f"{summ['covered_km2']:,.0f} of {summ['country_km2']:,.0f} km2 "
        f"({summ['pct_covered']:.2f}%)", loc="left")

    rows = [L.coverage_summary(markets, country, r) for r in radii_m]
    labels = [f"{r//1000} km" for r in radii_m]
    pcts = [r["pct_covered"] for r in rows]
    bars = ax_bar.bar(labels, pcts, color=P.CATEGORICAL[0], width=0.6)
    for b, v in zip(bars, pcts):
        ax_bar.annotate(f"{v:.1f}%", (b.get_x() + b.get_width() / 2, v),
                        xytext=(0, 3), textcoords="offset points",
                        ha="center", fontsize=8.5, color=P.INK)
    ax_bar.set_ylabel("% of Cameroon covered")
    ax_bar.set_title("Coverage by service radius", loc="left")
    ax_bar.set_ylim(0, max(pcts) * 1.25)
    ax_bar.spines[["top", "right"]].set_visible(False)
    ax_bar.grid(axis="x", visible=False)

    if adm1 is not None:
        from .analyze import region_coverage
        name_col = "name" if "name" in adm1.columns else adm1.columns[0]
        tbl = region_coverage(markets, adm1, summ["geometry"], name_col=name_col)
        tbl = tbl.sort_values("pct_covered")
        ax_reg.barh(tbl.index, tbl["pct_covered"], color=P.CATEGORICAL[1],
                    height=0.65)
        ax_reg.set_xlabel("% of region within 5 km of a market")
        ax_reg.set_title("Coverage by region", loc="left")
        ax_reg.tick_params(labelsize=7.5)
        ax_reg.spines[["top", "right"]].set_visible(False)
        ax_reg.grid(axis="y", visible=False)

    return _save(fig, out)


# ==========================================================================
# 7. overview panel
# ==========================================================================
def plot_overview(country, adm1=None, markets=None, *, population_tif=None,
                  dem_tif=None, water=None, ipc=None, prec_dir=None,
                  out=None):
    """All available themes on one sheet, for orientation."""
    import rasterio

    specs = []
    if population_tif and Path(population_tif).exists():
        specs.append("population")
    if ipc is not None and len(ipc):
        specs.append("food security")
    if dem_tif and Path(dem_tif).exists():
        specs.append("terrain")
    if water:
        specs.append("water")
    if prec_dir and Path(prec_dir).exists():
        specs.append("rainfall")
    specs.append("markets")

    ncol = min(3, len(specs))
    nrow = int(np.ceil(len(specs) / ncol))
    fig, axes = plt.subplots(nrow, ncol, figsize=(4.6 * ncol, 5.6 * nrow))
    axes = np.atleast_1d(axes).ravel()

    for ax, kind in zip(axes, specs):
        _basemap(ax, country, adm1)
        if kind == "population":
            arr, _, _ = L.read_raster(_raster_4326(population_tif))
            f = arr[np.isfinite(arr) & (arr > 0)]
            if f.size:
                _show(ax, population_tif, cmap=P.SEQ_BLUE,
                      norm=LogNorm(vmin=max(f.min(), 0.1),
                                   vmax=float(np.nanpercentile(f, 99.9))))
        elif kind == "food security":
            g = ipc.to_crs(C.CRS_WGS84).copy()
            pc = next((c for c in ("CS", "overall_phase", "ipc_phase", "ML1",
                                   "phase") if c in g.columns), None)
            if pc:
                g["_p"] = pd.to_numeric(g[pc], errors="coerce")
                for ph, col in P.IPC_PHASE.items():
                    sub = g[g["_p"] == ph]
                    if len(sub):
                        sub.plot(ax=ax, facecolor=col, edgecolor="none", zorder=2)
        elif kind == "terrain":
            arr, prof, bounds = L.read_raster(_raster_4326(dem_tif))
            ext = (bounds.left, bounds.right, bounds.bottom, bounds.top)
            hs = L.hillshade(np.nan_to_num(arr, nan=0.0),
                             xres=abs(prof["transform"].a) * 110_000,
                             yres=abs(prof["transform"].e) * 110_000, z_factor=4)
            outside = _country_mask(arr.shape, prof["transform"], country)
            f = arr[np.isfinite(arr)]
            if f.size:
                ax.imshow(np.ma.masked_invalid(arr), cmap=P.SEQ_ORANGE,
                          norm=Normalize(float(np.nanpercentile(f, 1)),
                                         float(np.nanpercentile(f, 99))),
                          extent=ext, origin="upper", zorder=2)
            ax.imshow(np.ma.masked_where(outside, hs), cmap="gray", extent=ext,
                      origin="upper", alpha=0.32, zorder=3)
        elif kind == "water":
            if "lakes" in water:
                water["lakes"].plot(ax=ax, facecolor=P.WATER_FILL,
                                    edgecolor="none", zorder=3)
            if "osm" in water:
                water["osm"].plot(ax=ax, color=P.WATER_LINE, linewidth=0.3,
                                  alpha=0.8, zorder=3)
            if "rivers" in water:
                water["rivers"].plot(ax=ax, color=P.WATER_LINE, linewidth=1.3,
                                     zorder=4)
        elif kind == "rainfall":
            tifs = sorted(Path(prec_dir).glob("wc2.1_*_prec_*.tif"))
            stack, tr = [], None
            for t in tifs:
                with rasterio.open(t) as src:
                    win = src.window(*country.total_bounds)
                    a = src.read(1, window=win, boundless=True,
                                 fill_value=np.nan).astype("float64")
                    if src.nodata is not None:
                        a[a == src.nodata] = np.nan
                    tr = src.window_transform(win)
                stack.append(a)
            if stack:
                arr = np.nansum(stack, axis=0)
                arr[_country_mask(arr.shape, tr, country)] = np.nan
                h, w = arr.shape
                f = arr[np.isfinite(arr) & (arr > 0)]
                ax.imshow(np.ma.masked_invalid(np.where(arr > 0, arr, np.nan)),
                          cmap=P.SEQ_BLUE,
                          norm=Normalize(float(np.nanpercentile(f, 2)),
                                         float(np.nanpercentile(f, 98))),
                          extent=(tr.c, tr.c + w * tr.a, tr.f + h * tr.e, tr.f),
                          origin="upper", zorder=2)
        if markets is not None:
            _markets(ax, markets, size=9 if kind != "markets" else 20,
                     color=P.INK if kind in ("terrain", "food security") else None)
        ax.set_xlim(country.total_bounds[0] - 0.2, country.total_bounds[2] + 0.2)
        ax.set_ylim(country.total_bounds[1] - 0.2, country.total_bounds[3] + 0.2)
        ax.set_title(kind, loc="left", fontsize=11)

    for ax in axes[len(specs):]:
        ax.set_axis_off()
    fig.suptitle("Cameroon: geospatial context for the RTFP market panel",
                 x=0.07, ha="left", fontsize=13, color=P.INK)
    return _save(fig, out)


# ==========================================================================
# 8. the market table as charts
# ==========================================================================
def plot_market_profiles(table: pd.DataFrame, *, out=None):
    """Distributions of the context variables actually assembled.

    Each panel is one variable's distribution across markets -- the quickest way
    to see whether a column downloaded sensibly before you model on it.
    """
    candidates = [
        ("elev_m", "elevation (m)"),
        ("slope_deg", "slope (deg)"),
        ("pop_5km", "population within 5 km"),
        ("dist_water_km", "distance to water (km)"),
        ("prec_annual_mm", "annual rainfall (mm)"),
        ("tavg_c", "mean temperature (C)"),
        ("nearest_mkt_km", "nearest other market (km)"),
        ("dist_douala_km", "distance to Douala (km)"),
    ]
    present = [(c, lab) for c, lab in candidates
               if c in table.columns and table[c].notna().any()]
    if not present:
        raise ValueError("market table has none of the context columns")

    ncol = min(4, len(present))
    nrow = int(np.ceil(len(present) / ncol))
    fig, axes = plt.subplots(nrow, ncol, figsize=(3.5 * ncol, 2.7 * nrow))
    axes = np.atleast_1d(axes).ravel()

    for ax, (col, lab) in zip(axes, present):
        v = table[col].dropna().to_numpy(dtype="float64")
        logy = col.startswith("pop_") and v.max() > 0 and v.min() >= 0
        ax.hist(np.log10(v + 1) if logy else v, bins=18,
                color=P.CATEGORICAL[0], edgecolor=P.SURFACE, linewidth=0.8)
        ax.set_xlabel(f"log10 {lab}" if logy else lab)
        ax.set_ylabel("markets")
        med = np.median(v)
        ax.axvline(np.log10(med + 1) if logy else med, color=P.CATEGORICAL[1],
                   linewidth=1.8, zorder=5)
        ax.annotate(f"median {med:,.0f}", (0.97, 0.9), xycoords="axes fraction",
                    ha="right", fontsize=7.5, color=P.CATEGORICAL[1])
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="x", visible=False)

    for ax in axes[len(present):]:
        ax.set_axis_off()
    fig.suptitle("Market context variables", x=0.02, ha="left", fontsize=12,
                 color=P.INK)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    return _save(fig, out)
