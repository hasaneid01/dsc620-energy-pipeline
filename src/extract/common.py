"""Shared helpers for the extractors: a polite HTTP GET with retries, and the manifest."""
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from src.config import CONTACT_EMAIL, RAW_DIR, REQUEST_WAIT_SECONDS

log = logging.getLogger(__name__)


def user_agent():
    """An honest User-Agent: who is asking, and why (plus a contact address if .env gives one)."""
    contact = f"; contact: {CONTACT_EMAIL}" if CONTACT_EMAIL else ""
    return f"DSC620-student-pipeline/1.0 (Lebanese American University course project{contact})"


def retry_after(response, default):
    """Seconds the server asks us to wait (its Retry-After header), or the default."""
    value = response.headers.get("Retry-After", "")
    return int(value) if value.isdigit() else default


def polite_get(url, params=None, max_tries=5, wait_between=None, timeout=60):
    """GET a URL politely, retrying on HTTP 429, server errors, timeouts and dropped connections.

    Before a retry we wait what the server's Retry-After header asks, otherwise 10, 20, 40...
    seconds. After a success we wait `wait_between` seconds so the next request is not too fast.
    """
    if wait_between is None:
        wait_between = REQUEST_WAIT_SECONDS
    delay = 10
    for attempt in range(1, max_tries + 1):
        try:
            response = requests.get(url, params=params, timeout=timeout,
                                    headers={"User-Agent": user_agent()})
        except (requests.ConnectionError, requests.Timeout) as error:
            problem, wait = type(error).__name__, delay
        else:
            if response.status_code == 200:
                time.sleep(wait_between)
                return response
            if response.status_code != 429 and response.status_code < 500:
                response.raise_for_status()  # 400, 404...: retrying will not help
                raise RuntimeError(f"Unexpected HTTP {response.status_code} from {url}")
            problem, wait = f"HTTP {response.status_code}", retry_after(response, delay)
        if attempt < max_tries:
            log.warning("%s, attempt %d/%d, waiting %ss", problem, attempt, max_tries, wait)
            time.sleep(wait)
            delay *= 2
    raise RuntimeError(f"Gave up on {url} after {max_tries} attempts")


def write_manifest(source, url, path, n_records, raw_dir=RAW_DIR, licence=None):
    """Record one raw file in the manifest (data/raw/manifest.jsonl).

    The manifest keeps one line per raw file, so an older entry for the same file is replaced:
    it always describes the raw files that exist now.
    """
    raw_dir = Path(raw_dir)
    manifest = raw_dir / "manifest.jsonl"
    entry = {
        "source": source,
        "url": url,
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "file": Path(path).relative_to(raw_dir).as_posix(),
        "n_records": n_records,
    }
    if licence:
        entry["licence"] = licence

    entries = {}
    if manifest.exists():
        for line in manifest.read_text(encoding="utf-8").splitlines():
            old = json.loads(line)
            entries[old["file"]] = old
    entries[entry["file"]] = entry

    raw_dir.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(entries[file]) + "\n" for file in sorted(entries)]
    manifest.write_text("".join(lines), encoding="utf-8")
    return entry
