"""The whole run, end to end, against canned responses."""

import json
import os
from datetime import timedelta

import pytest
from conftest import AT_NOW, FIRST_CANNED, NOW, WIND_FIELD, fake_get

from breamfish import config, currents, habitat_hours, refresh

DOWN = RuntimeError("connection refused")
SENTINEL = b'{"schema": 1, "note": "the last good file"}\n'


@pytest.fixture(autouse=True)
def no_currents(monkeypatch):
    """A week of currents takes seconds to predict, and test_currents.py covers it."""
    calls = []
    monkeypatch.setattr(currents, "publish_into", lambda *args: calls.append(args))
    return calls


@pytest.fixture(autouse=True)
def no_habitat_hours(monkeypatch):
    """The same for the habitat index by the hour, which test_habitat_hours.py covers."""
    calls = []
    monkeypatch.setattr(habitat_hours, "publish_into", lambda *args: calls.append(args))
    return calls


@pytest.fixture
def responses(forecast_json, marine_json, tide_csv, wind_field_json) -> dict:
    # The wind field first: its request goes to /v1/forecast too, and the first match wins.
    return {
        WIND_FIELD: wind_field_json,
        "/v1/forecast": forecast_json,
        "/v1/marine": marine_json,
        "tide-tables": tide_csv,
    }


def read(data_dir, name):
    return json.loads((data_dir / "published" / name).read_text())


def test_run_publishes_conditions_and_status(tmp_path, responses, capsys):
    calls = []

    code = refresh.run(tmp_path, fake_get(responses, calls), now=NOW)

    assert code == 0
    assert len(calls) == 4  # one forecast, one marine, one tide file, one wind field
    assert sorted(os.listdir(tmp_path / "published")) == [
        "conditions.json",
        "status.json",
        "wind.json",
    ]

    conditions = read(tmp_path, "conditions.json")
    assert conditions["schema"] == 1
    assert conditions["generated_at"] == "2026-11-26T04:05:12Z"
    assert conditions["timezone"] == "Pacific/Auckland"
    assert len(conditions["hours"]) == 192

    entrance = conditions["zones"][0]
    assert entrance["weather_cell"] == [-35.887524, 174.53488]
    assert entrance["marine_cell"] == [-35.875, 174.62502]
    # The window starts at local midnight, 13 hours before the canned forecast does.
    after = FIRST_CANNED + 12  # the canned forecast is only 12 hours long
    assert entrance["wind_kn"][:FIRST_CANNED] == [None] * FIRST_CANNED
    assert entrance["wind_kn"][AT_NOW:after] == [8.6, 9.0, 9.6, 9.2, 8.5, 7.7, 7.6, 7.5]
    assert entrance["wind_kn"][after:] == [None] * (192 - after)
    assert entrance["wave_m"][AT_NOW] == 0.76
    assert entrance["comfort"]["boat"][AT_NOW:after] == [3] * 8
    assert entrance["comfort"]["boat"][after] == 0
    assert entrance["limit"]["boat"][after] == "no_data"
    for zone in conditions["zones"]:
        for style in ("boat", "kayak", "shore"):
            assert set(zone["comfort"][style]) <= {0, 1, 2, 3}
    assert conditions["tide"]["events"][0]["t"] == "2026-11-25T07:51Z"
    assert None not in conditions["tide"]["height"]
    assert len(conditions["sun"]) == 8

    status = read(tmp_path, "status.json")
    assert status["generated_at"] == "2026-11-26T04:05:12Z"
    assert status["ok"] is True
    assert [source["id"] for source in status["sources"]] == [
        "openmeteo_forecast",
        "openmeteo_marine",
        "linz_tides",
        "openmeteo_wind_field",
    ]
    for source in status["sources"]:
        assert source["ok"] is True
        assert source["stale"] is False
        assert source["fetched_at"] == "2026-11-26T04:05Z"
        assert source["message"] == ""

    log_lines = capsys.readouterr().err.splitlines()
    assert log_lines == [
        "openmeteo_forecast: ok, fetched 2026-11-26T04:05Z",
        "openmeteo_marine: ok, fetched 2026-11-26T04:05Z",
        "linz_tides: ok, fetched 2026-11-26T04:05Z",
        "openmeteo_wind_field: ok, fetched 2026-11-26T04:05Z",
    ]


def test_raw_responses_are_cached_with_fetch_times(tmp_path, responses, forecast_json):
    refresh.run(tmp_path, fake_get(responses), now=NOW)

    cache = tmp_path / "cache"
    assert sorted(os.listdir(cache)) == [
        "linz_marsden_point_2026.csv",
        "linz_marsden_point_2026.csv.meta.json",
        "openmeteo_forecast.json",
        "openmeteo_forecast.json.meta.json",
        "openmeteo_marine.json",
        "openmeteo_marine.json.meta.json",
        "openmeteo_wind_field.json",
        "openmeteo_wind_field.json.meta.json",
    ]
    assert (cache / "openmeteo_forecast.json").read_bytes() == forecast_json
    meta = json.loads((cache / "openmeteo_forecast.json.meta.json").read_text())
    assert meta["fetched_at"] == "2026-11-26T04:05:12Z"


