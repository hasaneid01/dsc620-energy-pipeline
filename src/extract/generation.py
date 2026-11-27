"""Source 2 (file): Eurostat monthly net electricity generation by fuel (dataset nrg_cb_pem).

Eurostat's bulk-download service returns the whole dataset as one gzip-compressed TSV file
(one row per frequency x fuel x unit x country, one column per month). It is saved untouched in
data/raw/generation/nrg_cb_pem.tsv.gz; a re-run replaces the file.
Usage: python -m src.extract.generation
"""
import gzip
import logging
from pathlib import Path

from src.config import RAW_DIR
from src.extract.common import polite_get, write_manifest

log = logging.getLogger(__name__)

DATASET = "nrg_cb_pem"
FILE_URL = (f"https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data/{DATASET}/"
            "?format=TSV&compressed=true")
RAW_FILE = Path("generation") / f"{DATASET}.tsv.gz"


def extract_generation(raw_dir=RAW_DIR):
    """Download the whole dataset, save it untouched, return (path, number of rows, number of months)."""
    response = polite_get(FILE_URL, wait_between=0, timeout=120)
    data = response.content
    if data[:2] != b"\x1f\x8b":  # every gzip file starts with these two bytes
        raise ValueError("Eurostat did not return a gzip file")

    out = Path(raw_dir) / RAW_FILE
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)

    lines = gzip.decompress(data).decode("utf-8").splitlines()
    n_rows = len(lines) - 1                   # the first line is the header
    n_months = len(lines[0].split("\t")) - 1  # the first column is the series key
    write_manifest("eurostat", FILE_URL, out, n_rows, raw_dir=raw_dir)
    return out, n_rows, n_months


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    out, n_rows, n_months = extract_generation()
    log.info("Saved %s: %d rows x %d monthly columns", out.name, n_rows, n_months)


if __name__ == "__main__":
    main()
