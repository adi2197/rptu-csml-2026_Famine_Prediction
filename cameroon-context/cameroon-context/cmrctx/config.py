"""Project configuration: area of interest, projections, paths, source registry."""
from __future__ import annotations

from pathlib import Path

# --------------------------------------------------------------------------
# Area of interest
# --------------------------------------------------------------------------
COUNTRY_ISO3 = "CMR"
COUNTRY_NAME = "Cameroon"

# Generous bounding box (minx, miny, maxx, maxy) in EPSG:4326.
# Cameroon's true extent is about 8.49E-16.19E, 1.65N-13.08N; padded by ~0.5 deg
# so buffers and neighbouring-country context are not clipped at the edge.
BBOX = (8.0, 1.0, 16.8, 13.6)

# Lambert Azimuthal Equal Area centred on Cameroon.
# Equal-area, so polygon areas in m^2 are correct, and radial distance from the
# centre is true -- a 5 km buffer is accurate to a few metres anywhere inland.
# Use this for every area measurement, buffer and distance calculation.
# Never buffer or measure area in EPSG:4326 (degrees) or EPSG:3857 (inflated).
CRS_EQUAL_AREA = (
    "+proj=laea +lat_0=7.37 +lon_0=12.35 +x_0=0 +y_0=0 "
    "+datum=WGS84 +units=m +no_defs"
)
CRS_WGS84 = "EPSG:4326"

# Service radius used for market catchments, in metres.
MARKET_RADIUS_M = 5_000
# Extra radii reported alongside it, for market-access comparisons.
EXTRA_RADII_M = (10_000, 25_000)

# --------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"          # raw downloads, cached
CACHE = ROOT / "data" / "_cache"
OUT = ROOT / "outputs"        # figures and tables
for _p in (DATA, CACHE, OUT):
    _p.mkdir(parents=True, exist_ok=True)

