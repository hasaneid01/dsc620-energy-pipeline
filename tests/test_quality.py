import json

import pandas as pd
import pytest

from src.quality.checks import (DataTestFailure, check_mapping_coverage, check_raw_files_not_empty,
                                fact_checks, generation_checks, price_checks, run_checks)

KEY = ["bidding_zone", "ts_utc"]


def price_rows(rows):
    """Build a small staging table from (zone, hour, price) tuples."""
    return pd.DataFrame({
        "bidding_zone": [zone for zone, _, _ in rows],
        "ts_utc": [pd.Timestamp("2024-01-01", tz="UTC") + pd.Timedelta(hours=h) for _, h, _ in rows],
        "price_eur_mwh": [price for _, _, price in rows],
    })


def test_quarantine_counts_add_up():
    df = price_rows([("FR", 0, 10.0), ("FR", 1, None), ("FR", 2, 6000.0), ("FR", 3, 20.0), ("XX", 4, 30.0)])
    passed, quarantine, results = run_checks(df, "stg_prices", KEY, price_checks({"FR"}))
    assert len(passed) + len(quarantine) == len(df)
    assert list(passed["price_eur_mwh"]) == [10.0, 20.0]
    assert list(quarantine["check_name"]) == ["price_not_null", "price_in_range", "price_zone_in_mapping"]
    assert quarantine["record_key"].iloc[0] == "FR|2024-01-01 01:00:00+00:00"
    assert json.loads(quarantine["record_json"].iloc[1])["price_eur_mwh"] == 6000.0
    assert {r["check"]: r["failed"] for r in results}["price_in_range"] == 1


def test_first_failing_check_is_the_reason():
    df = price_rows([("XX", 0, None)])  # fails price_not_null and price_zone_in_mapping
    _, quarantine, _ = run_checks(df, "stg_prices", KEY, price_checks({"FR"}))
    assert list(quarantine["check_name"]) == ["price_not_null"]


def test_conflicting_duplicate_prices_are_quarantined():
    df = price_rows([("FR", 0, 10.0), ("FR", 0, 11.0), ("FR", 1, 12.0)])
    passed, quarantine, _ = run_checks(df, "stg_prices", KEY, price_checks({"FR"}))
    assert list(passed["price_eur_mwh"]) == [12.0]
    assert list(quarantine["check_name"]) == ["price_key_unique", "price_key_unique"]


def test_warn_keeps_rows():
    df = pd.DataFrame({"country_code": ["FR"], "siec": ["RA300"], "month": ["2024-01"],
                       "raw_value": ["5.0 x"], "value": [5.0], "flag": ["x"]})
    passed, quarantine, results = run_checks(df, "stg_generation", ["country_code", "siec", "month"],
                                             generation_checks())
    assert len(passed) == 1 and quarantine.empty
    assert {r["check"]: r["failed"] for r in results}["generation_flag_known"] == 1


def test_stop_raises():
    dim_country = pd.DataFrame({"country_key": [1]})
    dim_month = pd.DataFrame({"month_key": [202401]})
    fact = pd.DataFrame({"country_key": [1, 1], "month_key": [202401, 202401]})
    with pytest.raises(DataTestFailure, match="fact_key_unique"):
        run_checks(fact, "fact_country_month", ["country_key", "month_key"],
                   fact_checks(dim_country, dim_month))


def test_empty_raw_file_stops():
    with pytest.raises(DataTestFailure, match="DE-LU/2025"):
        check_raw_files_not_empty({"FR/2024": 100, "DE-LU/2025": 0})


def test_mapping_coverage_stops_when_a_country_has_no_data():
    countries = pd.DataFrame({"country_code": ["FR", "DE"], "bidding_zone": ["FR", "DE-LU"]})
    prices = pd.DataFrame({"bidding_zone": ["FR", "DE-LU"]})
    generation = pd.DataFrame({"country_code": ["FR", "DE"], "value": [1.0, None]})  # DE: only ":"
    with pytest.raises(DataTestFailure, match="no generation for \\['DE'\\]"):
        check_mapping_coverage(countries, prices, generation)
