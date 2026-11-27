import duckdb
import pandas as pd
import pytest

from src.config import load_countries
from src.load.load import load_warehouse
from src.quality.checks import QUARANTINE_COLUMNS
from src.transform.model import FACT_COLUMNS, build_dim_country, build_dim_month


def small_warehouse(fact_rows=((1, 202601), (2, 202601))):
    """Two countries and one month: just enough tables to load."""
    fact = pd.DataFrame([{column: None for column in FACT_COLUMNS} for _ in fact_rows])
    fact["country_key"] = [key for key, _ in fact_rows]
    fact["month_key"] = [month for _, month in fact_rows]
    fact["avg_price_eur_mwh"] = [55.5, 66.6][:len(fact_rows)]
    fact["hours_with_price"] = 744
    fact["is_complete_month"] = True
    fact["renewable_band"] = "high"
    quarantine = pd.DataFrame([["price_not_null", "stg_prices", "FR|t", "price is missing", "{}"]],
                              columns=QUARANTINE_COLUMNS)
    return {
        "dim_country": build_dim_country(load_countries().head(2)),
        "dim_month": build_dim_month("2026-01", "2026-01"),
        "fact_country_month": fact,
        "quarantine": quarantine,
    }


STAGING = {"stg_example": pd.DataFrame({"a": [1, 2], "b": ["x", "y"]})}


def test_load_twice_is_identical(tmp_path):
    db = tmp_path / "warehouse.duckdb"
    first = load_warehouse(db, small_warehouse(), STAGING)
    second = load_warehouse(db, small_warehouse(), STAGING)
    assert first == second
    assert first["fact_country_month"]["rows"] == 2
    assert first["staging.stg_example"]["rows"] == 2
    with duckdb.connect(str(db), read_only=True) as con:
        assert con.execute("SELECT count(*) FROM fact_country_month").fetchone()[0] == 2


def test_fact_primary_key_enforced(tmp_path):
    with pytest.raises(duckdb.ConstraintException):
        load_warehouse(tmp_path / "w.duckdb", small_warehouse(((1, 202601), (1, 202601))), STAGING)


def test_failed_load_keeps_previous_warehouse(tmp_path):
    db = tmp_path / "warehouse.duckdb"
    before = load_warehouse(db, small_warehouse(), STAGING)
    broken = small_warehouse(((1, 202601), (9, 202601)))  # country_key 9 is not in dim_country
    with pytest.raises(duckdb.ConstraintException):
        load_warehouse(db, broken, STAGING)
    with duckdb.connect(str(db), read_only=True) as con:
        assert con.execute("SELECT count(*) FROM fact_country_month").fetchone()[0] == 2
    assert load_warehouse(db, small_warehouse(), STAGING) == before
