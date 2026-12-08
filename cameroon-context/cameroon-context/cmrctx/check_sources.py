"""Pre-flight check: is every data endpoint actually live from your network?

    python -m cmrctx.check_sources            # all themes
    python -m cmrctx.check_sources --theme water

Run this FIRST. It issues one cheap request per source (HEAD, or a 1-byte
ranged GET for hosts that reject HEAD) and prints a table. Anything marked
DEAD means that layer will be skipped; the rest of the pipeline still runs.
"""
from __future__ import annotations

import argparse
import sys

import requests

from . import config as C
from .sources import USER_AGENT

OK, DEAD, SKIP = "OK", "DEAD", "SKIP"


def probe(url: str, *, timeout: int = 25) -> tuple[str, str]:
    """Return (status, detail). Tries HEAD, falls back to a 1-byte ranged GET."""
    headers = {"User-Agent": USER_AGENT}
    try:
        r = requests.head(url, timeout=timeout, allow_redirects=True,
                          headers=headers)
        if r.status_code in (403, 405, 501):          # HEAD not allowed
            r = requests.get(url, timeout=timeout, allow_redirects=True,
                             headers={**headers, "Range": "bytes=0-0"},
                             stream=True)
            r.close()
        size = r.headers.get("Content-Length")
        detail = f"{int(size)/1e6:.0f} MB" if size and size.isdigit() else ""
        if 200 <= r.status_code < 400:
            return OK, f"{r.status_code} {detail}".strip()
        return DEAD, str(r.status_code)
    except requests.RequestException as exc:
        return DEAD, type(exc).__name__


def example_url(key: str, spec: dict) -> str | None:
    """A concrete, probe-able URL for a source whose template has placeholders."""
    url = spec.get("url")
    if not url:
        return None
    if key == "admin":
        return url.format(level="ADM0")
    if key == "terrain_tiles":
        return url.format(z=8, x=133, y=120)
    if key == "copernicus_dem":
        return url.format(ns="N", lat=4, ew="E", lon=11)
    if key == "jrc_surface_water":
        return url.format(lon=10, lat=10)
    if key == "chirps":
        return url.format(year=2020, month=1)
    if key == "open_meteo":
        return (url + "?latitude=4&longitude=11&start_date=2020-01-01"
                      "&end_date=2020-01-02&daily=precipitation_sum")
    if key == "rtfp":
        return url + "?ISO3=CMR&limit=1"
    return url


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--theme", choices=C.THEMES, help="check one theme only")
    args = ap.parse_args(argv)

    items = [(k, v) for k, v in C.SOURCES.items()
             if args.theme is None or v["theme"] == args.theme]

    print(f"{'STATUS':<7}{'THEME':<15}{'SOURCE':<20}{'DETAIL':<14}{'LICENCE'}")
    print("-" * 92)
    dead: list[str] = []
    for key, spec in items:
        url = example_url(key, spec)
        if url is None:
            status, detail = SKIP, "api discovery"
        else:
            status, detail = probe(url)
        if status == DEAD:
            dead.append(key)
        print(f"{status:<7}{spec['theme']:<15}{key:<20}{detail:<14}{spec['licence']}")

    print("-" * 92)
    total = sum(s["approx_mb"] for k, s in items if k not in dead)
    print(f"{len(items) - len(dead)}/{len(items)} reachable; "
          f"~{total:,} MB if you download every reachable layer")
    if dead:
        print("\nUnreachable:", ", ".join(dead))
        print("For WorldPop and the IPC layers the pipeline retries via the HDX\n"
              "catalogue API, which reports current URLs, so a DEAD direct path\n"
              "is not necessarily fatal. Re-run with --theme to retest one group.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
