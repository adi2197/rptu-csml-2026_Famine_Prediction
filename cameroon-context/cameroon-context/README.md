# Cameroon geospatial context

Population, food security, terrain and elevation, water resources, and climate
for Cameroon — downloaded from open sources, joined to the World Bank RTFP
market panel, and rendered as a set of figures and one tidy table.

The point of the table is that these layers become *features*: a row per
market with its elevation, catchment population, distance to water, rainfall
regime and IPC phase, ready to sit next to the price series.

```
python -m cmrctx.check_sources     # 1. what is reachable from your network?
python tests/make_fixtures.py      # 2. optional: synthetic data, no downloads
python run_all.py --no-download    # 3. run the whole thing offline
python run_all.py                  # 4. for real
```

---

## Read this before you trust a number

**The download URLs in `cmrctx/config.py` were not verified.** This project was
written in a sandbox whose network allowed GitHub and nothing else, so only the
geoBoundaries and Natural Earth endpoints were actually exercised. Every other
URL is written from the provider's documented layout and is marked
`"verified": False` in the source registry. They may have moved.

That is exactly what `check_sources` is for. Run it first; it prints a live
status per source in about twenty seconds. For WorldPop and the IPC layers the
pipeline also falls back to the HDX catalogue API, which reports current URLs,
so a dead direct path is often recoverable on its own.

**What *was* verified**: all of the processing and plotting logic. The pipeline
was run end to end against real geoBoundaries and Natural Earth data plus
synthetic rasters built in each source's real format — WorldPop-style count
raster with negative nodata, a Web-Mercator int16 DEM, WorldClim's twelve-file
monthly naming, a FEWS NET-style shapefile with a `CS` column, and an
RTFP-shaped CSV. Every figure and every table in `outputs/` was produced that
way. So the arithmetic, the reprojection, the zonal statistics and the maps are
tested; only the URL strings are not.

**Fixture runs shout.** `tests/make_fixtures.py` writes `data/_FIXTURES_IN_USE`,
and `run_all.py` prints a warning banner whenever it sees that file. Delete
`data/` before reporting anything.

---

## Data sources

| Theme | Source | Licence | Key? | ~Size | Verified |
|---|---|---|---|---|---|
| boundaries | geoBoundaries ADM0–ADM2 | CC-BY 4.0 | no | 1 MB | yes |
| population | WorldPop constrained count, 100 m | CC-BY 4.0 | no | 120 MB | no |
| population | Kontur H3 hexagons (via HDX) | CC-BY / ODbL | no | 40 MB | no |
| food security | FEWS NET IPC phase classification | public domain | no | 5 MB | no |
| food security | World Bank RTFP prices | CC-BY 4.0 | no | 60 MB | no |
| terrain | AWS Terrain Tiles (Mapzen/Nextzen) | mixed open | no | 60 MB | no |
| terrain | Copernicus DEM GLO-90 (AWS Open Data) | free and open, attribution | no | 900 MB | no |
| water | Natural Earth 10 m rivers and lakes | public domain | no | 12 MB | yes |
| water | OpenStreetMap via Overpass | ODbL 1.0 | no | 80 MB | no |
| water | JRC Global Surface Water | CC-BY 4.0 | no | 400 MB | no |
| climate | WorldClim 2.1 normals (prec, tavg) | CC-BY 4.0 | no | 260 MB | no |
| climate | Open-Meteo ERA5 archive | CC-BY 4.0 | no | 20 MB | no |
| climate | CHIRPS v2.0 monthly rainfall | public domain | no | 300 MB | no |

**No source here needs an API key.** That was a selection criterion: every
alternative that required registration (OpenTopography, SEDAC, Earth Engine,
IPC's own API, CartoDB basemap tiles) was passed over for one that does not.

Attribution obligations ride along with the data. If anything from this ends up
in a report or on GitHub, the CC-BY sources need crediting — geoBoundaries,
WorldPop, WorldClim, JRC, Open-Meteo/ERA5 — and OSM needs the ODbL notice.

---

## Layout

```
cmrctx/
  config.py          area of interest, projections, paths, source registry
  sources.py         downloads with caching, HDX discovery, tile mosaicking
  layers.py          files -> GeoDataFrames and rasters; zonal stats; slope
  analyze.py         the market attribute table and the weather/price join
  plots.py           one figure per theme, plus the overview
  palette.py         every colour in one place
  check_sources.py   the pre-flight endpoint check
run_all.py           the driver
tests/make_fixtures.py   synthetic data in the real formats
```

### Outputs

| File | What it is |
|---|---|
| `market_context.csv` | one row per market, 25 context columns |
| `coverage_by_radius.csv` | share of Cameroon within 5 / 10 / 25 km of a market |
| `coverage_by_region.csv` | the same by region, with market counts |
| `00_overview.png` | all themes on one sheet |
| `01_population.png` … `09_market_profiles.png` | the thematic figures |
| `weather_monthly.csv`, `prices_with_weather.csv` | with `--weather` |

---

## Three decisions worth knowing about

**Everything metric happens in one projection.** `config.CRS_EQUAL_AREA` is a
Lambert Azimuthal Equal Area centred on Cameroon: areas in m² are exact and
radial distance from the centre is true, so a 5 km buffer is right to a few
metres anywhere in the country. Buffering or measuring area in EPSG:4326
(degrees are not metres) or EPSG:3857 (area inflated by 1/cos²φ) is the single
most common way this kind of analysis goes quietly wrong. Slope is computed
only after reprojecting the DEM into that CRS, because slope on a Web Mercator
raster is overstated by 1/cos φ.

**Coverage unions the catchments before measuring them.** `n × πr²` overstates
twice over — it double-counts every pair of markets closer than 2r apart, and
it counts catchment lying outside the border or in the sea. The table reports
the naive figure, the union, and the union clipped to the country, so the gap
between them is visible rather than assumed away.

**Regions are joined spatially, never by name.** RTFP labels Cameroon's regions
in French (`Nord`, `Extrême-Nord`); geoBoundaries uses English (`North`,
`Far North`). A name merge silently drops most markets and leaves a plausible
table. `analyze.region_coverage` uses `sjoin`.

### On colour

Sequential encodings are a single hue light-to-dark (population and rainfall
blue, elevation and temperature warm, slope neutral); categorical use is capped
at three slots, which is as far as the palette validates across all pairs for
colour-vision deficiency. Swap `cmrctx/palette.py` for your own brand values
and nothing else changes.

The one deliberate exception is the IPC map, which uses the **official IPC
phase colours** — pale green, yellow, orange, red, dark red. IPC is a published
international standard and practitioners read the colour directly; a
better-contrasting generic ramp would make the map say something different to
the people most able to use it. The phase number stays in the legend label, so
the encoding is never colour-alone.

---

## Extending it

`--weather` pulls daily ERA5 per market from Open-Meteo, aggregates to months,
and merges onto the price panel on `(mkt_name, year, month)`. That is the join
that makes the context layers worth having: it lets you ask whether a rainfall
shortfall in month *t* moves prices in month *t+k*, with elevation, catchment
population and remoteness as controls.

One honest caveat on the whole exercise: the market coordinates in RTFP are
rounded to two decimals, about 1.1 km, and several markets share a coordinate
pair. Anything computed at a finer scale than that — a 5 km catchment included
— carries that rounding inside it.
