import json
import os
import stat
from datetime import UTC, datetime, timedelta

import pytest
from conftest import NOW

from breamfish import config, publish, tides
from breamfish.sources import linz_tides

HOURS = publish.window(NOW)


def weather_point(hours, **overrides):
    """A parsed forecast point holding the same steady weather for every hour given."""
    values = {
        "wind_speed_10m": 5.0,
        "wind_gusts_10m": 8.0,
        "wind_direction_10m": 200,
        "precipitation": 0.0,
        "cloud_cover": 50,
        "temperature_2m": 18.0,
    } | overrides
    point = {"cell": [-35.9, 174.5]}
    for variable, value in values.items():
        point[variable] = dict.fromkeys(hours, value)
    return point


def steady_forecast(hours=HOURS):
    return [weather_point(hours) for _ in config.ZONES]


# --- atomic writes ------------------------------------------------------------------


def test_write_atomic_replaces_the_file_and_leaves_no_temporary_file(tmp_path):
    target = tmp_path / "conditions.json"
    target.write_bytes(b"old")

    publish.write_atomic(target, b"new")

    assert target.read_bytes() == b"new"
    assert os.listdir(tmp_path) == ["conditions.json"]


def test_published_file_is_readable_by_the_web_server(tmp_path):
    previous_umask = os.umask(0o022)  # the usual default, and what systemd gives a service
    try:
        publish.write_atomic(tmp_path / "status.json", b"{}")
    finally:
        os.umask(previous_umask)
    assert stat.S_IMODE((tmp_path / "status.json").stat().st_mode) == 0o644


def test_a_document_that_is_not_valid_json_never_reaches_the_file(tmp_path):
    target = tmp_path / "conditions.json"
    target.write_bytes(b"good")

    with pytest.raises(ValueError):
        publish.write_json(target, {"wind_kn": [float("nan")]})

    assert target.read_bytes() == b"good"
    assert os.listdir(tmp_path) == ["conditions.json"]


def test_a_failed_write_keeps_the_old_file_and_cleans_up(tmp_path, monkeypatch):
    target = tmp_path / "conditions.json"
    target.write_bytes(b"good")

    def disk_full(fd):
        raise OSError("No space left on device")

    monkeypatch.setattr(os, "fsync", disk_full)
    with pytest.raises(OSError):
        publish.write_atomic(target, b"new")

    assert target.read_bytes() == b"good"
    assert os.listdir(tmp_path) == ["conditions.json"]


# --- conditions.json ----------------------------------------------------------------


def test_timestamps_are_utc_to_the_minute_with_seconds_only_on_generated_at():
    document = publish.build_conditions(NOW, steady_forecast(), None, None)

    assert document["generated_at"] == "2026-11-26T04:05:12Z"
    assert len(document["hours"]) == 192
    # Midnight on 26 November in New Zealand is 11:00 UTC on the 25th.
    assert document["hours"][:2] == ["2026-11-25T11:00Z", "2026-11-25T12:00Z"]
    assert document["hours"][-1] == "2026-12-03T10:00Z"


def test_series_are_matched_by_timestamp_and_a_gap_becomes_null():
    forecast = steady_forecast()
    del forecast[0]["wind_speed_10m"][HOURS[2]]  # the source skipped an hour
    forecast[0]["wind_speed_10m"][HOURS[3]] = 7.7

    zones = publish.build_conditions(NOW, forecast, None, None)["zones"]

    assert zones[0]["wind_kn"][:5] == [5.0, 5.0, None, 7.7, 5.0]  # nothing shifted along
    assert zones[0]["gust_kn"][2] == 8.0
    assert zones[0]["comfort"]["boat"][:4] == [3, 3, 0, 3]
    assert zones[0]["limit"]["boat"][:4] == ["ok", "ok", "no_data", "ok"]
    assert zones[1]["wind_kn"][2] == 5.0  # the other zones are untouched


