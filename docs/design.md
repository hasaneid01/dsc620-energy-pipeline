# Design: Renewables and Wholesale Electricity Prices pipeline

DSC 620 course project, Hasan Eid (202004902), working alone. Written 2026-11-27.
Final submission due **2026-12-08, 9:00 AM** (repository tagged `v1.0`, report PDF, slides PDF).

## 1. Intent

The pipeline answers the validated question: *since the 2022 energy crisis, have European countries
with a higher share of wind and solar generation had lower day-ahead prices and more negative-price
hours, and which countries benefited most?* It covers 7 countries (Germany as bidding zone DE-LU,
France, Poland, Netherlands, Belgium, Austria, Czechia), from January 2022 to the latest month.

The answer is two charts and one number per country: monthly wind+solar share against the average
price and against negative-price hours, and the price gap between each country's high- and
low-renewable months.

- **Goals:** every "Alone" requirement in the course sheet; every point in the instructor's
  feedback; one bonus extension (continuous integration).
- **Non-goals:** a third source, incremental extraction, gas prices, forecasting, a second
  extension. The bonus is capped at one extension for a solo project, so a second one earns nothing.
- **Anti-goals:** code too clever to explain in the questions after the talk (10 points,
  individual); anything that breaks "fresh clone → follow the README → it runs" (−10); committing
  `.env`, data or course material.

## 2. Requirements → where they are met

| Requirement (sheet or instructor feedback) | Where |
|---|---|
| 2 sources of 2 types, at least one an API | Energy-Charts API, Eurostat TSV file |
| Raw kept untouched, manifest, re-run replaces and never duplicates | §4 |
| Keys in `.env` (none needed; `.env.example` still provided) | §9 |
| Pagination, errors, rate limits, politeness | §4 |
| One staging table per source; ≥1 join with row-count checks; ≥1 business rule | §5 |
| 15-minute and hourly prices aggregated to one grain; negative-price hour defined | BR1, BR2 |
| UTC converted to local time; 23- and 25-hour days | BR3 |
| Eurostat value/flag split, spaces stripped, `:` never read as zero | §5 |
| Zone ↔ country mapping table, tested | `seeds/countries.csv`, unit test, data test |
| "High-renewable month" as a business rule | BR5 |
| ≥5 data tests on every run, quarantine table, row counts that add up | §6 |
| Star schema: 1 fact with a stated grain, ≥2 dimensions; idempotent load | §7 |
| Dash app with 2 charts and 1 interactive filter | §8 (3 charts, 2 filters) |
| ≥3 unit tests (pytest) | §9 (about 8) |
| One command, a log, safe re-run | `run_pipeline.py`, §9 |
| Report says the result is an association (gas prices also drive power prices) | §10 |
| Bonus: CI runs unit tests and a small end-to-end run on every push | §9 |

## 3. Architecture

```
Energy-Charts API ──┐                      ┌─ quality: data tests ─→ quarantine
                    ├→ data/raw/ (+manifest)→ staging ─→ joins + business rules ─→ star schema ─→ Dash
Eurostat TSV file ──┘                      └─ (DuckDB schema "staging")          (DuckDB "main")
```

Tools: Python 3.12, requests, pandas, DuckDB (one file, `data/warehouse.duckdb`), Dash and Plotly,
pytest, python-dotenv, GitHub Actions. Parsing and staging use pandas. The warehouse DDL and the
load are SQL in DuckDB.

```
run_pipeline.py          one command: extract → stage → test → model → load
src/extract/             common.py (HTTP + manifest), prices.py, generation.py
src/transform/           staging.py (one function per source), model.py (joins, business rules)
src/quality/             tests.py (data tests + quarantine)
src/load/                schema.sql, load.py
seeds/countries.csv      bidding zone ↔ Eurostat code ↔ name ↔ ISO-3 ↔ time zone
dashboard/app.py
tests/                   pytest unit tests and small fixtures
docs/                    design.md, diagrams, report, slides, proposal/
.github/workflows/ci.yml
```

## 4. Extract

Both extractors already exist (`src/extract/`, from the proposal). Changes:

- **Prices:** one GET per zone per calendar year, 2022 to the current year (7 × 5 = 35 calls),
  each saved to `data/raw/prices/<zone>/<year>.json`. A re-run overwrites the same files, so raw
  files never overlap. This was checked on 2026-11-27: one call returned all 8,760 hours of 2022,
  and the API reads dates as local days, so each year's file begins at local midnight.
