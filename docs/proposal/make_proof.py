"""Build the proposal's proof printouts from the raw files saved by the extractors.

Writes proof_prices.txt (50 price records) and proof_eurostat.txt (63 generation records)
next to this script, and prints the counts used in the proposal.
Usage (from the project root): python3 docs/proposal/make_proof.py
"""
import glob
import gzip
import json
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE.parents[1] / "data" / "raw"
COUNTRIES = ["AT", "BE", "CZ", "DE", "FR", "NL", "PL"]
FUELS = {"RA300": "Wind", "RA400": "Solar", "TOTAL": "Total"}

# --- Source 1: first 50 price records of zone DE-LU, shown in two columns of 25 ---
d = json.loads((RAW / "prices" / "DE-LU" / "2026-11-01_2026-11-07.json").read_text())
price_rows = [f"{i + 1:>2}  DE-LU  {datetime.fromtimestamp(t, timezone.utc):%Y-%m-%d %H:%M}  {p:>7.2f}"
              for i, (t, p) in enumerate(zip(d["unix_seconds"], d["price"]))][:50]
hdr = " #  zone   timestamp (UTC)   EUR/MWh"
lines = [hdr + "     " + hdr] + [price_rows[i] + "     " + price_rows[i + 25] for i in range(25)]
(HERE / "proof_prices.txt").write_text("\n".join(lines) + "\n")

# --- Source 2: Eurostat file, wide (one column per month) -> one record per value ---
path = sorted(glob.glob(str(RAW / "generation" / "nrg_cb_pem_*.tsv.gz")))[-1]
table = gzip.open(path, "rt", encoding="utf-8").read().splitlines()
months = [m.strip() for m in table[0].split("\t")[1:]]
series = {}
for line in table[1:]:
    key, *values = line.split("\t")
    freq, siec, unit, geo = key.split(",")
    if geo in COUNTRIES and siec in FUELS and unit == "GWH":
        series[(geo, siec)] = dict(zip(months, (v.strip() for v in values)))

since_2022 = [m for m in months if m >= "2022-01"]
n_values = sum(1 for s in series.values() for m in since_2022 if not s[m].startswith(":"))
latest = max(m for s in series.values() for m in since_2022 if not s[m].startswith(":"))

records = [(geo, siec, m, series[(geo, siec)][m])
           for geo in COUNTRIES for m in ["2026-06", "2026-07", "2026-08"] for siec in FUELS]
rows = [f"{i + 1:>2}  {geo}  {siec:<5} {FUELS[siec]:<5}  {m}  {v:>12}"
        for i, (geo, siec, m, v) in enumerate(records)]
hdr = " #  geo  fuel         month       GWh (raw)"
half = (len(rows) + 1) // 2
left, right = rows[:half], rows[half:]
width = max(len(r) for r in rows + [hdr])
lines = [hdr.ljust(width) + "     " + hdr] + [
    left[i].ljust(width) + "     " + (right[i] if i < len(right) else "") for i in range(half)]
(HERE / "proof_eurostat.txt").write_text("\n".join(line.rstrip() for line in lines) + "\n")

print(f"Source 1 printout: {len(price_rows)} records out of {len(d['price'])} (DE-LU)")
print(f"Source 2 file: {Path(path).name}, {len(table) - 1} rows x {len(months)} months "
      f"({months[0]} to {months[-1]})")
print(f"Source 2, 7 countries x wind/solar/total: {len(series)} series, "
      f"{n_values} monthly values from 2022-01 to {latest}")
print(f"Source 2 printout: {len(records)} records")
