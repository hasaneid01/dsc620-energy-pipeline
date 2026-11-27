"""Print every number the report quotes, from the warehouse and logs/last_run.json.

Usage (from the project folder, after python run_pipeline.py): python docs/report/report_numbers.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))  # lets the script import the src package

import duckdb  # noqa: E402
import pandas as pd  # noqa: E402

from src.config import DUCKDB_PATH, LOG_DIR  # noqa: E402
from src.transform.rules import price_gap, renewable_band  # noqa: E402

run = json.loads((LOG_DIR / "last_run.json").read_text(encoding="utf-8"))
print("sources:", json.dumps(run["sources"], indent=1))
print("model:", json.dumps(run["model"], indent=1))
for check in run["checks"]:
    print(f"  {check['severity']:<10} {check['table']:<20} {check['check']:<35} {check['failed']}")

with duckdb.connect(str(DUCKDB_PATH), read_only=True) as con:
    months = con.execute("""
        SELECT c.country_name, m.month, m.year, f.*
        FROM fact_country_month f JOIN dim_country c USING (country_key) JOIN dim_month m USING (month_key)
        WHERE f.is_complete_month AND f.wind_solar_share IS NOT NULL
        ORDER BY c.country_name, m.month""").df()
    print(con.execute("""
        SELECT resolution_min, count(*) AS records, min(price_eur_mwh) AS lowest, max(price_eur_mwh) AS highest
        FROM staging.stg_prices GROUP BY 1 ORDER BY 1""").df())

print(f"\ncomparable months: {len(months)}; high-renewable months by year:",
      months[months["renewable_band"] == "high"].groupby("year").size().to_dict(),
      "; low-renewable months by year:", months[months["renewable_band"] == "low"].groupby("year").size().to_dict())

# Bands within each full year, so that a year's general price level (gas) is compared with itself.
within_year = months.copy()
within_year["renewable_band"] = within_year.groupby(["country_name", "year"])["wind_solar_share"].transform(
    renewable_band)
full_years = within_year[within_year["year"].between(2022, 2025)]

table = price_gap(months).set_index("country_name")
table["gap_from_2023"] = price_gap(months[months["year"] >= 2023]).set_index("country_name")["price_gap"]
table["gap_within_year"] = price_gap(full_years).set_index("country_name")["price_gap"]
table["corr_share_negative_hours"] = pd.Series({
    country: group["wind_solar_share"].corr(group["negative_price_hours"].astype(float))
    for country, group in months.groupby("country_name")})
print(table.round(1).to_string())
print("mean gaps (all, from 2023, within year):", table["price_gap"].mean().round(1),
      table["gap_from_2023"].mean().round(1), table["gap_within_year"].mean().round(1))
print("mean price by year:", months.groupby("year")["avg_price_eur_mwh"].mean().round(1).to_dict())
print("mean share by year (%):", (months.groupby("year")["wind_solar_share"].mean() * 100).round(1).to_dict())
