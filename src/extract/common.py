"""Shared helpers for the extractors: polite HTTP GET with retries, and the manifest."""
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

RAW_DIR = Path(__file__).resolve().parents[2] / "data" / "raw"
MANIFEST = RAW_DIR / "manifest.jsonl"
USER_AGENT = "DSC620-student-pipeline/0.1 (Lebanese American University course project)"


def polite_get(url, params=None, max_tries=5, wait_between=5.0, timeout=60):
    """GET a URL; on HTTP 429 or a server error, wait 10, 20, 40... seconds and try again."""
    delay = 10
    for attempt in range(1, max_tries + 1):
        response = requests.get(url, params=params, timeout=timeout,
                                headers={"User-Agent": USER_AGENT})
        if response.status_code == 200:
            time.sleep(wait_between)  # be polite to the server before the next request
            return response
        if response.status_code == 429 or response.status_code >= 500:
            print(f"  HTTP {response.status_code}, attempt {attempt}/{max_tries}, waiting {delay}s")
            time.sleep(delay)
            delay *= 2
            continue
        response.raise_for_status()  # other errors (404, 400...) are not worth retrying
    raise RuntimeError(f"Gave up on {url} after {max_tries} attempts")


def write_manifest(source, url, path, n_records):
    """Append one line per saved raw file: source, URL, time, file and number of records."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    entry = {
        "source": source,
        "url": url,
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "file": str(Path(path).relative_to(RAW_DIR)),
        "n_records": n_records,
    }
    with open(MANIFEST, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    return entry
