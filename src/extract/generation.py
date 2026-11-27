"""Source 2 (file): Eurostat monthly net electricity generation by fuel (dataset nrg_cb_pem).

Eurostat's bulk-download service returns the whole dataset as one gzip-compressed TSV file
(one row per country x fuel x unit, one column per month). It is saved untouched in
data/raw/generation/nrg_cb_pem_<date>.tsv.gz.
Usage: python3 -m src.extract.generation
"""
import gzip
from datetime import date

from src.extract.common import RAW_DIR, polite_get, write_manifest

DATASET = "nrg_cb_pem"
FILE_URL = (f"https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data/{DATASET}/"
            "?format=TSV&compressed=true")


def extract():
    response = polite_get(FILE_URL, wait_between=0, timeout=120)
    data = response.content
    is_gzip = data[:2] == b"\x1f\x8b"  # gzip files start with these two bytes
    out = RAW_DIR / "generation" / f"{DATASET}_{date.today().isoformat()}.tsv{'.gz' if is_gzip else ''}"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)  # raw file, untouched; re-run the same day overwrites
    lines = (gzip.decompress(data) if is_gzip else data).decode("utf-8").splitlines()
    n_rows = len(lines) - 1                    # one row per country x fuel x unit
    n_months = len(lines[0].split("\t")) - 1   # one column per month
    write_manifest("eurostat", FILE_URL, out, n_rows)
    return out, n_rows, n_months


def main():
    out, n_rows, n_months = extract()
    print(f"Saved {out.name}: {n_rows} rows (country x fuel x unit) x {n_months} monthly columns")


if __name__ == "__main__":
    main()
