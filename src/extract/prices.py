"""Source 1 (API): day-ahead electricity prices from the Energy-Charts API (Fraunhofer ISE).

One request per bidding zone and calendar year. Each response is saved untouched in
data/raw/prices/<zone>/<year>.json, and a re-run overwrites the same files, so nothing is duplicated.
Usage: python -m src.extract.prices --start-year 2022 --end-year 2026 [--zones FR DE-LU]
"""
import argparse
import logging
from datetime import date
from pathlib import Path

from src.config import RAW_DIR, START_DATE, load_countries
from src.extract.common import polite_get, write_manifest

log = logging.getLogger(__name__)

API_URL = "https://api.energy-charts.info/price"


def extract_zone_year(zone, year, raw_dir=RAW_DIR):
    """Fetch one zone's prices for one calendar year, save the raw JSON, return the number of prices."""
    params = {"bzn": zone, "start": f"{year}-01-01", "end": f"{year}-12-31"}
    response = polite_get(API_URL, params=params)
    data = response.json()
    n = len(data.get("price") or [])
    if len(data.get("unix_seconds") or []) != n:
        raise ValueError(f"{zone} {year}: {n} prices but a different number of timestamps")

    out = Path(raw_dir) / "prices" / zone / f"{year}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(response.content)  # the response exactly as received
    write_manifest("energy-charts", response.url, out, n, raw_dir=raw_dir,
                   licence=data.get("license_info"))
    return n


def extract_prices(start_year, end_year, zones=None, raw_dir=RAW_DIR):
    """Fetch every zone for every year from start_year to end_year; return the count per file."""
    if zones is None:
        zones = list(load_countries()["bidding_zone"])
    counts = {}
    for zone in zones:
        for year in range(start_year, end_year + 1):
            n = extract_zone_year(zone, year, raw_dir)
            counts[f"{zone}/{year}"] = n
            log.info("prices %-6s %d: %6d records", zone, year, n)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--start-year", type=int, default=int(START_DATE[:4]))
    parser.add_argument("--end-year", type=int, default=date.today().year)
    parser.add_argument("--zones", nargs="*", default=None, help="default: all zones of seeds/countries.csv")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    counts = extract_prices(args.start_year, args.end_year, args.zones)
    log.info("TOTAL: %d price records in %d files", sum(counts.values()), len(counts))


if __name__ == "__main__":
    main()
