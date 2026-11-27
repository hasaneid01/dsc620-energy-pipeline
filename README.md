# Renewables and Wholesale Electricity Prices in Europe

[![CI](https://github.com/captainshia/dsc620-energy-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/captainshia/dsc620-energy-pipeline/actions/workflows/ci.yml)

DSC 620 Data Engineering course project, Lebanese American University. Hasan Eid (202004902).

**Question.** Since the 2022 energy crisis, have European countries with a higher share of wind and
solar generation had lower day-ahead electricity prices and more negative-price hours, and which
countries have benefited the most?

**Who asks it.** Energy-policy analysts weighing further renewable investment, traders and large
industrial consumers planning around price swings, and regulators tracking how the 2022 crisis eased.

**Answer** (run of 27 November 2026, January 2022 to September 2026): in all seven countries, the
months with the highest wind and solar share were cheaper than the months with the lowest share, by
80 €/MWh on average. Belgium gained the most (−118 €/MWh). In those months, Belgium also had 49
negative-price hours per month, against 7.

Most of that gap comes from 2022, when gas prices peaked and shares were at their lowest. From 2023
on, the gap is 20 €/MWh on average, and in Austria it reverses. Comparing months only within the
same year, high-renewable months are still cheaper in all seven countries, by 31 €/MWh on average.
Negative-price hours rise clearly with the share. This is an association, not proof of cause: gas
prices also drive electricity prices, and they fell from their 2022 peak while wind and solar grew.

![Dashboard](docs/img/dashboard.png)

## Sources

| | Energy-Charts day-ahead prices | Eurostat monthly generation (`nrg_cb_pem`) |
|---|---|---|
| Type | REST API, JSON | File: gzip-compressed TSV of the whole dataset |
| URL | <https://api.energy-charts.info/price> | <https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data/nrg_cb_pem/?format=TSV&compressed=true> |
| Access | one GET per bidding zone and year; 5 s pause, retries on 429/5xx/network errors | one download over HTTPS |
| Key | none | none |
| Volume | 514,941 prices (7 zones, hourly until 30 Sep 2025, then every 15 min) | 1,842 rows × 225 months; 1,197 values in scope |
| Updates | daily | monthly |
| Terms | CC BY 4.0 (Bundesnetzagentur \| SMARD.de), stated in every response | reuse allowed with acknowledgement |

Countries: Austria, Belgium, Czechia, France, Germany (bidding zone DE-LU), Netherlands, Poland.
The mapping between Eurostat codes and price zones is `seeds/countries.csv`.

## Architecture

```mermaid
flowchart LR
    A[Energy-Charts API] -->|prices.py| R[(data/raw<br/>untouched files<br/>+ manifest.jsonl)]
    B[Eurostat TSV file] -->|generation.py| R
    R --> S[staging<br/>stg_prices, stg_generation]
    S --> Q{data tests}
    Q -->|failing rows| X[(quarantine)]
    Q -->|passing rows| M[business rules<br/>hourly, local time, monthly, bands]
    M --> W[(DuckDB warehouse<br/>star schema)]
    W --> D[Dash dashboard]
```

## Star schema

Grain of the fact table: **one country and one calendar month** (local time). Eurostat is monthly, so
the coarsest source sets the grain.

```mermaid
erDiagram
    dim_country ||--o{ fact_country_month : country_key
    dim_month ||--o{ fact_country_month : month_key
    dim_country {
        int country_key PK
        varchar country_code
        varchar bidding_zone
        varchar country_name
        varchar iso3
        varchar timezone
    }
    dim_month {
        int month_key PK
        varchar month
        date month_start
        int year
        int quarter
        varchar season
    }
    fact_country_month {
        int country_key FK
        int month_key FK
        double avg_price_eur_mwh
        int negative_price_hours
        int hours_with_price
        bool is_complete_month
        double wind_gwh
        double solar_gwh
        double total_gwh
        double wind_solar_share
        varchar renewable_band
    }
```

## How to run (from a fresh clone)

You need Python 3.12 and an internet connection.

```bash
git clone https://github.com/captainshia/dsc620-energy-pipeline.git && cd dsc620-energy-pipeline
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # optional: no key is needed; you may add a contact email

python run_pipeline.py             # extract + transform + test + load (about 7 minutes)
python dashboard/app.py            # then open http://127.0.0.1:8050
pytest                             # 60 tests
```

- `python run_pipeline.py --skip-extract` rebuilds the warehouse from the raw files already saved
  (about 4 seconds). It is used for the live demo and for the re-run proof.
- `python run_pipeline.py --start 2026-08-01` runs a shorter window, as the CI run does.

Each run writes `logs/pipeline.log` and `logs/last_run.json`, which hold row counts, data-test
results and table checksums. Running the pipeline twice prints the same checksum for every table,
which shows that loading is idempotent: each run rebuilds the tables in one transaction instead of
appending.

## Data tests (every run)

| Test | Table | Severity |
|---|---|---|
| every raw price file has records | raw prices | stop |
| price not null | stg_prices | quarantine |
| (zone, time) unique | stg_prices | quarantine |
| price between −500 and 5,000 €/MWh | stg_prices | quarantine |
| zone in the mapping table | stg_prices | quarantine |
| value is a number or `:` | stg_generation | quarantine |
| value not negative | stg_generation | quarantine |
| Eurostat flag is known | stg_generation | warn |
| every mapped country has prices and generation | mapping table | stop |
| wind + solar ≤ total | monthly generation | quarantine |
| past months have every hour | monthly prices | warn |
| fact key unique; foreign keys exist | fact | stop |

The latest run quarantined 192 of 514,941 price rows. France and the Netherlands have no price for
any quarter-hour of 21 November 2026 in the source. The log checks that the counts add up:
staged = passed + quarantined.

## Business rules

| | Rule |
|---|---|
| BR1 | Hourly price = mean of the hour's four quarter-hour prices (from 1 Oct 2025); before, the hourly price. |
| BR2 | Negative-price hour = an hourly price below 0 €/MWh. |
| BR3 | Hours are assigned to days and months in each country's local time (23- and 25-hour days at clock changes). |
| BR4 | Wind and solar share = (wind + solar) / total net generation; missing if any input is missing. |
| BR5 | Renewable band per country: top third of months by share = high, bottom third = low. |
| BR6 | Price gap = mean monthly price of high months − mean of low months. |
| BR7 | Only complete months (every local hour priced) are compared. |

## Repository layout

```
run_pipeline.py        one command: extract → stage → test → model → load
src/extract/           prices.py (API), generation.py (file), common.py (polite HTTP, manifest)
src/transform/         staging.py, rules.py (BR1-BR7), model.py (dimensions, fact, joins)
src/quality/           checks.py (data tests, quarantine)
src/load/              schema.sql, load.py (one transaction, checksums)
seeds/countries.csv    Eurostat code ↔ bidding zone ↔ time zone
dashboard/app.py       the Dash application
tests/                 pytest: unit tests and offline end-to-end runs
docs/                  design, report, slides, proposal, images
.github/workflows/     CI: tests + a small live run on every push
```

## Limitations

- The result is an association: gas prices, demand and interconnection also move prices.
- The DE-LU bidding zone includes Luxembourg; Eurostat's DE figures do not.
- Eurostat publishes with a delay of one to two months, so the latest months have prices but no
  generation yet. They stay in the fact table with empty generation measures.

## Credits

Price data: Energy-Charts / Fraunhofer ISE, from Bundesnetzagentur | SMARD.de (CC BY 4.0).
Generation data: © European Union, Eurostat. Raw data is not committed to this repository.
The report describes how an AI assistant was used.