def test_a_series_that_starts_before_the_window_is_not_matched_by_position():
    early = [HOURS[0] + timedelta(hours=n) for n in range(-4, 6)]
    forecast = steady_forecast(early)
    for n, t in enumerate(early):
        forecast[0]["temperature_2m"][t] = 10.0 + n

    zone = publish.build_conditions(NOW, forecast, None, None)["zones"][0]

    assert zone["air_c"][:7] == [14.0, 15.0, 16.0, 17.0, 18.0, 19.0, None]
    assert len(zone["air_c"]) == 192
    assert zone["comfort"]["shore"][5:7] == [3, 0]


def test_every_hourly_list_has_one_entry_per_hour():
    document = publish.build_conditions(NOW, steady_forecast(HOURS[:10]), None, None)

    assert len(document["tide"]["height"]) == len(document["tide"]["rate"]) == 192
    for zone in document["zones"]:
        for key in [key for key, _, _ in config.WEATHER_FIELDS + config.MARINE_FIELDS]:
            assert len(zone[key]) == 192, key
        for style in ("boat", "kayak", "shore"):
            assert len(zone["comfort"][style]) == len(zone["limit"][style]) == 192


def test_values_are_rounded_as_the_contract_says():
    forecast = [
        weather_point(
            HOURS,
            wind_speed_10m=5.04,
            wind_direction_10m=199.6,
            cloud_cover=49.5,
            temperature_2m=17.96,
        )
        for _ in config.ZONES
    ]
    marine = [
        {
            "cell": [-35.9, 174.6],
            "wave_height": dict.fromkeys(HOURS, 0.756),
            "wave_direction": dict.fromkeys(HOURS, 53.4),
            "wave_period": dict.fromkeys(HOURS, 7.95),
            "swell_wave_height": dict.fromkeys(HOURS, 0.584),
            "swell_wave_period": dict.fromkeys(HOURS, 8.26),
            "sea_surface_temperature": dict.fromkeys(HOURS, 19.44),
        }
        for _ in config.ZONES
    ]

    zone = publish.build_conditions(NOW, forecast, marine, None)["zones"][0]

    assert zone["wind_kn"][0] == 5.0
    assert zone["air_c"][0] == 18.0
    assert zone["wave_m"][0] == 0.76
    assert zone["swell_m"][0] == 0.58
    assert zone["swell_period_s"][0] == 8.3
    assert zone["sst_c"][0] == 19.4
    for key, expected in (("wind_dir", 200), ("cloud_pct", 50), ("wave_dir", 53)):
        assert zone[key][0] == expected
        assert isinstance(zone[key][0], int)
    assert zone["marine_cell"] == [-35.9, 174.6]


def test_zone_details_and_thresholds_are_published():
    document = publish.build_conditions(NOW, steady_forecast(), None, None)

    entrance = document["zones"][0]
    assert [zone["id"] for zone in document["zones"]] == ["entrance", "inner", "outer"]
    assert entrance["name"] == "Harbour entrance and Urquharts Bay"
    assert (entrance["lat"], entrance["lon"]) == (-35.845, 174.53)
    assert entrance["weather_cell"] == [-35.9, 174.5]
    assert entrance["marine_cell"] is None
    assert entrance["wave_m"] == [None] * 192

    thresholds = json.loads(json.dumps(document["thresholds"]))  # as the browser sees it
    assert thresholds["styles"]["kayak"]["fair"] == {"wind_kn": 12, "gust_kn": 17, "wave_m": 0.8}
    assert thresholds["modifiers"]["rain_mm"] == 4.0
    assert thresholds["zones"]["entrance"] == {
        "offshore_from": [300, 60],
        "onshore_from": [60, 160],
        "ebb_hazard": True,
    }
    assert thresholds["zones"]["outer"]["offshore_from"] is None


