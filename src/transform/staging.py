"""Staging: one table per source, with clean names, types and missing values.

Nothing is filtered for quality here; invalid rows are set aside later by the data tests
(src/quality/checks.py). Rows outside the project's scope (other countries, units or fuels)
are left out, and every count is reported.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.config import RAW_DIR, load_countries
from src.extract.generation import RAW_FILE

# Day-ahead prices have one value per hour until 30 September 2025, and one value per quarter-hour
# from 1 October 2025 (local midnight is 22:00 UTC, because Central European Summer Time is UTC+2).
QUARTER_HOUR_START = pd.Timestamp("2025-09-30 22:00", tz="UTC")

# Eurostat SIEC fuel codes used by the project.
FUELS = {"RA300": "wind", "RA400": "solar", "TOTAL": "total"}


def stage_prices(raw_dir=RAW_DIR):
    """Staging table of the Energy-Charts prices: one row per bidding zone and delivery period.

    Returns (table, counts). Only files named <zone>/<year>.json are read.
    """
    frames, per_file = [], {}
    for path in sorted((Path(raw_dir) / "prices").glob("*/[0-9][0-9][0-9][0-9].json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        zone = path.parent.name
        seconds = data.get("unix_seconds") or []
        per_file[f"{zone}/{path.stem}"] = len(seconds)
        frames.append(pd.DataFrame({
            "bidding_zone": [zone] * len(seconds),
            "ts_utc": pd.to_datetime(seconds, unit="s", utc=True),
            "price_eur_mwh": pd.Series(data.get("price") or [], dtype="float64"),  # None -> NaN
        }))

    columns = ["bidding_zone", "ts_utc", "price_eur_mwh"]
    prices = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=columns)
    raw_records = len(prices)
    prices = prices.drop_duplicates()  # exact duplicates only: same zone, time and price
    prices["resolution_min"] = np.where(prices["ts_utc"] >= QUARTER_HOUR_START, 15, 60)
    prices = prices.sort_values(["bidding_zone", "ts_utc"]).reset_index(drop=True)

    counts = {
        "raw_records": raw_records,
        "exact_duplicates_removed": raw_records - len(prices),
        "staged": len(prices),
        "per_file": per_file,
    }
    return prices, counts


def parse_eurostat_cell(cell):
    """Split one Eurostat cell into (value, flag). ":" means missing, and is never read as zero.

    "24630.691 e" -> (24630.691, "e");  "6411.803 " -> (6411.803, None);
    ": " -> (None, None);  ": c" -> (None, "c")
    """
    if not isinstance(cell, str):
        return None, None
    parts = cell.split()  # also strips the spaces around the value
    if not parts:
        return None, None
    flag = " ".join(parts[1:]) or None
    if parts[0] == ":":
        return None, flag
    try:
        return float(parts[0]), flag
    except ValueError:
        return None, flag  # not a number: the data test "generation_value_is_number" sets it aside


def stage_generation(raw_dir=RAW_DIR, countries=None, start_month="2022-01"):
    """Staging table of the Eurostat file: one row per country, fuel and month (long format).

    The file is wide: one row per series ("M,RA300,GWH,FR") and one column per month.
    Returns (table, counts).
    """
    if countries is None:
        countries = load_countries()
    wide = pd.read_csv(Path(raw_dir) / RAW_FILE, sep="\t", dtype=str, keep_default_na=False)
    month_columns = [column.strip() for column in wide.columns[1:]]  # headers end with a space
    wide.columns = ["series_key"] + month_columns
    keys = wide["series_key"].str.split(",", expand=True)  # freq, siec, unit, geo
    wide["siec"], wide["unit"], wide["country_code"] = keys[1], keys[2], keys[3]

    in_scope = wide[(wide["unit"] == "GWH")
                    & wide["siec"].isin(list(FUELS))
                    & wide["country_code"].isin(countries["country_code"])]
    months = [month for month in month_columns if month >= start_month]
    stg = in_scope.melt(id_vars=["country_code", "siec"], value_vars=months,
                        var_name="month", value_name="raw_value")

    parsed = [parse_eurostat_cell(cell) for cell in stg["raw_value"]]
    stg["value"] = pd.Series([value for value, _ in parsed], index=stg.index, dtype="float64")
    stg["flag"] = [flag for _, flag in parsed]
    stg["fuel"] = stg["siec"].map(FUELS)
    stg = stg[["country_code", "siec", "fuel", "month", "raw_value", "value", "flag"]]
    stg = stg.sort_values(["country_code", "siec", "month"]).reset_index(drop=True)

    counts = {
        "raw_rows": len(wide),
        "raw_cells": len(wide) * len(month_columns),
        "in_scope_cells": len(stg),
        "missing_values": int(stg["raw_value"].str.strip().str.startswith(":").sum()),
    }
    return stg, counts
