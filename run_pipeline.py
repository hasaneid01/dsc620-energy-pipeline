"""Run the whole pipeline with one command: extract, stage, test, model and load.

    python run_pipeline.py                      # full run: download both sources, build the warehouse
    python run_pipeline.py --skip-extract       # rebuild the warehouse from the raw files already saved
    python run_pipeline.py --start 2026-08-01   # a shorter window (used by the CI end-to-end run)

Every run writes logs/pipeline.log and logs/last_run.json (row counts, data tests, checksums).
Running it twice gives the same tables: compare the checksums in the log.
"""
import argparse
import json
import logging
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from src import config
from src.extract.generation import RAW_FILE, extract_generation
from src.extract.prices import extract_prices
from src.load.load import load_warehouse
from src.quality import checks
from src.transform import model, rules, staging

log = logging.getLogger("pipeline")


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Extract, transform, test and load the energy pipeline.")
    parser.add_argument("--skip-extract", action="store_true", help="reuse the raw files already saved")
    parser.add_argument("--start", default=config.START_DATE, help="first day of the analysis, YYYY-MM-DD")
    parser.add_argument("--raw-dir", type=Path, default=config.RAW_DIR)
    parser.add_argument("--db", type=Path, default=config.DUCKDB_PATH)
    parser.add_argument("--log-dir", type=Path, default=config.LOG_DIR)
    return parser.parse_args(argv)


def setup_logging(log_dir):
    """Log to the console and append to logs/pipeline.log."""
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout),
                  logging.FileHandler(log_dir / "pipeline.log", encoding="utf-8")],
        force=True,
    )


def extract(start, raw_dir):
    """Step 1: pull both sources into the raw layer."""
    log.info("1/5 extract")
    counts = extract_prices(int(start[:4]), date.today().year, raw_dir=raw_dir)
    log.info("    prices: %d records in %d raw files", sum(counts.values()), len(counts))
    path, n_rows, n_months = extract_generation(raw_dir=raw_dir)
    log.info("    generation: %d rows x %d months in %s", n_rows, n_months, path.name)


