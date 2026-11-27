import gzip
import json

import pandas as pd
import pytest

from src.transform.staging import parse_eurostat_cell, stage_generation, stage_prices


@pytest.mark.parametrize("cell, expected", [
    ("6411.803 ", (6411.803, None)),
    ("24630.691 e", (24630.691, "e")),
    ("12.5 p", (12.5, "p")),
    (": ", (None, None)),
    (":", (None, None)),
    (": c", (None, "c")),
    ("abc", (None, None)),
    ("", (None, None)),
    (None, (None, None)),
])
def test_parse_cell(cell, expected):
    assert parse_eurostat_cell(cell) == expected


def write_tsv(raw_dir, lines):
    path = raw_dir / "generation" / "nrg_cb_pem.tsv.gz"
    path.parent.mkdir(parents=True)
    path.write_bytes(gzip.compress("\n".join(lines).encode("utf-8")))


def test_stage_generation_scope_and_missing(tmp_path):
    write_tsv(tmp_path, [
        "freq,siec,unit,geo\\TIME_PERIOD\t2021-12 \t2022-01 \t2022-02 ",
        "M,RA300,GWH,FR\t5.0 \t1.5 \t: ",      # in scope; 2021-12 is before the start month
        "M,RA300,PC,FR\t1 \t2 \t3 ",            # percent, not GWh
        "M,RA300,GWH,ES\t1 \t2 \t3 ",           # not one of the 7 countries
        "M,CF,GWH,FR\t1 \t2 \t3 ",              # a fuel we do not use
        "M,RA400,GWH,DE\t1 \t2.5 e\t3 p",
    ])
    stg, counts = stage_generation(tmp_path, start_month="2022-01")
    assert list(stg.columns) == ["country_code", "siec", "fuel", "month", "raw_value", "value", "flag"]
    assert len(stg) == 4
    fr_feb = stg[(stg.country_code == "FR") & (stg.month == "2022-02")].iloc[0]
    assert pd.isna(fr_feb["value"])  # ":" is missing, never zero
    de_jan = stg[(stg.country_code == "DE") & (stg.month == "2022-01")].iloc[0]
    assert (de_jan["fuel"], de_jan["value"], de_jan["flag"]) == ("solar", 2.5, "e")
    assert counts == {"raw_rows": 5, "raw_cells": 15, "in_scope_cells": 4, "missing_values": 1}


def write_prices(raw_dir, zone, name, unix_seconds, prices):
    path = raw_dir / "prices" / zone / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"unix_seconds": unix_seconds, "price": prices}))


def test_stage_prices_removes_exact_duplicates(tmp_path):
    write_prices(tmp_path, "FR", "2024.json", [0, 3600], [10.0, 20.0])
    write_prices(tmp_path, "FR", "2025.json", [3600, 7200], [20.0, None])  # 3600 repeats exactly
    write_prices(tmp_path, "FR", "2026-11-01_2026-11-07.json", [0], [99.0])  # old naming: ignored
    stg, counts = stage_prices(tmp_path)
    assert list(stg.columns) == ["bidding_zone", "ts_utc", "price_eur_mwh", "resolution_min"]
    assert counts == {"raw_records": 4, "exact_duplicates_removed": 1, "staged": 3,
                      "per_file": {"FR/2024": 2, "FR/2025": 2}}
    assert str(stg["ts_utc"].dtype) == "datetime64[ns, UTC]"
    assert stg["price_eur_mwh"].isna().sum() == 1  # a null price stays missing for the data tests


def test_resolution_switch(tmp_path):
    switch = int(pd.Timestamp("2025-09-30 22:00", tz="UTC").timestamp())
    write_prices(tmp_path, "AT", "2025.json", [switch - 3600, switch, switch + 900], [1.0, 2.0, 3.0])
    stg, _ = stage_prices(tmp_path)
    assert list(stg["resolution_min"]) == [60, 15, 15]
