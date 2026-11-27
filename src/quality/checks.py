"""Data tests that run on every pipeline run, and the quarantine table for the rows that fail.

Each test has a severity:
  stop       - the run is aborted (DataTestFailure): loading would produce a wrong warehouse;
  quarantine - the failing rows are set aside in the quarantine table, with the reason;
  warn       - the failing rows are only counted and logged.
A row that fails several tests is set aside by the first one, so the counts add up:
rows in = rows passed + rows quarantined.
"""
import logging
from dataclasses import dataclass
from typing import Callable

import pandas as pd

log = logging.getLogger(__name__)

QUARANTINE_COLUMNS = ["check_name", "table_name", "record_key", "reason", "record_json"]
PRICE_MIN, PRICE_MAX = -500, 5000          # EUR/MWh, wider than the day-ahead auction's limits
KNOWN_FLAGS = set("bcdefnprsuz")           # Eurostat flags, e.g. e = estimated, p = provisional


class DataTestFailure(Exception):
    """A stop-severity data test failed: the run must not load the warehouse."""


@dataclass(frozen=True)
class Check:
    name: str
    severity: str        # "stop", "quarantine" or "warn"
    reason: str          # written into the quarantine table
    failing: Callable    # DataFrame -> boolean Series, True for the rows that fail


def run_checks(df, table, key_cols, checks):
    """Run the checks of one table. Returns (rows that passed, quarantined rows, one result per check)."""
    remaining = df
    quarantined, results = [], []
    for check in checks:
        failed = check.failing(remaining).fillna(False).astype(bool)
        n_failed = int(failed.sum())
        results.append({"check": check.name, "table": table, "severity": check.severity,
                        "failed": n_failed})
        if n_failed == 0:
            continue
        if check.severity == "stop":
            raise DataTestFailure(f"{check.name} on {table}: {n_failed} rows - {check.reason}")
        if check.severity == "warn":
            log.warning("warn %s on %s: %d rows - %s", check.name, table, n_failed, check.reason)
            continue
        quarantined.append(to_quarantine(remaining[failed], table, key_cols, check))
        remaining = remaining[~failed]

    if quarantined:
        quarantine = pd.concat(quarantined, ignore_index=True)
    else:
        quarantine = pd.DataFrame(columns=QUARANTINE_COLUMNS)
    return remaining, quarantine, results


def to_quarantine(rows, table, key_cols, check):
    """Quarantine records for the failing rows: which test, which table, which row, why, and the row."""
    return pd.DataFrame({
        "check_name": check.name,
        "table_name": table,
        "record_key": rows[key_cols].astype(str).agg("|".join, axis=1).to_list(),
        "reason": check.reason,
        "record_json": rows.to_json(orient="records", lines=True, date_format="iso").splitlines(),
    })


def check_raw_files_not_empty(per_file):
    """Stop test: every raw price file must hold records (an empty year means the API failed)."""
    empty = sorted(name for name, n in per_file.items() if n == 0)
    if not per_file or empty:
        raise DataTestFailure(f"raw price files without records: {empty or 'no file at all'}")
    return {"check": "raw_price_files_not_empty", "table": "raw prices", "severity": "stop", "failed": 0}


def check_mapping_coverage(countries, prices, generation):
    """Stop test on the mapping table: every country must have prices and generation values."""
    with_values = generation.dropna(subset=["value"])
    no_prices = sorted(set(countries["bidding_zone"]) - set(prices["bidding_zone"]))
    no_generation = sorted(set(countries["country_code"]) - set(with_values["country_code"]))
    if no_prices or no_generation:
        raise DataTestFailure(f"mapping table: no prices for {no_prices}, no generation for {no_generation}")
    return [
        {"check": "mapping_zones_have_prices", "table": "ref_country", "severity": "stop", "failed": 0},
        {"check": "mapping_countries_have_generation", "table": "ref_country", "severity": "stop",
         "failed": 0},
    ]


def price_checks(zones):
    """Tests of staging.stg_prices (one row per zone and delivery period)."""
    return [
        Check("price_not_null", "quarantine", "price is missing",
              lambda df: df["price_eur_mwh"].isna()),
        Check("price_key_unique", "quarantine", "two different prices for the same zone and time",
              lambda df: df.duplicated(["bidding_zone", "ts_utc"], keep=False)),
        Check("price_in_range", "quarantine", f"price outside {PRICE_MIN}..{PRICE_MAX} EUR/MWh",
              lambda df: ~df["price_eur_mwh"].between(PRICE_MIN, PRICE_MAX)),
        Check("price_zone_in_mapping", "quarantine", "bidding zone not in seeds/countries.csv",
              lambda df: ~df["bidding_zone"].isin(zones)),
    ]


def flag_is_known(flag):
    return not isinstance(flag, str) or set(flag.lower().replace("@", "")) <= KNOWN_FLAGS


def generation_checks():
    """Tests of staging.stg_generation (one row per country, fuel and month)."""
    return [
        Check("generation_value_is_number", "quarantine", "value is neither a number nor ':'",
              lambda df: df["value"].isna() & ~df["raw_value"].str.strip().str.startswith(":")),
        Check("generation_value_not_negative", "quarantine", "negative generation",
              lambda df: df["value"] < 0),
        Check("generation_flag_known", "warn", "unknown Eurostat flag",
              lambda df: ~df["flag"].map(flag_is_known).astype(bool)),
    ]


def monthly_generation_checks():
    """Tests of the monthly generation per country (wind, solar and total side by side)."""
    return [
        Check("share_between_0_and_1", "quarantine",
              "wind + solar is larger than total generation, or total is not positive",
              lambda df: (df["total_gwh"] <= 0) | (df["wind_gwh"] + df["solar_gwh"] > df["total_gwh"])),
    ]


def monthly_price_checks(latest_month):
    """Tests of the monthly prices per country. The latest month is still running, so it is skipped."""
    return [
        Check("price_month_complete", "warn", "a past month has hours without a price",
              lambda df: ~df["is_complete_month"].astype(bool) & (df["month"] < latest_month)),
    ]


def fact_checks(dim_country, dim_month):
    """Tests of the fact table: a broken grain or a missing dimension row would give wrong answers."""
    return [
        Check("fact_key_unique", "stop", "two fact rows for the same country and month",
              lambda df: df.duplicated(["country_key", "month_key"], keep=False)),
        Check("fact_country_exists", "stop", "country_key is not in dim_country",
              lambda df: ~df["country_key"].isin(dim_country["country_key"])),
        Check("fact_month_exists", "stop", "month_key is not in dim_month",
              lambda df: ~df["month_key"].isin(dim_month["month_key"])),
    ]