def build(raw_dir, db_path, start_month):
    """Steps 2 to 5: staging, data tests, model and load. Returns the run summary."""
    countries = config.load_countries()
    results = []
    missing = [str(path) for path in (raw_dir / "prices", raw_dir / RAW_FILE) if not path.exists()]
    if missing:
        raise checks.DataTestFailure(f"raw files missing ({', '.join(missing)}): "
                                     "run python run_pipeline.py without --skip-extract first")

    log.info("2/5 staging")
    stg_prices, price_counts = staging.stage_prices(raw_dir)
    stg_generation, generation_counts = staging.stage_generation(raw_dir, countries, start_month)
    log.info("    stg_prices: %d raw records, %d exact duplicates removed, %d staged",
             price_counts["raw_records"], price_counts["exact_duplicates_removed"], price_counts["staged"])
    log.info("    stg_generation: %d raw cells, %d in scope (%d missing ':' kept as NULL)",
             generation_counts["raw_cells"], generation_counts["in_scope_cells"],
             generation_counts["missing_values"])

    log.info("3/5 data tests")
    results.append(checks.check_raw_files_not_empty(price_counts["per_file"]))
    prices_ok, q_prices, found = checks.run_checks(
        stg_prices, "stg_prices", ["bidding_zone", "ts_utc"],
        checks.price_checks(set(countries["bidding_zone"])))
    results += found
    generation_ok, q_generation, found = checks.run_checks(
        stg_generation, "stg_generation", ["country_code", "siec", "month"], checks.generation_checks())
    results += found
    results += checks.check_mapping_coverage(countries, prices_ok, generation_ok)

    log.info("4/5 model")
    hourly = rules.add_local_time(rules.hourly_prices(prices_ok), countries)
    in_window = hourly["month"] >= start_month
    hours_outside_window = int((~in_window).sum())
    hourly = hourly[in_window].reset_index(drop=True)
    m_prices = model.monthly_prices(hourly, countries)
    latest_month = m_prices["month"].max()
    _, _, found = checks.run_checks(m_prices, "monthly_prices", ["country_code", "month"],
                                    checks.monthly_price_checks(latest_month))
    results += found
    m_generation, q_monthly, found = checks.run_checks(
        model.monthly_generation(generation_ok), "monthly_generation", ["country_code", "month"],
        checks.monthly_generation_checks())
    results += found

    dim_country = model.build_dim_country(countries)
    dim_month = model.build_dim_month(start_month, latest_month)
    fact, join_counts = model.build_fact(dim_country, dim_month, m_prices, m_generation)
    _, _, found = checks.run_checks(fact, "fact_country_month", ["country_key", "month_key"],
                                    checks.fact_checks(dim_country, dim_month))
    results += found
    log.info("    %d hourly prices (%d before the window left out) -> %d monthly price rows",
             len(hourly), hours_outside_window, len(m_prices))
    log.info("    joins: %s", join_counts)

    log.info("5/5 load")
    quarantine = pd.concat([q_prices, q_generation, q_monthly], ignore_index=True)
    tables = load_warehouse(
        db_path,
        warehouse={"dim_country": dim_country, "dim_month": dim_month,
                   "fact_country_month": fact, "quarantine": quarantine},
        staging={"stg_prices": stg_prices, "stg_generation": stg_generation,
                 "ref_country": countries, "int_hourly_prices": hourly})
    for table, info in tables.items():
        log.info("    %-26s %8d rows  checksum %s", table, info["rows"], info["checksum"])

    sources = {
        "prices": {**{k: v for k, v in price_counts.items() if k != "per_file"},
                   "files": len(price_counts["per_file"]),
                   "passed": len(prices_ok), "quarantined": len(q_prices)},
        "generation": {**generation_counts, "staged": len(stg_generation),
                       "passed": len(generation_ok), "quarantined": len(q_generation)},
    }
    for name, counts in sources.items():
        adds_up = counts["staged"] == counts["passed"] + counts["quarantined"]
        log.info("    %s: %d staged = %d passed + %d quarantined (%s)", name, counts["staged"],
                 counts["passed"], counts["quarantined"], "counts add up" if adds_up else "MISMATCH")
    log.info("    fact_country_month: %d rows loaded (%d countries x %d months, %s to %s)",
             len(fact), len(dim_country), len(dim_month), start_month, latest_month)

    return {
        "sources": sources,
        "model": {"hourly_prices": len(hourly), "hours_outside_window": hours_outside_window,
                  "monthly_prices": len(m_prices), "monthly_generation": len(m_generation),
                  "monthly_generation_quarantined": len(q_monthly), "joins": join_counts,
                  "fact_rows": len(fact), "first_month": start_month, "latest_month": latest_month},
        "checks": results,
        "tables": tables,
    }


def main(argv=None):
    args = parse_args(argv)
    setup_logging(args.log_dir)
    started = time.time()
    summary = {"started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "arguments": {"start": args.start, "skip_extract": args.skip_extract}}
    log.info("=== pipeline run: start %s, raw files in %s, warehouse %s", args.start, args.raw_dir, args.db)
    try:
        if args.skip_extract:
            log.info("1/5 extract: skipped, the saved raw files are used")
        else:
            extract(args.start, args.raw_dir)
        summary.update(build(args.raw_dir, args.db, args.start[:7]))
        summary["status"] = "ok"
    except checks.DataTestFailure as error:
        log.error("STOP: %s", error)
        log.error("Nothing was loaded: the previous warehouse is unchanged.")
        summary.update(status="stopped", error=str(error))
    except Exception as error:
        log.exception("The run failed")
        summary.update(status="failed", error=repr(error))

    summary["duration_seconds"] = round(time.time() - started, 1)
    log.info("=== %s in %.1f s", summary["status"], summary["duration_seconds"])
    (args.log_dir / "last_run.json").write_text(
        json.dumps(summary, indent=2, default=lambda value: value.item()),  # numpy numbers -> Python
        encoding="utf-8")
    return 0 if summary["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
