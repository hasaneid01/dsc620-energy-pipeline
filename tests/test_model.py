import pandas as pd
import pytest

from src.config import load_countries
from src.quality.checks import DataTestFailure
from src.transform.model import (build_dim_country, build_dim_month, build_fact, monthly_generation,
                                 monthly_prices)
from src.transform.rules import add_local_time, hourly_prices

COUNTRIES = load_countries()


def month_prices(rows):
    """Monthly price rows from (country, month) pairs, every month complete."""
    return pd.DataFrame({
        "country_code": [c for c, _ in rows], "month": [m for _, m in rows],
        "avg_price_eur_mwh": 50.0, "min_price_eur_mwh": -5.0, "max_price_eur_mwh": 120.0,
        "negative_price_hours": 3, "hours_with_price": 744, "hours_in_month": 744,
        "is_complete_month": True,
    })


def month_generation(rows):
    return pd.DataFrame({
        "country_code": [c for c, _ in rows], "month": [m for _, m in rows],
        "wind_gwh": 10.0, "solar_gwh": 20.0, "total_gwh": 100.0, "wind_solar_share": 0.3,
        "generation_flags": None,
    })


def test_dim_month_keys_and_seasons():
    dim = build_dim_month("2025-11", "2026-02")
    assert dim["month_key"].to_list() == [202511, 202512, 202601, 202602]
    assert dim["season"].to_list() == ["autumn", "winter", "winter", "winter"]


def test_dim_country_keys_are_stable():
    dim = build_dim_country(COUNTRIES)
    assert dim["country_key"].to_list() == list(range(1, 8))
    assert dim.loc[dim["country_code"] == "DE", "bidding_zone"].item() == "DE-LU"


def test_monthly_prices_complete_month():
    hours = pd.date_range("2024-01-31 23:00", periods=696, freq="h", tz="UTC")  # all of February
    values = [-1.0] * 10 + [0.0] * 5 + [40.0] * 681
    hourly = hourly_prices(pd.DataFrame({"bidding_zone": "FR", "ts_utc": hours, "price_eur_mwh": values}))
    monthly = monthly_prices(add_local_time(hourly, COUNTRIES), COUNTRIES)
    row = monthly.iloc[0]
    assert (row["country_code"], row["month"]) == ("FR", "2024-02")
    assert (row["hours_with_price"], row["hours_in_month"], row["is_complete_month"]) == (696, 696, True)
    assert row["negative_price_hours"] == 10  # zero prices are not negative


def test_monthly_generation_side_by_side():
    stg = pd.DataFrame({
        "country_code": ["FR"] * 3, "siec": ["RA300", "RA400", "TOTAL"], "fuel": ["wind", "solar", "total"],
        "month": ["2024-01"] * 3, "raw_value": ["", "", ""], "value": [10.0, 5.0, 50.0], "flag": ["e", None, "e"],
    })
    row = monthly_generation(stg).iloc[0]
    assert (row["wind_gwh"], row["solar_gwh"], row["total_gwh"]) == (10.0, 5.0, 50.0)
    assert row["wind_solar_share"] == 0.3
    assert row["generation_flags"] == "e"


def test_build_fact_keeps_spine_rows_when_generation_missing():
    dim_country = build_dim_country(COUNTRIES[COUNTRIES["country_code"].isin(["BE", "FR"])])
    dim_month = build_dim_month("2026-08", "2026-09")
    m_prices = month_prices([("BE", "2026-08"), ("BE", "2026-09"), ("FR", "2026-08"), ("FR", "2026-09")])
    m_gen = month_generation([("BE", "2026-08"), ("FR", "2026-08"), ("FR", "2026-09")])  # BE Sep missing
    fact, counts = build_fact(dim_country, dim_month, m_prices, m_gen)
    assert len(fact) == 4
    assert counts["spine_rows"] == 4
    assert counts["months_without_generation"] == 1
    be_sep = fact[(fact["country_key"] == 1) & (fact["month_key"] == 202609)].iloc[0]
    assert pd.isna(be_sep["wind_solar_share"]) and pd.isna(be_sep["renewable_band"])
    assert be_sep["avg_price_eur_mwh"] == 50.0  # the price side is kept


def test_build_fact_rejects_duplicate_month():
    dim_country = build_dim_country(COUNTRIES[COUNTRIES["country_code"] == "FR"])
    dim_month = build_dim_month("2026-08", "2026-08")
    m_gen = month_generation([("FR", "2026-08"), ("FR", "2026-08")])  # duplicated key
    with pytest.raises(DataTestFailure, match="join with monthly generation"):
        build_fact(dim_country, dim_month, month_prices([("FR", "2026-08")]), m_gen)