def test_tide_curve_and_events_cover_the_window(tide_csv):
    events = tides.label_high_low(linz_tides.parse_csv(tide_csv))

    tide = publish.build_conditions(NOW, steady_forecast(), None, events)["tide"]

    assert tide["port"] == "Marsden Point"
    assert tide["datum"] == "chart datum"
    # From the tide before local midnight on the 26th: high water at 20:51 NZDT...
    assert tide["events"][0] == {"t": "2026-11-25T07:51Z", "type": "high", "h": 2.7}
    assert tide["events"][1] == {"t": "2026-11-25T14:04Z", "type": "low", "h": 0.4}
    # ...to the one after 10:00 UTC on 3 December: high water at 04:24 NZDT on the 4th,
    # and no further.
    assert tide["events"][-2] == {"t": "2026-12-03T09:07Z", "type": "low", "h": 0.7}
    assert tide["events"][-1] == {"t": "2026-12-03T15:24Z", "type": "high", "h": 2.4}
    assert None not in tide["height"]
    assert None not in tide["rate"]
    assert tide["height"][0] == 1.53  # 189 minutes into a 373 minute fall from 2.7 to 0.4
    assert tide["rate"][0] == -0.58  # falling fast, about mid-tide
    assert max(tide["rate"]) > 0.5  # and rising at other times


def test_sun_times_are_published_to_the_minute():
    sun_days = publish.build_conditions(NOW, steady_forecast(), None, None)["sun"]

    assert [day["date"] for day in sun_days][:2] == ["2026-11-26", "2026-11-27"]
    assert len(sun_days) == 8
    first = sun_days[0]
    assert set(first) == {"date", "dawn", "sunrise", "sunset", "dusk"}
    for name in ("dawn", "sunrise", "sunset", "dusk"):
        parsed = datetime.strptime(first[name], "%Y-%m-%dT%H:%MZ").replace(tzinfo=UTC)
        assert publish.iso_minute(parsed) == first[name]


def test_the_range_of_each_tide_is_published_with_its_name(tide_csv):
    events = tides.label_high_low(linz_tides.parse_csv(tide_csv))

    tide = publish.build_conditions(NOW, steady_forecast(), None, events)["tide"]

    assert len(tide["range_m"]) == len(tide["range_label"]) == config.HOURS
    # The first hour is in the fall from 2.7 to 0.4 m.
    assert tide["range_m"][0] == 2.3
    assert tide["range_label"][0] == "springs"
    assert set(tide["range_label"]) <= {"springs", "neaps", "between"}


def test_a_range_is_named_from_the_rounded_figure():
    assert publish.range_label(2.0) == "springs"
    assert publish.range_label(1.9) == "between"
    assert publish.range_label(1.6) == "between"
    assert publish.range_label(1.5) == "neaps"
    assert publish.range_label(None) is None


def test_without_tides_the_range_is_null():
    tide = publish.build_conditions(NOW, steady_forecast(), None, None)["tide"]
    assert set(tide["range_m"]) == {None} and set(tide["range_label"]) == {None}
    assert tide["places"] == []


# --- the run of the tide and the best hours -----------------------------------------


def tide_place(place_id, *, rated=True, slack=()):
    """A place whose tide runs every hour but the ones listed."""
    n = config.HOURS
    return {
        "id": place_id,
        "name": "A place",
        "lat": -35.86,
        "lon": 174.52,
        "usual_peak_kn": 2.0,
        "flood_deg": 350,
        "rated": rated,
        "speed_kn": [1.2] * n,
        "towards_deg": [350] * n,
        "along_kn": [1.2] * n,
        "share": [(0.1 if i in slack else 0.6) if rated else None for i in range(n)],
        "state": [("slack" if i in slack else "flood") if rated else None for i in range(n)],
        "run": [(1 if i in slack else 3) if rated else 0 for i in range(n)],
    }


def local_hour(document, text):
    """The index of a local time such as "2026-11-27 10:00" among the document's hours."""
    local = datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=config.NZ)
    return document["hours"].index(publish.iso_minute(local.astimezone(UTC)))