- **Generation:** the whole dataset is saved to the fixed path `data/raw/generation/nrg_cb_pem.tsv.gz`.
  The proposal version used a dated name, which created a new file every day.
- **`polite_get`:** it now also retries on timeouts and dropped connections, not only on HTTP
  429 and 5xx. It respects `Retry-After`, and the User-Agent carries a contact email from `.env`.
  The 5-second wait between calls stays.
- **Manifest:** it is rewritten on each extraction run, so it lists exactly the raw files that
  exist now (source, URL, time, number of records).
- A failed extraction stops the run before staging, so the warehouse is never loaded from partial
  data. `--skip-extract` reuses the raw files already saved; it is used for the live demo and for
  the re-run proof.

## 5. Transform

**Staging, one table per source:**

- `staging.stg_prices`: zone, `ts_utc`, `price_eur_mwh`, `resolution_min` (60 until 2025-09-30,
  15 from 2025-10-01 local time). Exact duplicate rows are removed and counted.
- `staging.stg_generation`: the wide TSV melted to long form, with columns geo, siec, fuel
  (wind, solar or total), month, `raw_value`, `value`, `flag`. Each cell is split into a value and
  a flag (`"24630.691 e"` → 24630.691 and `e`; `": "` → NULL). In scope: unit GWH (the file also
  holds percent rows), siec RA300/RA400/TOTAL, the 7 countries, months from 2022-01. Each scope
  filter's count is logged.
- `staging.ref_country`: loaded from `seeds/countries.csv`.

**Business rules** (documented in code and in the report):

| | Rule |
|---|---|
| BR1 | Hourly price = mean of the hour's four quarter-hour prices (from 2025-10-01); before that, the published hourly price. |
| BR2 | Negative-price hour = an hour whose hourly price (BR1) is below 0 €/MWh. Zero is not negative. |
| BR3 | Hours are assigned to days and months in each country's local time zone, so March has 743 hours and October 745. |
| BR4 | Wind and solar share = (wind + solar) / total net generation, per country and month. NULL if any of the three is missing. |
| BR5 | Renewable band per country: rank the country's months by share (ties broken by month). The top third is "high", the bottom third is "low", the rest is "mid". |
| BR6 | Price gap = mean monthly price in "high" months − mean in "low" months, per country. A negative gap means cheaper when renewables are high. |
| BR7 | A price month is complete when every local hour has a price. Incomplete months (the current one) are kept but flagged, and left out of BR5, BR6 and the charts. |

**Joins** (two joins with row-count checks): a spine of every country × every month from 2022-01 to
the latest price month, then a LEFT JOIN of the monthly prices, then a LEFT JOIN of the monthly
generation. The row count must equal the spine count after each join; if not, the run stops,
because a join that multiplies rows is a bug. Unmatched rows are counted and logged. For example,
months Eurostat has not published yet keep NULL generation; they are not dropped.

## 6. Data tests and quarantine

Every run runs every test. Rows that fail go to `quarantine` (test name, table, record key, record
as JSON, reason), which is rebuilt on each run. Severity: **stop** aborts the run with exit code 1;
**quarantine** sets the rows aside; **warn** only logs.