# --------------------------------------------------------------------------
# Source registry
# --------------------------------------------------------------------------
# `verified` records whether the endpoint was reachable from the sandbox this
# project was written in. That sandbox only allowed GitHub, so most entries are
# False -- meaning UNTESTED, not broken. Run `python -m cmrctx.check_sources`
# from a normal network connection to see which are actually live for you.
#
# `kind`:   "file"  - direct download
#           "api"   - queried programmatically, URL discovered at runtime
#           "tiles" - many small tiles mosaicked together
SOURCES: dict[str, dict] = {
    # ---------------- boundaries ------------------------------------------
    "admin": {
        "theme": "boundaries",
        "title": "geoBoundaries CMR ADM0-ADM2",
        "kind": "file",
        "url": (
            "https://media.githubusercontent.com/media/wmgeolab/geoBoundaries"
            "/main/releaseData/gbOpen/CMR/{level}/geoBoundaries-CMR-{level}.geojson"
        ),
        "licence": "CC-BY 4.0",
        "needs_key": False,
        "approx_mb": 1,
        "verified": True,
    },
    # ---------------- population -----------------------------------------
    "worldpop": {
        "theme": "population",
        "title": "WorldPop constrained population count, 100 m",
        "kind": "file",
        # Canonical WorldPop layout. If this 404s, check_sources falls back to
        # HDX discovery, which asks the catalogue for the current URL.
        "url": (
            "https://data.worldpop.org/GIS/Population/Global_2000_2020_Constrained"
            "/2020/BSGM/CMR/cmr_ppp_2020_constrained.tif"
        ),
        "hdx_query": "worldpop population counts cameroon",
        "licence": "CC-BY 4.0",
        "needs_key": False,
        "approx_mb": 120,
        "verified": False,
    },
    "kontur": {
        "theme": "population",
        "title": "Kontur population, H3 hexagons (GeoPackage)",
        "kind": "api",
        "hdx_query": "kontur population cameroon",
        "licence": "CC-BY 4.0 / ODbL",
        "needs_key": False,
        "approx_mb": 40,
        "verified": False,
    },
    # ---------------- food security ---------------------------------------
    "fewsnet_ipc": {
        "theme": "food_security",
        "title": "FEWS NET IPC acute food insecurity phase classification",
        "kind": "api",
        # Returns a zip of shapefiles (current situation + projections).
        "url": "https://fdw.fews.net/api/ipcpackage/?country_code=CM",
        "hdx_query": "cameroon acute food insecurity IPC",
        "licence": "Public domain (USAID FEWS NET)",
        "needs_key": False,
        "approx_mb": 5,
        "verified": False,
    },
    "rtfp": {
        "theme": "food_security",
        "title": "World Bank Real-Time Food Prices (RTFP) microdata",
        "kind": "api",
        "url": "https://microdata.worldbank.org/api/tables/data/fcv/wld_2021_rtfp_v02_m",
        "licence": "CC-BY 4.0",
        "needs_key": False,
        "approx_mb": 60,
        "verified": False,
    },
    # ---------------- terrain ---------------------------------------------
    "terrain_tiles": {
        "theme": "terrain",
        "title": "AWS Terrain Tiles (Mapzen/Nextzen), GeoTIFF, no key",
        "kind": "tiles",
        "url": "https://s3.amazonaws.com/elevation-tiles-prod/geotiff/{z}/{x}/{y}.tif",
        "licence": "Mixed open (SRTM, GMTED, NED); see dataset notice",
        "needs_key": False,
        "approx_mb": 60,
        "verified": False,
    },
    "copernicus_dem": {
        "theme": "terrain",
        "title": "Copernicus DEM GLO-90 on AWS Open Data (higher resolution)",
        "kind": "tiles",
        "url": (
            "https://copernicus-dem-90m.s3.eu-central-1.amazonaws.com/"
            "Copernicus_DSM_COG_30_{ns}{lat:02d}_00_{ew}{lon:03d}_00_DEM/"
            "Copernicus_DSM_COG_30_{ns}{lat:02d}_00_{ew}{lon:03d}_00_DEM.tif"
        ),
        "licence": "Free and open (ESA/Copernicus), attribution required",
        "needs_key": False,
        "approx_mb": 900,
        "verified": False,
    },
    # ---------------- water -----------------------------------------------
    "ne_rivers": {
        "theme": "water",
        "title": "Natural Earth 10 m rivers and lake centerlines",
        "kind": "file",
        "url": (
            "https://raw.githubusercontent.com/nvkelso/natural-earth-vector"
            "/master/geojson/ne_10m_rivers_lake_centerlines.geojson"
        ),
        "licence": "Public domain",
        "needs_key": False,
        "approx_mb": 7,
        "verified": True,
    },
    "ne_lakes": {
        "theme": "water",
        "title": "Natural Earth 10 m lakes",
        "kind": "file",
        "url": (
            "https://raw.githubusercontent.com/nvkelso/natural-earth-vector"
            "/master/geojson/ne_10m_lakes.geojson"
        ),
        "licence": "Public domain",
        "needs_key": False,
        "approx_mb": 5,
        "verified": True,
    },
    "osm_water": {
        "theme": "water",
        "title": "OpenStreetMap waterways and water bodies via Overpass",
        "kind": "api",
        "url": "https://overpass-api.de/api/interpreter",
        "licence": "ODbL 1.0",
        "needs_key": False,
        "approx_mb": 80,
        "verified": False,
    },
    "jrc_surface_water": {
        "theme": "water",
        "title": "JRC Global Surface Water occurrence (1984-2021)",
        "kind": "tiles",
        "url": (
            "https://storage.googleapis.com/global-surface-water/downloads2021"
            "/occurrence/occurrence_{lon}E_{lat}Nv1_4_2021.tif"
        ),
        "licence": "CC-BY 4.0 (European Commission JRC)",
        "needs_key": False,
        "approx_mb": 400,
        "verified": False,
    },
    # ---------------- climate ---------------------------------------------
    "worldclim_prec": {
        "theme": "climate",
        "title": "WorldClim 2.1 monthly precipitation normals, 2.5 arc-min",
        "kind": "file",
        "url": "https://geodata.ucdavis.edu/climate/worldclim/2_1/base/wc2.1_2.5m_prec.zip",
        "licence": "CC-BY 4.0",
        "needs_key": False,
        "approx_mb": 130,
        "verified": False,
    },
    "worldclim_tavg": {
        "theme": "climate",
        "title": "WorldClim 2.1 monthly mean temperature normals, 2.5 arc-min",
        "kind": "file",
        "url": "https://geodata.ucdavis.edu/climate/worldclim/2_1/base/wc2.1_2.5m_tavg.zip",
        "licence": "CC-BY 4.0",
        "needs_key": False,
        "approx_mb": 130,
        "verified": False,
    },
    "open_meteo": {
        "theme": "climate",
        "title": "Open-Meteo ERA5 archive: daily weather per market, no key",
        "kind": "api",
        "url": "https://archive-api.open-meteo.com/v1/archive",
        "licence": "CC-BY 4.0 (ERA5 via Open-Meteo)",
        "needs_key": False,
        "approx_mb": 20,
        "verified": False,
    },
    "chirps": {
        "theme": "climate",
        "title": "CHIRPS v2.0 monthly rainfall, Africa",
        "kind": "tiles",
        "url": (
            "https://data.chc.ucsb.edu/products/CHIRPS-2.0/africa_monthly/tifs"
            "/chirps-v2.0.{year}.{month:02d}.tif.gz"
        ),
        "licence": "Public domain (UCSB CHC)",
        "needs_key": False,
        "approx_mb": 300,
        "verified": False,
    },
}

THEMES = ("boundaries", "population", "food_security", "terrain", "water", "climate")


def sources_for(theme: str) -> dict[str, dict]:
    return {k: v for k, v in SOURCES.items() if v["theme"] == theme}
