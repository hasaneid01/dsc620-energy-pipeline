import gzip
import json

import pytest
import requests

from src.extract import common, generation, prices


class FakeResponse:
    """The few parts of a requests.Response that the extractors use."""

    def __init__(self, status_code=200, headers=None, content=b"", url="https://example.test"):
        self.status_code = status_code
        self.headers = headers or {}
        self.content = content
        self.url = url

    def json(self):
        return json.loads(self.content)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


@pytest.fixture
def sleeps(monkeypatch):
    """Record every wait instead of sleeping."""
    waited = []
    monkeypatch.setattr(common.time, "sleep", waited.append)
    return waited


def fake_get(monkeypatch, outcomes):
    """Make requests.get return (or raise) the given outcomes in order; return the list of calls."""
    calls = []

    def get(url, **kwargs):
        calls.append(url)
        outcome = outcomes[len(calls) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(common.requests, "get", get)
    return calls


def test_retries_after_429_then_succeeds(monkeypatch, sleeps):
    calls = fake_get(monkeypatch, [FakeResponse(429), FakeResponse(200)])
    response = common.polite_get("https://example.test", wait_between=5)
    assert response.status_code == 200
    assert len(calls) == 2
    assert sleeps == [10, 5]  # back-off before the retry, then the polite wait


def test_retry_after_header_is_respected(monkeypatch, sleeps):
    fake_get(monkeypatch, [FakeResponse(429, headers={"Retry-After": "3"}), FakeResponse(200)])
    common.polite_get("https://example.test", wait_between=0)
    assert sleeps[0] == 3


def test_retries_after_connection_error(monkeypatch, sleeps):
    calls = fake_get(monkeypatch, [requests.ConnectionError("dropped"), FakeResponse(200)])
    assert common.polite_get("https://example.test", wait_between=0).status_code == 200
    assert len(calls) == 2


def test_gives_up_after_max_tries(monkeypatch, sleeps):
    calls = fake_get(monkeypatch, [FakeResponse(503)] * 3)
    with pytest.raises(RuntimeError, match="after 3 attempts"):
        common.polite_get("https://example.test", max_tries=3)
    assert len(calls) == 3
    assert sleeps == [10, 20]  # no pointless wait after the last attempt


def test_client_error_is_not_retried(monkeypatch, sleeps):
    calls = fake_get(monkeypatch, [FakeResponse(404)])
    with pytest.raises(requests.HTTPError):
        common.polite_get("https://example.test")
    assert len(calls) == 1


def test_manifest_keeps_one_entry_per_file(tmp_path):
    raw_file = tmp_path / "prices" / "FR" / "2024.json"
    common.write_manifest("energy-charts", "https://a", raw_file, 10, raw_dir=tmp_path)
    common.write_manifest("energy-charts", "https://a", raw_file, 12, raw_dir=tmp_path)
    common.write_manifest("eurostat", "https://b", tmp_path / "generation" / "x.tsv.gz", 5, raw_dir=tmp_path)
    entries = [json.loads(line) for line in (tmp_path / "manifest.jsonl").read_text().splitlines()]
    assert [(e["file"], e["n_records"]) for e in entries] == [
        ("generation/x.tsv.gz", 5),
        ("prices/FR/2024.json", 12),
    ]


def test_extract_zone_year_saves_raw_response_untouched(monkeypatch, tmp_path):
    body = b'{"unix_seconds": [1, 2], "price": [50.5, -3.0], "license_info": "CC BY 4.0"}'
    monkeypatch.setattr(prices, "polite_get", lambda url, params: FakeResponse(content=body, url=url))
    assert prices.extract_zone_year("FR", 2024, raw_dir=tmp_path) == 2
    assert (tmp_path / "prices" / "FR" / "2024.json").read_bytes() == body


def test_extract_zone_year_rejects_mismatched_arrays(monkeypatch, tmp_path):
    body = b'{"unix_seconds": [1, 2, 3], "price": [50.5]}'
    monkeypatch.setattr(prices, "polite_get", lambda url, params: FakeResponse(content=body, url=url))
    with pytest.raises(ValueError, match="FR 2024"):
        prices.extract_zone_year("FR", 2024, raw_dir=tmp_path)


def test_extract_generation_saves_fixed_file(monkeypatch, tmp_path):
    tsv = "freq,siec,unit,geo\\TIME_PERIOD\t2024-01 \t2024-02 \nM,RA300,GWH,FR\t1.0 \t2.0 e\n"
    body = gzip.compress(tsv.encode("utf-8"))
    monkeypatch.setattr(generation, "polite_get", lambda url, **kw: FakeResponse(content=body, url=url))
    path, n_rows, n_months = generation.extract_generation(raw_dir=tmp_path)
    assert path == tmp_path / "generation" / "nrg_cb_pem.tsv.gz"
    assert path.read_bytes() == body
    assert (n_rows, n_months) == (1, 2)
