"""Project settings: folder paths, and the optional values of the .env file."""
import os
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")  # does nothing when there is no .env file


def setting(name, default, env=os.environ):
    """Value of an environment variable, or the default when it is unset or blank."""
    value = env.get(name, "").strip()
    return value or default


DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
LOG_DIR = ROOT / "logs"
SEEDS_DIR = ROOT / "seeds"

DUCKDB_PATH = ROOT / setting("DUCKDB_PATH", "data/warehouse.duckdb")
START_DATE = setting("START_DATE", "2022-01-01")
CONTACT_EMAIL = setting("CONTACT_EMAIL", "")
REQUEST_WAIT_SECONDS = float(setting("REQUEST_WAIT_SECONDS", "5"))


def load_countries():
    """The mapping table: one row per country, linking its Eurostat code to its price bidding zone."""
    return pd.read_csv(SEEDS_DIR / "countries.csv", dtype=str, keep_default_na=False)
