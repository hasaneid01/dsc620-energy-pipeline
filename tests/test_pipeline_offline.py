"""End-to-end run of the pipeline on small fixture files (no network): python run_pipeline.py --skip-extract."""
import gzip
import json

import duckdb
import pandas as pd
import pytest

import run_pipeline
from src.config import load_countries

ARGS = ["--skip-extract", "--start", "2026-08-01"]


def write_fixtures(raw_dir):
    """August and September 2026 for the 7 zones, and the matching Eurostat rows."""
    hours = pd.date_range("2026-07-31 22:00", "2026-09-30 21:00", freq="h", tz="UTC")  # local Aug 1 - Sep 30
    for i, zone in enumerate(load_countries()["bidding_zone"]):
        prices = [round(60 + 40 * ((h % 24) - 12) / 12 + i, 2) for h in range(len(hours))]  # dips below 0 at night
        if zone == "FR":
            prices[5] = None  # one missing price, to be quarantined
        path = raw_dir / "prices" / zone / "2026.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"unix_seconds": [int(t.timestamp()) for t in hours], "price": prices}))

    lines = ["freq,siec,unit,geo\\TIME_PERIOD\t2026-07 \t2026-08 \t2026-09 "]
    for code in load_countries()["country_code"]:
        missing = code == "BE"  # Belgium has not published September yet
        lines.append(f"M,RA300,GWH,{code}\t10.0 \t10.0 \t{': ' if missing else '12.0 '}")
        lines.append(f"M,RA400,GWH,{code}\t20.0 e\t25.0 \t{': ' if missing else '18.0 '}")
        lines.append(f"M,TOTAL,GWH,{code}\t100.0 \t100.0 \t{': ' if missing else '90.0 '}")
    generation = raw_dir / "generation" / "nrg_cb_pem.tsv.gz"
    generation.parent.mkdir(parents=True)
    generation.write_bytes(gzip.compress("\n".join(lines).encode("utf-8")))


@pytest.fixture
def paths(tmp_path):
    raw, db, logs = tmp_path / "raw", tmp_path / "warehouse.duckdb", tmp_path / "logs"
    write_fixtures(raw)
    return ARGS + ["--raw-dir", str(raw), "--db", str(db), "--log-dir", str(logs)], db, logs, raw


def test_pipeline_end_to_end(paths):
    args, db, logs, _ = paths
    assert run_pipeline.main(args) == 0
    with duckdb.connect(str(db), read_only=True) as con:
        assert con.execute("SELECT count(*) FROM fact_country_month").fetchone()[0] == 14  # 7 x 2 months
        assert con.execute("SELECT count(*) FROM quarantine").fetchone()[0] == 1
        be_september = con.execute("""
            SELECT f.wind_solar_share FROM fact_country_month f
            JOIN dim_country c USING (country_key) WHERE c.country_code = 'BE' AND f.month_key = 202609
        """).fetchone()[0]
        assert be_september is None
    summary = json.loads((logs / "last_run.json").read_text())
    assert summary["status"] == "ok"
    prices = summary["sources"]["prices"]
    assert prices["staged"] == prices["passed"] + prices["quarantined"]


def test_second_run_changes_nothing(paths):
    args, _, logs, _ = paths
    run_pipeline.main(args)
    first = json.loads((logs / "last_run.json").read_text())["tables"]
    run_pipeline.main(args)
    second = json.loads((logs / "last_run.json").read_text())["tables"]
    assert first == second


def test_empty_raw_file_stops_without_loading(paths):
    args, db, _, raw = paths
    (raw / "prices" / "AT" / "2026.json").write_text(json.dumps({"unix_seconds": [], "price": []}))
    assert run_pipeline.main(args) == 1
    assert not db.exists()


def test_skip_extract_without_raw_files_says_what_to_do(tmp_path):
    args = ["--skip-extract", "--raw-dir", str(tmp_path / "raw"), "--db", str(tmp_path / "w.duckdb"),
            "--log-dir", str(tmp_path / "logs")]
    assert run_pipeline.main(args) == 1
    summary = json.loads((tmp_path / "logs" / "last_run.json").read_text())
    assert summary["status"] == "stopped"
    assert "without --skip-extract" in summary["error"]