def test_each_zone_names_its_tide_place_and_the_places_are_published():
    places = [tide_place("home_point"), tide_place("bream_bay", rated=False)]
    document = publish.build_conditions(NOW, steady_forecast(), None, None, places)

    assert document["tide"]["places"] == places
    assert [zone["tide_place"] for zone in document["zones"]] == [
        "home_point",
        "bream_bay",
        "outer_bay",
    ]
    assert document["thresholds"]["tide_run"]["slack_share"] == 0.25
    assert document["thresholds"]["tide_range"] == {"springs_m": 2.0, "neaps_m": 1.5}


def test_the_best_hours_of_each_day_are_daylight_hours_still_to_come():
    document = publish.build_conditions(NOW, steady_forecast(), None, None)
    entrance = document["zones"][0]

    assert set(entrance["window"]) == set(config.STYLES)
    days = entrance["window"]["boat"]
    assert [day["date"] for day in days] == [day["date"] for day in document["sun"]]
    # The run is at 17:05 on the 26th: what is left of today is 17:00 to sunset.
    today, tomorrow = days[0], days[1]
    assert today["kind"] == "good" and today["from"] == "2026-11-26T04:00Z"
    assert document["sun"][0]["sunset"] < today["to"] <= "2026-11-26T08:00Z"
    # Tomorrow, steady weather all day: from the first hour after sunrise to sunset.
    assert tomorrow["kind"] == "good" and tomorrow["tide"] is None
    assert document["sun"][1]["sunrise"] <= tomorrow["from"] < document["sun"][1]["sunset"]
    # The sun rises at 6:00 to the minute, as published, so 6 am is the first hour.
    assert tomorrow["from"] == document["sun"][1]["sunrise"] == "2026-11-26T17:00Z"


def test_the_best_hours_stop_at_slack_water_where_the_tide_is_rated():
    plain = publish.build_conditions(NOW, steady_forecast(), None, None)
    slack = {local_hour(plain, "2026-11-27 10:00"), local_hour(plain, "2026-11-27 11:00")}
    places = [tide_place("home_point", slack=slack), tide_place("bream_bay", rated=False)]
    document = publish.build_conditions(NOW, steady_forecast(), None, None, places)
    entrance, inner, outer = document["zones"]

    # The morning before slack water is four hours; the afternoon after it is longer.
    assert entrance["window"]["boat"][1] == {
        "date": "2026-11-27",
        "kind": "good",
        "from": "2026-11-26T23:00Z",  # noon
        "to": plain["zones"][0]["window"]["boat"][1]["to"],
        "tide": True,
    }
    # A place that is not rated, and a zone whose place was not published, go by comfort.
    assert inner["window"]["boat"][1] == plain["zones"][1]["window"]["boat"][1]
    assert outer["window"]["boat"][1]["tide"] is None


def test_a_modelled_ebb_reaches_the_rating_through_the_zones_place():
    # A fresh onshore wind at the entrance, the level steady (no tide table at all), and
    # the model's ebb running.
    forecast = [
        weather_point(HOURS, wind_speed_10m=13.0, wind_gusts_10m=14.0, wind_direction_10m=100)
        for _ in config.ZONES
    ]
    ebb = tide_place("home_point") | {"state": ["ebb"] * config.HOURS}
    without = publish.build_conditions(NOW, forecast, None, None)["zones"][0]
    told = publish.build_conditions(NOW, forecast, None, None, [ebb])["zones"][0]

    assert set(without["limit"]["boat"]) == {"wind"}
    assert set(told["limit"]["boat"]) == {"wind_against_tide"}
    assert set(told["comfort"]["boat"]) == {1}


# --- status.json --------------------------------------------------------------------


