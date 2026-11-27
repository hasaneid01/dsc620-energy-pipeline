-- Warehouse schema (DuckDB). src/load/load.py runs this file inside one transaction on every run:
-- the tables are dropped and created again, so a re-run produces exactly the same tables.

CREATE SCHEMA IF NOT EXISTS staging;

DROP TABLE IF EXISTS fact_country_month;  -- dropped first: it references the dimensions
DROP TABLE IF EXISTS dim_country;
DROP TABLE IF EXISTS dim_month;
DROP TABLE IF EXISTS quarantine;

CREATE TABLE dim_country (
    country_key   INTEGER PRIMARY KEY,
    country_code  VARCHAR NOT NULL UNIQUE,   -- Eurostat code, e.g. DE
    bidding_zone  VARCHAR NOT NULL UNIQUE,   -- price zone, e.g. DE-LU
    country_name  VARCHAR NOT NULL,
    iso3          VARCHAR NOT NULL,
    timezone      VARCHAR NOT NULL
);

CREATE TABLE dim_month (
    month_key     INTEGER PRIMARY KEY,       -- YYYYMM, e.g. 202403
    month         VARCHAR NOT NULL UNIQUE,   -- 'YYYY-MM'
    month_start   DATE NOT NULL,
    year          INTEGER NOT NULL,
    month_number  INTEGER NOT NULL,
    month_name    VARCHAR NOT NULL,
    quarter       INTEGER NOT NULL,
    season        VARCHAR NOT NULL
);

-- Grain: one row per country and calendar month (local time).
CREATE TABLE fact_country_month (
    country_key          INTEGER NOT NULL REFERENCES dim_country (country_key),
    month_key            INTEGER NOT NULL REFERENCES dim_month (month_key),
    avg_price_eur_mwh    DOUBLE,
    min_price_eur_mwh    DOUBLE,
    max_price_eur_mwh    DOUBLE,
    negative_price_hours INTEGER,
    hours_with_price     INTEGER NOT NULL,
    hours_in_month       INTEGER,
    is_complete_month    BOOLEAN NOT NULL,
    wind_gwh             DOUBLE,
    solar_gwh            DOUBLE,
    total_gwh            DOUBLE,
    wind_solar_share     DOUBLE,
    generation_flags     VARCHAR,             -- Eurostat flags of the month's values, e.g. 'e'
    renewable_band       VARCHAR CHECK (renewable_band IN ('low', 'mid', 'high')),
    PRIMARY KEY (country_key, month_key)
);

-- Rows set aside by the data tests, with the reason (see src/quality/checks.py).
CREATE TABLE quarantine (
    check_name   VARCHAR NOT NULL,
    table_name   VARCHAR NOT NULL,
    record_key   VARCHAR NOT NULL,
    reason       VARCHAR NOT NULL,
    record_json  VARCHAR NOT NULL
);
