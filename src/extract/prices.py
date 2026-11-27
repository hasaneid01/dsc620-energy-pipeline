"""Source 1 (API): day-ahead electricity prices from the Energy-Charts API (Fraunhofer ISE).

Each response is saved untouched as JSON in data/raw/prices/<zone>/<start>_<end>.json.
Usage: python3 -m src.extract.prices --start 2026-10-01 --end 2026-10-31
"""
import argparse
import json

from src.extract.common import RAW_DIR, polite_get, write_manifest

API_URL = "https://api.energy-charts.info/price"

# Bidding zones whose data is CC BY 4.0 and match one country (ISO-3 code).
ZONES = {
    "DE-LU": "DEU", "FR": "FRA", "PL": "POL", "NL": "NLD",
    "BE": "BEL", "AT": "AUT", "CZ": "CZE",
}
# Switzerland (CH) left out: the API returned only 3 of 7 days for Nov 2026.


def extract_zone(zone, start, end):
    params = {"bzn": zone, "start": start, "end": end}
    response = polite_get(API_URL, params=params)
    data = response.json()
    out = RAW_DIR / "prices" / zone / f"{start}_{end}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(response.text, encoding="utf-8")  # raw response, untouched; re-run overwrites
    n = len(data.get("price", []))
    write_manifest("energy-charts", response.url, out, n)
    return data, n


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--zones", nargs="*", default=list(ZONES))
    args = parser.parse_args()

    total = 0
    for zone in args.zones:
        data, n = extract_zone(zone, args.start, args.end)
        total += n
        licence = data.get("license_info", "").replace(" (creativecommons.org/licenses/by/4.0)", "")
        print(f"{zone:6} -> {ZONES[zone]}: {n:5d} price records | licence: {licence}")
    print(f"TOTAL: {total} price records from {len(args.zones)} zones")


if __name__ == "__main__":
    main()