def test_status_lists_each_source():
    good = {"data": [1], "fetched_at": NOW, "stale": False, "message": ""}
    stale = {"data": [1], "fetched_at": NOW - timedelta(hours=3), "stale": True, "message": "x"}
    dead = {"data": None, "fetched_at": None, "stale": False, "message": "fetch failed"}

    status = publish.build_status(NOW, [("a", "Source A", good), ("b", "Source B", stale)])
    assert status == {
        "generated_at": "2026-11-26T04:05:12Z",
        "ok": True,  # stale is still usable
        "sources": [
            {
                "id": "a",
                "name": "Source A",
                "ok": True,
                "stale": False,
                "fetched_at": "2026-11-26T04:05Z",
                "message": "",
            },
            {
                "id": "b",
                "name": "Source B",
                "ok": True,
                "stale": True,
                "fetched_at": "2026-11-26T01:05Z",
                "message": "x",
            },
        ],
    }

    broken = publish.build_status(NOW, [("a", "Source A", good), ("c", "Source C", dead)])
    assert broken["ok"] is False
    assert broken["sources"][1]["ok"] is False
    assert broken["sources"][1]["fetched_at"] is None


# --- the wind field -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("direction", "expected"),
    [
        (0, (0.0, -10.0)),  # a northerly: the air goes south
        (90, (-10.0, 0.0)),  # an easterly: the air goes west
        (180, (0.0, 10.0)),
        (270, (10.0, 0.0)),
        (225, (7.1, 7.1)),  # a south-wester: the air goes north-east
    ],
)
def test_blowing_to_turns_where_the_wind_is_from_into_where_the_air_goes(direction, expected):
    assert publish.blowing_to(10.0, direction) == expected


def test_blowing_to_has_no_answer_without_both_speed_and_direction():
    assert publish.blowing_to(None, 200) == (None, None)
    assert publish.blowing_to(5.0, None) == (None, None)
    assert publish.blowing_to(0.0, 0) == (0.0, 0.0)  # calm, and not -0.0


def wind_field(hours):
    """A two by two lattice with a steady southerly, and nothing at the last hour."""
    cells = [[lat, lon] for lat in (-35.8, -35.9) for lon in (174.5, 174.6)]
    return {
        "lats": [-35.8, -35.9],
        "lons": [[174.5, 174.6], [174.49, 174.59]],
        "points": [
            {
                "cell": cell,
                "wind_speed_10m": dict.fromkeys(hours[:-1], 12.0),
                "wind_direction_10m": dict.fromkeys(hours[:-1], 180),
            }
            for cell in cells
        ],
    }


def test_build_wind_gives_a_frame_for_each_hour_and_null_where_there_is_none():
    document = publish.build_wind(NOW, wind_field(HOURS), NOW)

    assert (
        document["hours"] == publish.build_conditions(NOW, steady_forecast(), None, None)["hours"]
    )
    assert document["grid"] == {
        "nrows": 2,
        "ncols": 2,
        "lats": [-35.8, -35.9],
        "lons": [[174.5, 174.6], [174.49, 174.59]],
    }
    assert document["u"][0] == [0.0] * 4
    assert document["v"][0] == [12.0] * 4
    assert document["u"][-1] is None
    assert document["v"][-1] is None
    json.dumps(document, allow_nan=False)  # nothing in it that a browser would reject


def test_build_wind_leaves_a_gap_at_one_point_as_null():
    field = wind_field(HOURS)
    del field["points"][2]["wind_direction_10m"][HOURS[5]]

    document = publish.build_wind(NOW, field, NOW)

    assert document["u"][5] == [0.0, 0.0, None, 0.0]
    assert document["v"][5] == [12.0, 12.0, None, 12.0]


def test_cell_km_is_the_spacing_of_the_lattice():
    # A tenth of a degree is 11.1 km north to south, and 9.0 km east to west at 35.85 S.
    assert publish.cell_km([-35.8, -35.9], [[174.5, 174.6], [174.49, 174.59]]) == [11.1, 9.0]