def test_no_forecast_and_no_cache_leaves_conditions_alone(tmp_path, responses, capsys):
    published = tmp_path / "published"
    published.mkdir()
    (published / "conditions.json").write_bytes(SENTINEL)

    code = refresh.run(tmp_path, fake_get(responses | {"/v1/forecast": DOWN}), now=NOW)

    assert code == 1
    assert (published / "conditions.json").read_bytes() == SENTINEL
    status = read(tmp_path, "status.json")  # still written, and says what is wrong
    assert status["ok"] is False
    forecast, marine, tide, _ = status["sources"]
    assert forecast["ok"] is False
    assert forecast["fetched_at"] is None
    assert forecast["message"] == "fetch failed (RuntimeError: connection refused)"
    assert marine["ok"] is True
    assert tide["ok"] is True
    assert "openmeteo_forecast: FAILED" in capsys.readouterr().err


def test_forecast_outage_is_covered_by_the_cached_copy(tmp_path, responses):
    refresh.run(tmp_path, fake_get(responses), now=NOW)
    calls = []
    outage = fake_get(responses | {"/v1/forecast": DOWN, "/v1/marine": DOWN}, calls)

    code = refresh.run(tmp_path, outage, now=NOW + timedelta(hours=1))

    assert code == 0
    assert not any("tide-tables" in url for url in calls)  # fetched an hour ago: not again
    conditions = read(tmp_path, "conditions.json")
    assert conditions["generated_at"] == "2026-11-26T05:05:12Z"
    assert conditions["hours"][0] == "2026-11-25T11:00Z"  # still the same local day
    assert conditions["zones"][0]["wind_kn"][AT_NOW + 1] == 9.0  # the 05:00 value
    status = read(tmp_path, "status.json")
    assert status["ok"] is True
    for source in status["sources"][:2]:
        assert source["ok"] is True
        assert source["stale"] is True
        assert source["fetched_at"] == "2026-11-26T04:05Z"
        assert "connection refused" in source["message"]
    assert status["sources"][2]["stale"] is False


def test_cached_forecast_older_than_12_hours_is_not_published(tmp_path, responses):
    refresh.run(tmp_path, fake_get(responses), now=NOW)
    before = (tmp_path / "published" / "conditions.json").read_bytes()

    later = NOW + timedelta(hours=13)
    code = refresh.run(tmp_path, fake_get(responses | {"/v1/forecast": DOWN}), now=later)

    assert code == 1
    assert (tmp_path / "published" / "conditions.json").read_bytes() == before
    assert read(tmp_path, "status.json")["sources"][0]["ok"] is False


def test_a_forecast_with_nothing_in_the_window_is_not_published(tmp_path, responses):
    # Two days on, every hour of the canned forecast is in the past.
    code = refresh.run(tmp_path, fake_get(responses), now=NOW + timedelta(days=2))

    assert code == 1
    assert not (tmp_path / "published" / "conditions.json").exists()
    forecast = read(tmp_path, "status.json")["sources"][0]
    assert forecast["ok"] is False
    assert forecast["message"] == "no wind values for the next seven days"


def test_a_bad_forecast_response_counts_as_a_failed_fetch(tmp_path, responses):
    error_body = b'{"error": true, "reason": "Too many requests"}'

    code = refresh.run(tmp_path, fake_get(responses | {"/v1/forecast": error_body}), now=NOW)

    assert code == 1
    message = read(tmp_path, "status.json")["sources"][0]["message"]
    assert message == "fetch failed (ValueError: Too many requests)"


def test_marine_down_still_publishes_with_null_waves(tmp_path, responses):
    code = refresh.run(tmp_path, fake_get(responses | {"/v1/marine": DOWN}), now=NOW)

    assert code == 0
    entrance = read(tmp_path, "conditions.json")["zones"][0]
    assert entrance["marine_cell"] is None
    assert entrance["wave_m"] == [None] * 192
    assert entrance["sst_c"] == [None] * 192
    assert entrance["comfort"]["boat"][AT_NOW] == 3  # rated on wind and gust alone
    status = read(tmp_path, "status.json")
    assert status["ok"] is False
    assert [source["ok"] for source in status["sources"]] == [True, False, True, True]


