"""From the tested staging tables to the star schema: monthly measures, dimensions, and the fact.

Grain of the fact table: one country and one calendar month (in local time).
The coarsest source sets the grain: Eurostat publishes generation per month.
"""
import pandas as pd

from src.quality.checks import DataTestFailure
from src.transform.rules import hours_in_month, is_negative_hour, renewable_band, wind_solar_share

SEASONS = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
           6: "summer", 7: "summer", 8: "summer", 9: "autumn", 10: "autumn", 11: "autumn"}

FACT_COLUMNS = [
    "country_key", "month_key",
    "avg_price_eur_mwh", "min_price_eur_mwh", "max_price_eur_mwh",
    "negative_price_hours", "hours_with_price", "hours_in_month", "is_complete_month",
    "wind_gwh", "solar_gwh", "total_gwh", "wind_solar_share", "generation_flags",
    "renewable_band",
]


def monthly_prices(hourly_local, countries):
    """Price measures per country and local month, from the hourly prices (BR2, BR7)."""
    hourly_local = hourly_local.assign(is_negative=is_negative_hour(hourly_local["price_eur_mwh"]))
    monthly = hourly_local.groupby(["country_code", "month"], as_index=False).agg(
        avg_price_eur_mwh=("price_eur_mwh", "mean"),
        min_price_eur_mwh=("price_eur_mwh", "min"),
        max_price_eur_mwh=("price_eur_mwh", "max"),
        negative_price_hours=("is_negative", "sum"),
        hours_with_price=("price_eur_mwh", "size"),
    )
    tz_of = dict(zip(countries["country_code"], countries["timezone"]))
    monthly["hours_in_month"] = [hours_in_month(month, tz_of[country])
                                 for country, month in zip(monthly["country_code"], monthly["month"])]
    monthly["is_complete_month"] = monthly["hours_with_price"] == monthly["hours_in_month"]  # BR7
    return monthly


def monthly_generation(generation):
    """Wind, solar and total generation side by side, one row per country and month (BR4)."""
    wide = (generation.pivot(index=["country_code", "month"], columns="fuel", values="value")
            .reindex(columns=["wind", "solar", "total"]))
    wide.columns = ["wind_gwh", "solar_gwh", "total_gwh"]
    wide = wide.reset_index()
    wide["wind_solar_share"] = wind_solar_share(wide["wind_gwh"], wide["solar_gwh"], wide["total_gwh"])

    # Eurostat flags of the month's three values, e.g. "e" when one of them is estimated
    flags = (generation.dropna(subset=["flag"])
             .groupby(["country_code", "month"])["flag"]
             .agg(lambda month_flags: "".join(sorted(set(month_flags))))
             .rename("generation_flags").reset_index())
    return wide.merge(flags, on=["country_code", "month"], how="left")


def build_dim_country(countries):
    """Country dimension. The surrogate key follows the order of the country codes."""
    dim = countries.sort_values("country_code").reset_index(drop=True)
    dim.insert(0, "country_key", range(1, len(dim) + 1))
    return dim[["country_key", "country_code", "bidding_zone", "country_name", "iso3", "timezone"]]


def build_dim_month(start_month, end_month):
    """Month dimension, one row per month from start_month to end_month ("YYYY-MM")."""
    starts = pd.date_range(f"{start_month}-01", f"{end_month}-01", freq="MS")
    return pd.DataFrame({
        "month_key": starts.year * 100 + starts.month,  # e.g. 202403
        "month": starts.strftime("%Y-%m"),
        "month_start": starts.date,
        "year": starts.year,
        "month_number": starts.month,
        "month_name": starts.strftime("%b"),
        "quarter": starts.quarter,
        "season": starts.month.map(SEASONS),
    })


def check_row_count(before, after, step):
    """A LEFT JOIN must keep the row count; more rows means a key is duplicated on the right."""
    if len(after) != len(before):
        raise DataTestFailure(f"{step}: {len(before)} rows before, {len(after)} after - duplicated key")


def build_fact(dim_country, dim_month, m_prices, m_gen):
    """The fact table and the row counts of its joins.

    A spine of every country x every month is built first. Each source is then attached with a
    LEFT JOIN, so a month that a source has not published keeps its row, with empty measures.
    """
    spine = dim_country[["country_key", "country_code"]].merge(
        dim_month[["month_key", "month"]], how="cross")
    counts = {"spine_rows": len(spine)}

    fact = spine.merge(m_prices, on=["country_code", "month"], how="left", indicator="price_match")
    check_row_count(spine, fact, "join with monthly prices")
    matched = int((fact["price_match"] == "both").sum())
    counts["months_without_prices"] = len(fact) - matched
    counts["price_months_outside_window"] = len(m_prices) - matched

    joined = fact.merge(m_gen, on=["country_code", "month"], how="left", indicator="generation_match")
    check_row_count(fact, joined, "join with monthly generation")
    fact = joined
    matched = int((fact["generation_match"] == "both").sum())
    counts["months_without_generation"] = len(fact) - matched
    counts["generation_months_outside_window"] = len(m_gen) - matched
    counts["months_without_share"] = int(fact["wind_solar_share"].isna().sum())

    fact["is_complete_month"] = fact["is_complete_month"].eq(True)  # no prices: not complete
    fact["hours_with_price"] = fact["hours_with_price"].fillna(0)

    # BR5 on the months that can be compared: a complete price month with a known share
    fact = fact.sort_values(["country_key", "month_key"]).reset_index(drop=True)
    comparable_share = fact["wind_solar_share"].where(fact["is_complete_month"])
    fact["renewable_band"] = comparable_share.groupby(fact["country_key"]).transform(renewable_band)

    for column in ["negative_price_hours", "hours_with_price", "hours_in_month"]:
        fact[column] = fact[column].astype("Int64")  # whole numbers that may be missing
    return fact[FACT_COLUMNS], counts
