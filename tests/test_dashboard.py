import pandas as pd
import pytest

import run_pipeline
from dashboard.app import create_app, load_data, make_figures
from tests.test_pipeline_offline import ARGS, write_fixtures


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    """The warehouse built by an offline pipeline run on the small fixtures."""
    tmp = tmp_path_factory.mktemp("dash")
    write_fixtures(tmp / "raw")
    db = tmp / "warehouse.duckdb"
    run_pipeline.main(ARGS + ["--raw-dir", str(tmp / "raw"), "--db", str(db), "--log-dir", str(tmp / "logs")])
    return load_data(db)


def test_load_data_missing_db_returns_none(tmp_path):
    assert load_data(tmp_path / "missing.duckdb") is None


def test_load_data_joins_the_dimensions(data):
    assert len(data) == 14
    assert {"country_name", "month", "year", "avg_price_eur_mwh", "wind_solar_share",
            "renewable_band", "negative_price_hours", "is_complete_month"} <= set(data.columns)


def three_months():
    """France with one low-, one mid- and one high-renewable month (thirds need 3 months)."""
    return pd.DataFrame({
        "country_name": "France", "country_code": "FR", "month": ["2025-01", "2025-02", "2025-03"],
        "year": 2025, "avg_price_eur_mwh": [100.0, 80.0, 50.0], "negative_price_hours": [0, 5, 40],
        "wind_solar_share": [0.1, 0.2, 0.3], "renewable_band": ["low", "mid", "high"],
        "is_complete_month": True,
    })


def test_figures_for_one_country():
    headline, scatter, gap_bars, negative_bars, table = make_figures(three_months(), ["France"], [2025, 2025])
    assert "in 1 of 1 countries, by 50 €/MWh" in headline
    assert "France" in headline
    assert {trace.name for trace in scatter.data} <= {"low", "mid", "high"}
    assert list(gap_bars.data[0].y) == ["France"]
    assert len(table.children[1].children) == 1  # one body row


def test_figures_with_empty_selection(data):
    headline, scatter, gap_bars, negative_bars, table = make_figures(data, [], [2022, 2026])
    assert "Select at least one country" in headline
    assert len(scatter.data) == 0 and len(gap_bars.data) == 0 and len(negative_bars.data) == 0


def test_app_without_warehouse_explains_what_to_do(tmp_path):
    app = create_app(tmp_path / "missing.duckdb")
    assert "python run_pipeline.py" in str(app.layout)


def test_table_shows_a_dash_when_a_band_is_missing():
    no_high = three_months().assign(renewable_band=["low", "mid", "mid"])
    _, _, _, _, table = make_figures(no_high, ["France"], [2025, 2025])
    cells = [td.children for td in table.children[1].children[0].children]
    assert "nan" not in " ".join(cells)
    assert cells[1] == "–"  # no high-renewable month: no price to show