def test_tides_down_still_publishes_with_a_null_tide(tmp_path, responses):
    code = refresh.run(tmp_path, fake_get(responses | {"tide-tables": DOWN}), now=NOW)

    assert code == 0
    tide = read(tmp_path, "conditions.json")["tide"]
    assert tide["events"] == []
    assert tide["height"] == [None] * 192
    assert tide["rate"] == [None] * 192
    status = read(tmp_path, "status.json")
    assert [source["ok"] for source in status["sources"]] == [True, True, False, True]
    assert status["sources"][2]["message"].startswith("2026: fetch failed")


# --- the wind field -----------------------------------------------------------------

# The lattice point that is the entrance zone's own model cell: row 3, column 2.
ENTRANCE_CELL = 3 * 6 + 2


def test_run_publishes_the_wind_field(tmp_path, responses):
    refresh.run(tmp_path, fake_get(responses), now=NOW)

    wind = read(tmp_path, "wind.json")
    assert wind["schema"] == 1
    assert wind["generated_at"] == "2026-11-26T04:05:12Z"
    assert wind["fetched_at"] == "2026-11-26T04:05Z"
    assert wind["unit"] == "kn"
    assert wind["hours"] == read(tmp_path, "conditions.json")["hours"]
    assert wind["source"] == {
        "id": "openmeteo_wind_field",
        "name": "Open-Meteo forecast",
        "cell_km": [7.8, 10.5],
    }

    grid = wind["grid"]
    assert (grid["nrows"], grid["ncols"]) == (8, 6)
    assert len(grid["lats"]) == 8
    assert [len(row) for row in grid["lons"]] == [6] * 8
    assert [grid["lats"][3], grid["lons"][3][2]] == [-35.887524, 174.53488]

    # Hours the canned forecast does not reach are null, not rows of nulls.
    after = FIRST_CANNED + 12
    assert wind["u"][:FIRST_CANNED] == [None] * FIRST_CANNED
    assert wind["u"][after:] == [None] * (192 - after)
    assert all(len(frame) == 48 for frame in wind["u"][FIRST_CANNED:after])
    # At the hour of the run that cell has 9.5 knots from 230 degrees, a south-wester:
    # the air is going north-east.
    assert wind["u"][AT_NOW][ENTRANCE_CELL] == 7.3
    assert wind["v"][AT_NOW][ENTRANCE_CELL] == 6.1


def test_wind_field_down_leaves_wind_json_alone_and_still_publishes(tmp_path, responses, capsys):
    published = tmp_path / "published"
    published.mkdir()
    (published / "wind.json").write_bytes(SENTINEL)

    code = refresh.run(tmp_path, fake_get(responses | {WIND_FIELD: DOWN}), now=NOW)

    assert code == 0  # the conditions do not depend on it
    assert (published / "wind.json").read_bytes() == SENTINEL
    assert read(tmp_path, "conditions.json")["zones"][0]["wind_kn"][AT_NOW] == 8.6
    status = read(tmp_path, "status.json")
    assert status["ok"] is False
    assert [source["ok"] for source in status["sources"]] == [True, True, True, False]
    assert status["sources"][3]["message"] == "fetch failed (RuntimeError: connection refused)"
    assert "wind.json left as it was" in capsys.readouterr().err


def test_forecast_down_does_not_stop_the_wind_field(tmp_path, responses):
    code = refresh.run(tmp_path, fake_get(responses | {"/v1/forecast": DOWN}), now=NOW)

    assert code == 1
    assert read(tmp_path, "wind.json")["u"][AT_NOW][ENTRANCE_CELL] == 7.3
    assert [source["ok"] for source in read(tmp_path, "status.json")["sources"]] == [
        False,
        True,
        True,
        True,
    ]


def test_a_wind_field_with_nothing_in_the_window_is_not_published(tmp_path, responses):
    refresh.run(tmp_path, fake_get(responses), now=NOW + timedelta(days=2))

    assert not (tmp_path / "published" / "wind.json").exists()
    field = read(tmp_path, "status.json")["sources"][3]
    assert field["ok"] is False
    assert field["message"] == "no wind values for the next seven days"


def test_run_predicts_the_currents_for_the_same_hours(tmp_path, responses, no_currents):
    assert refresh.run(tmp_path, fake_get(responses), NOW) == 0
    published, _, hours, now = no_currents[0]
    assert published == tmp_path / "published"
    assert hours == refresh.publish.window(NOW) and now == NOW


def test_a_fault_in_the_currents_leaves_the_rest_of_the_run_alone(
    tmp_path, responses, monkeypatch, capsys
):
    def broken():
        raise ValueError("tide_currents.bin.gz does not match tide_currents.json")

    monkeypatch.setattr(currents, "Constants", broken)
    assert refresh.run(tmp_path, fake_get(responses), NOW) == 0
    assert (tmp_path / "published" / "status.json").exists()
    assert "currents.json left as it was" in capsys.readouterr().err