| # | Test | Table | Severity |
|---|---|---|---|
| 1 | each raw price file has records | raw prices | stop |
| 2 | `price_eur_mwh` not null | stg_prices | quarantine |
| 3 | (zone, `ts_utc`) unique: conflicting duplicates are quarantined | stg_prices | quarantine |
| 4 | price between −500 and 5,000 €/MWh (outside the auction's limits) | stg_prices | quarantine |
| 5 | zone and geo exist in the mapping table (relationship) | both staging tables | quarantine |
| 6 | generation value ≥ 0; flag in the known set (e, p, n, u, d, c) | stg_generation | quarantine / warn |
| 7 | wind + solar ≤ total (share between 0 and 1) | monthly generation | quarantine |
| 8 | every complete month has all its local hours | monthly prices | warn |
| 9 | fact key (country, month) unique; foreign keys exist in the dimensions | fact | stop |

At the end of each run the log shows the row accounting per source: rows extracted = staged +
duplicates removed, and staged = passed + quarantined. Then the hours aggregated and the fact
rows loaded.

## 7. Warehouse (star schema in DuckDB)

- **`fact_country_month`.** Grain: one country and one calendar month in local time. The monthly
  grain is set by the coarsest source: Eurostat is monthly, so a finer fact would repeat the
  generation values. Columns: `country_key`, `month_key`, `avg_price_eur_mwh`, `min_price`,
  `max_price`, `negative_price_hours`, `hours_with_price`, `hours_in_month`, `is_complete_month`,
  `wind_gwh`, `solar_gwh`, `total_gwh`, `wind_solar_share`, `generation_flags`, `renewable_band`.
- **`dim_country`:** key, name, Eurostat code, bidding zone, ISO-3, time zone.
- **`dim_month`:** key (YYYYMM), year, month, name, quarter, season, hours in the month.
- **Idempotent load:** one transaction drops and recreates the tables (primary and foreign keys
  declared) and inserts. The log prints each table's row count and checksum, and a second run
  prints the same values. The report shows this as the re-run proof.

## 8. Dashboard (`dashboard/app.py`)

The app reads the warehouse read-only.

- **Filters:** a country checklist and a year-range slider. One callback updates everything.
- **Headline:** a sentence with the answer for the selected countries.
- **Chart 1:** wind+solar share (x) against average price (y), one point per country-month,
  colored by country.
- **Chart 2:** share against negative-price hours.
- **Chart 3:** the price gap (BR6) per country, sorted, which answers "who benefited most".

## 9. Engineering

- `python run_pipeline.py [--skip-extract] [--start 2022-01-01]` logs to the console and to
  `logs/pipeline.log`.
- `.env.example` defines `CONTACT_EMAIL`, `DUCKDB_PATH` and `REQUEST_WAIT_SECONDS`.
- `requirements.txt` pins every package.
- **Unit tests (pytest):**
  1. Eurostat cell parser.
  2. Quarter-hour to hourly aggregation, and the negative-hour rule.
  3. DST: 23-, 24- and 25-hour days; 743 hours in March.
  4. Renewable bands.
  5. The mapping table: 7 rows, 1:1, valid time zones.
  6. A retry on HTTP 429, mocked.
  7. Loading twice gives identical tables.
  8. Quarantine accounting adds up.
- **CI (bonus), `.github/workflows/ci.yml`:** on every push it installs the requirements, runs
  pytest, then a small live run (`python run_pipeline.py --start 2026-08-01`: 7 API calls plus the
  Eurostat file) and checks that the fact table is not empty. If the live API proves flaky from
  CI, the run switches to committed fixtures.
- **Git:** the repository starts now, with one commit per step. A GitHub repo is created and
  pushed only after Hasan confirms public versus private-with-instructor. Hasan tags `v1.0`.

## 10. Documents

- **README:** the question, the sources, how to run from a fresh clone, a dashboard screenshot and
  a CI badge.
- **Diagrams:** architecture and star schema, in Mermaid in the README and as images for the report.
- **Report PDF**, 6–8 pages, using the sheet's 10-section structure. It uses real numbers from the
  final run and says plainly that gas prices also drive electricity prices: the result is an
  association, not proof of cause. Written in LaTeX in the proposal's style and compiled with
  Tectonic, installed through Homebrew.
- **Slides PDF** for the 10-minute talk with the live demo. The tool is chosen at that step.
- **AI disclosure:** drafted honestly (an AI coding assistant wrote the code and drafts). Hasan
  adds what was reviewed and changed.
- **Q&A prep sheet** in `course/` (not committed): what each file does, line by line where it
  matters, and likely questions with answers.

## 11. Calls made by Claude (Hasan to check)

- DuckDB as the warehouse; pandas for staging, SQL for the load.
- The fact keeps months without generation data (NULL generation) instead of dropping them.
- Yearly API chunks, a fixed Eurostat file name, the manifest rewritten each run.
- Severity levels and 9 data tests, although a solo project needs only 5.
- Price bounds of −500 to 5,000 €/MWh.
- Limitations stated rather than solved: DE-LU includes Luxembourg but Eurostat's DE does not;
  gas prices are not modeled; high-renewable months fall mostly in later years, when gas prices
  had already eased.

## 12. Left to the builder

Exact column names, chart styling, fixture contents, the slide tool, and the wording of logs.
