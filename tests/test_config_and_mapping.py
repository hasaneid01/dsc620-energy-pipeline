from zoneinfo import ZoneInfo

from src.config import load_countries, setting


def test_countries_mapping_is_one_to_one():
    countries = load_countries()
    assert list(countries.columns) == ["country_code", "bidding_zone", "country_name", "iso3", "timezone"]
    assert len(countries) == 7
    assert countries["country_code"].is_unique
    assert countries["bidding_zone"].is_unique
    assert set(countries["country_code"]) == {"AT", "BE", "CZ", "DE", "FR", "NL", "PL"}
    zone_of = dict(zip(countries["country_code"], countries["bidding_zone"]))
    assert zone_of["DE"] == "DE-LU"  # the only zone whose name differs from the Eurostat code


def test_timezones_are_valid():
    for tz in load_countries()["timezone"]:
        ZoneInfo(tz)  # raises an error for an unknown time zone


def test_setting_defaults_without_env():
    assert setting("START_DATE", "2022-01-01", env={}) == "2022-01-01"
    assert float(setting("REQUEST_WAIT_SECONDS", "5", env={})) == 5.0
    assert setting("CONTACT_EMAIL", "", env={"CONTACT_EMAIL": "   "}) == ""  # blank counts as unset
    assert setting("START_DATE", "2022-01-01", env={"START_DATE": "2024-01-01"}) == "2024-01-01"