def test_run_makes_the_hourly_habitat_index_from_the_same_hours_and_the_sea_forecast(
    tmp_path, responses, no_habitat_hours
):
    assert refresh.run(tmp_path, fake_get(responses), NOW) == 0
    published, inputs, constants, marine, hours, now, field = no_habitat_hours[0]
    assert published == tmp_path / "published"
    assert inputs.meta["tide_version"] == constants.meta["version"]
    assert hours == refresh.publish.window(NOW) and now == NOW
    # The wind is the public forecast's field, the one wind.json is made from.
    lattice = config.WIND_LATTICE
    assert len(field["points"]) == lattice["nrows"] * lattice["ncols"]
    winds = habitat_hours.Wind(inputs, constants, field)
    assert 4 < len(winds.used) < len(field["points"])  # the cells over the tidal water
    assert winds.at(hours[13]) is not None and winds.of(hours[13:24])["hours"] == 11
    # The canned sea forecast holds twelve hours from 00:00 UTC, the window's fourteenth.
    assert len(marine) == 3
    found = habitat_hours.temperature_of(marine, hours[13:24])
    assert found["state"] == "ok" and found["hours"] == 11
    assert 19.0 < found["sst_c"] < 21.0


def test_with_the_sea_forecast_down_the_hourly_index_is_still_made(
    tmp_path, responses, no_habitat_hours
):
    responses["/v1/marine"] = DOWN
    assert refresh.run(tmp_path, fake_get(responses), NOW) == 0
    _, _, _, marine, hours, _, _ = no_habitat_hours[0]
    # With no sea forecast there is no temperature: the factor is left at 1, the tide stays.
    assert marine is None
    assert habitat_hours.temperature_of(marine, hours[13:24])["state"] == "missing"


def test_with_the_wind_field_down_the_hourly_index_is_made_without_the_wind(
    tmp_path, responses, no_habitat_hours
):
    responses[WIND_FIELD] = DOWN
    assert refresh.run(tmp_path, fake_get(responses), NOW) == 0
    *_, hours, _, field = no_habitat_hours[0]
    # No wind field, so no wind against the tide: that factor is left at 1.
    assert field is None and len(hours) > 24


def test_a_fault_in_the_hourly_habitat_index_leaves_its_files_and_the_run_alone(
    tmp_path, responses, monkeypatch, capsys
):
    published = tmp_path / "published"
    published.mkdir()
    (published / "habitat_hours.json").write_bytes(SENTINEL)

    def broken(*args):
        raise ValueError("snapper_hourly.json was built for another tide model")

    for target, name in ((habitat_hours, "publish_into"), (habitat_hours.Inputs, "load")):
        monkeypatch.setattr(target, name, broken)
        assert refresh.run(tmp_path, fake_get(responses), NOW) == 0
        assert (published / "habitat_hours.json").read_bytes() == SENTINEL
        assert read(tmp_path, "status.json")["ok"] is True
        assert "habitat_hours.json left as it was" in capsys.readouterr().err


def test_without_the_constants_the_hourly_habitat_index_is_left_as_it_was(
    tmp_path, responses, monkeypatch, no_habitat_hours, capsys
):
    def broken():
        raise ValueError("tide_currents.bin.gz does not match tide_currents.json")

    monkeypatch.setattr(currents, "Constants", broken)
    assert refresh.run(tmp_path, fake_get(responses), NOW) == 0
    assert no_habitat_hours == []
    assert "habitat_hours.json left as it was" in capsys.readouterr().err


def test_run_publishes_the_run_of_the_tide_with_the_conditions(tmp_path, responses):
    assert refresh.run(tmp_path, fake_get(responses), NOW) == 0
    conditions = read(tmp_path, "conditions.json")
    places = {place["id"]: place for place in conditions["tide"]["places"]}
    for zone in conditions["zones"]:
        assert zone["tide_place"] in places
        assert len(zone["window"]["boat"]) == 8
    assert len(places["home_point"]["run"]) == len(conditions["hours"])
    assert places["home_point"]["rated"] is True


def test_without_the_constants_the_conditions_go_out_without_the_run_of_the_tide(
    tmp_path, responses, monkeypatch, capsys
):
    def broken():
        raise ValueError("tide_currents.bin.gz does not match tide_currents.json")

    monkeypatch.setattr(currents, "Constants", broken)
    assert refresh.run(tmp_path, fake_get(responses), NOW) == 0
    conditions = read(tmp_path, "conditions.json")
    assert conditions["tide"]["places"] == []
    assert conditions["zones"][0]["window"]["boat"][0]["kind"] in ("good", "fair", "poor")
    assert "the run of the tide left out" in capsys.readouterr().err
