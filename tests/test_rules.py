import math

import pandas as pd

from src.config import load_countries
from src.transform.rules import (add_local_time, hourly_prices, hours_in_month, is_negative_hour,
                                 price_gap, renewable_band, wind_solar_share)


def prices(zone, start_utc, values, minutes):
    """A small staging table: consecutive delivery periods of `minutes` minutes."""
    ts = pd.date_range(start_utc, periods=len(values), freq=f"{minutes}min", tz="UTC")
    return pd.DataFrame({"bidding_zone": zone, "ts_utc": ts, "price_eur_mwh": values})


def test_quarter_hours_average_to_one_hour():
    hourly = hourly_prices(prices("FR", "2025-11-03 10:00", [10.0, -5.0, -10.0, -1.0], 15))
    assert len(hourly) == 1
    row = hourly.iloc[0]
    assert row["hour_utc"] == pd.Timestamp("2025-11-03 10:00", tz="UTC")
    assert (row["price_eur_mwh"], row["n_intervals"]) == (-1.5, 4)


def test_hourly_prices_are_kept_before_october_2025():
    hourly = hourly_prices(prices("FR", "2024-01-01 00:00", [50.0, 60.0], 60))
    assert list(hourly["price_eur_mwh"]) == [50.0, 60.0]
    assert list(hourly["n_intervals"]) == [1, 1]


def test_negative_hour_rule():
    assert list(is_negative_hour(pd.Series([-0.01, 0.0, 3.0]))) == [True, False, False]


def test_dst_month_hours():
    assert hours_in_month("2025-03", "Europe/Berlin") == 743
    assert hours_in_month("2025-10", "Europe/Berlin") == 745
    assert hours_in_month("2024-02", "Europe/Berlin") == 696
    assert hours_in_month("2025-06", "Europe/Paris") == 720


def test_dst_days_have_23_and_25_hours():
    countries = load_countries()
    spring = add_local_time(hourly_prices(prices("DE-LU", "2025-03-28 23:00", [1.0] * 71, 60)), countries)
    assert spring.groupby("local_date").size().to_list() == [24, 23, 24]  # 29, 30, 31 March
    autumn = add_local_time(hourly_prices(prices("DE-LU", "2025-10-24 22:00", [1.0] * 73, 60)), countries)
    assert autumn.groupby("local_date").size().to_list() == [24, 25, 24]  # 25, 26, 27 October
    assert set(autumn["country_code"]) == {"DE"}
    assert autumn["month"].iloc[0] == "2025-10"


def test_first_local_hour_of_a_month_belongs_to_that_month():
    countries = load_countries()
    # 2026-10-31 23:00 UTC is midnight on 1 November in Paris (UTC+1 in winter)
    hourly = add_local_time(hourly_prices(prices("FR", "2026-10-31 22:00", [1.0, 2.0], 60)), countries)
    assert hourly["month"].to_list() == ["2026-10", "2026-11"]


def test_wind_solar_share():
    share = wind_solar_share(pd.Series([1.0, None]), pd.Series([2.0, 2.0]), pd.Series([10.0, 10.0]))
    assert math.isclose(share.iloc[0], 0.3)
    assert pd.isna(share.iloc[1])  # a missing input gives a missing share, never a guess


def test_renewable_band_thirds():
    bands = renewable_band(pd.Series([0.1, 0.5, 0.3, 0.6, 0.2, 0.4, None]))
    assert bands.iloc[:6].to_list() == ["low", "high", "mid", "high", "low", "mid"]
    assert pd.isna(bands.iloc[6])


def test_renewable_band_ties_follow_month_order():
    assert renewable_band(pd.Series([0.2, 0.2, 0.2])).to_list() == ["low", "mid", "high"]


def test_price_gap_sign():
    fact = pd.DataFrame({
        "country_name": ["A", "A", "A", "A", "A", "B", "B"],
        "renewable_band": ["high", "high", "low", "low", "mid", "low", "mid"],
        "avg_price_eur_mwh": [40.0, 50.0, 100.0, 80.0, 999.0, 70.0, 60.0],
        "negative_price_hours": [30, 50, 0, 2, 7, 1, 0],
    })
    gaps = price_gap(fact).set_index("country_name")
    assert gaps.loc["A", "price_gap"] == -45.0  # 45 in high months minus 90 in low months
    assert gaps.loc["A", "high_neg_hours"] == 40.0
    assert (gaps.loc["A", "high_months"], gaps.loc["A", "low_months"]) == (2, 2)
    assert pd.isna(gaps.loc["B", "price_gap"])  # no high month: no gap, no crash
