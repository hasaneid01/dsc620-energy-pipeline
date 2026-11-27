"""The project's business rules, BR1 to BR7 (see docs/design.md and the report).

BR1  hourly price = mean of the hour's delivery periods        -> hourly_prices
BR2  negative-price hour = an hourly price below 0 EUR/MWh     -> is_negative_hour
BR3  hours belong to the local day and month of the country    -> add_local_time, hours_in_month
BR4  wind and solar share = (wind + solar) / total generation  -> wind_solar_share
BR5  high / mid / low renewable month = thirds by share         -> renewable_band
BR6  price gap = mean price of high months - of low months      -> price_gap
BR7  complete month = every local hour has a price              -> model.monthly_prices
"""
import pandas as pd

NEGATIVE_PRICE_THRESHOLD = 0.0  # EUR/MWh; an hour at exactly 0 is not negative


def hourly_prices(prices):
    """BR1: one price per bidding zone and UTC hour.

    From 1 October 2025 an hour has four quarter-hour prices, and its price is their mean.
    Before that, the hour has one price and keeps it. n_intervals says how many were averaged.
    """
    with_hour = prices.assign(hour_utc=prices["ts_utc"].dt.floor("h"))
    return with_hour.groupby(["bidding_zone", "hour_utc"], as_index=False).agg(
        price_eur_mwh=("price_eur_mwh", "mean"),
        n_intervals=("price_eur_mwh", "size"),
    )


def is_negative_hour(hourly_price):
    """BR2: True for the hours whose (average) price is below zero."""
    return hourly_price < NEGATIVE_PRICE_THRESHOLD


def add_local_time(hourly, countries):
    """BR3: add each hour's country, local date and local month ("YYYY-MM").

    The API gives UTC times; days and months are counted in the country's own time zone, so
    the day of the spring clock change has 23 hours and the autumn one 25.
    """
    zones = countries[["bidding_zone", "country_code", "timezone"]]
    hourly = hourly.merge(zones, on="bidding_zone", how="inner")
    parts = []
    for tz, group in hourly.groupby("timezone"):
        local = group["hour_utc"].dt.tz_convert(tz)
        parts.append(group.assign(local_date=local.dt.date, month=local.dt.strftime("%Y-%m")))
    columns = list(hourly.columns) + ["local_date", "month"]
    if not parts:
        return pd.DataFrame(columns=columns)
    result = pd.concat(parts, ignore_index=True)
    return result.sort_values(["country_code", "hour_utc"]).reset_index(drop=True)[columns]


def hours_in_month(month, tz):
    """BR3: number of local hours in a month, e.g. 743 in March and 745 in October."""
    start = pd.Timestamp(f"{month}-01").tz_localize(tz)
    end = (pd.Timestamp(f"{month}-01") + pd.offsets.MonthBegin(1)).tz_localize(tz)
    return int((end - start) / pd.Timedelta(hours=1))


def wind_solar_share(wind, solar, total):
    """BR4: share of wind and solar in total net generation; missing when an input is missing."""
    return (wind + solar) / total


def renewable_band(shares):
    """BR5 for one country's months, given in month order.

    The top third of the months by share is "high", the bottom third "low", the rest "mid".
    Equal shares are ranked by month (the earlier month ranks lower). A month without a
    share gets no band.
    """
    ranks = shares.rank(method="first")
    n = shares.notna().sum()
    bands = pd.Series(None, index=shares.index, dtype="object")
    bands[ranks <= n / 3] = "low"
    bands[(ranks > n / 3) & (ranks <= 2 * n / 3)] = "mid"
    bands[ranks > 2 * n / 3] = "high"
    return bands


def price_gap(fact):
    """BR6: per country, the mean monthly price of its high-renewable months minus that of its
    low-renewable months (EUR/MWh). A negative gap means power was cheaper when wind and solar
    were high. Also returns the mean number of negative-price hours per month in each band.
    """
    rows = []
    for country, months in fact.groupby("country_name"):
        high = months[months["renewable_band"] == "high"]
        low = months[months["renewable_band"] == "low"]
        rows.append({
            "country_name": country,
            "high_months": len(high),
            "low_months": len(low),
            "high_avg_price": high["avg_price_eur_mwh"].mean(),
            "low_avg_price": low["avg_price_eur_mwh"].mean(),
            "high_neg_hours": high["negative_price_hours"].mean(),
            "low_neg_hours": low["negative_price_hours"].mean(),
        })
    columns = ["country_name", "high_months", "low_months", "high_avg_price", "low_avg_price",
               "high_neg_hours", "low_neg_hours"]
    gaps = pd.DataFrame(rows, columns=columns)
    gaps["price_gap"] = gaps["high_avg_price"] - gaps["low_avg_price"]
    return gaps.sort_values("price_gap").reset_index(drop=True)
