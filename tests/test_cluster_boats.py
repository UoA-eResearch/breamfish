"""The optional boat count from the cluster: reading its file, and the hourly run with it."""

import copy
import json
import os
from datetime import timedelta

import pytest
from conftest import NOW, WIND_FIELD, fake_get

from breamfish import config, publish, refresh
from breamfish.sources import cluster_boats

ADDRESS = "https://store.example/v1/AUTH_x/results/planet/boats.json"
DOWN = RuntimeError("connection refused")
SENTINEL = b'{"schema": 1, "note": "the last good count"}\n'
STAGES = ["low", "rising", "high", "falling"]


def ring(west: float, south: float) -> list:
    return [
        [west, south],
        [west + 0.011, south],
        [west + 0.011, south + 0.009],
        [west, south + 0.009],
    ]


def a_pass(t: str, day: str, stage: str, rest: int, under_way: int, seen: int, **changes) -> dict:
    base = {
        "t": t,
        "day": day,
        "weekday": "Sat",
        "weekend": True,
        "stage": stage,
        "height_m": 1.32,
        "hours_from_high": -2.1,
        "range_m": 1.9,
        "cover": 1.0,
        "clear": 98.2,
        "sun_deg": 40.1,
        "wind_kn": None,
        "water_km2": 301.3,
        "squares_seen": seen,
        "rest": rest,
        "under_way": under_way,
        "elsewhere": {"rest": 0, "under_way": 0},
        "dropped": {"ground": 4},
    }
    return base | changes


def count_document(made=None) -> dict:
    """What the cluster publishes: three passes of October 2026 and three squares.

    Made two days before the run time used in these tests. The first square holds
    most of the boats; the third was clear on one pass only.
    """
    made = made or NOW - timedelta(days=2)
    return {
        "schema": 1,
        "made": made.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rules": "da9a4cf5654f",
        "box": [174.42, -36.0, 174.64, -35.8],
        "square_m": 1000,
        "stages": STAGES,
        "turn_hours": 1.0,
        "seen_share": 0.5,
        "passes": [
            a_pass("2026-10-02T22:05Z", "2026-10-03", "rising", 4, 0, 3)
            | {"elsewhere": {"rest": 1, "under_way": 0}},
            a_pass("2026-10-06T22:10Z", "2026-10-07", "low", 0, 3, 2, weekend=False)
            | {"elsewhere": {"rest": 0, "under_way": 2}},
            a_pass("2026-10-10T22:01Z", "2026-10-11", "falling", 1, 1, 2),
        ],
        "squares": [
            {
                "ring": ring(174.50, -35.90),
                "fixed": False,
                "seen": [1, 1, 0, 1],
                "rest": [0, 2, 0, 1],
                "under_way": [1, 0, 0, 0],
            },
            {
                "ring": ring(174.511, -35.90),
                "fixed": True,
                "seen": [1, 1, 0, 1],
                "rest": [0, 0, 0, 0],
                "under_way": [0, 0, 0, 1],
            },
            {
                "ring": ring(174.522, -35.90),
                "fixed": False,
                "seen": [0, 1, 0, 0],
                "rest": [0, 1, 0, 0],
                "under_way": [0, 0, 0, 0],
            },
        ],
    }


def body(change=None, made=None) -> bytes:
    document = count_document(made)
    if change:
        change(document)
    return json.dumps(document).encode()


@pytest.fixture
def responses(forecast_json, marine_json, tide_csv, wind_field_json) -> dict:
    return {
        "store.example": body(),
        WIND_FIELD: wind_field_json,
        "/v1/forecast": forecast_json,
        "/v1/marine": marine_json,
        "tide-tables": tide_csv,
    }


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.delenv(config.FINE_WIND_ENV, raising=False)
    monkeypatch.setenv(config.PLANET_BOATS_ENV, ADDRESS)


def read(data_dir, name):
    return json.loads((data_dir / "published" / name).read_text())


# --- reading the cluster's file -----------------------------------------------------


def test_parse_keeps_the_passes_and_the_squares():
    count = cluster_boats.parse(body())

    assert count["made"] == (NOW - timedelta(days=2)).replace(microsecond=0)
    assert [p["stage"] for p in count["passes"]] == ["rising", "low", "falling"]
    assert count["passes"][0]["rest"] == 4 and count["passes"][0]["elsewhere"]["rest"] == 1
    assert count["passes"][1]["weekend"] is False
    assert len(count["squares"]) == 3
    assert count["squares"][0]["rest"] == [0, 2, 0, 1]
    assert count["squares"][1]["fixed"] is True


def test_parse_keeps_nothing_it_does_not_name():
    def slip(document):
        document["passes"][0]["boats"] = [{"lon": 174.503217, "lat": -35.896113}]
        document["squares"][0]["spots"] = [[174.506431, -35.893377]]
        document["scenes"] = ["20261002_220500_00_2506"]

    count = cluster_boats.parse(body(slip))
    text = json.dumps(count, default=str)

    for leaked in ("174.503217", "35.896113", "174.506431", "20261002_220500", "spots", "boats"):
        assert leaked not in text


def change(path: list, value):
    """A function that sets one value in the cluster's document, by its path."""

    def apply(document):
        target = document
        for step in path[:-1]:
            target = target[step]
        target[path[-1]] = value

    return apply


@pytest.mark.parametrize(
    ("spoil", "complaint"),
    [
        (change(["schema"], 2), "schema 1"),
        (change(["square_m"], 100), "1 km squares"),
        (change(["stages"], ["ebb", "flood", "high", "low"]), "four we know"),
        (change(["made"], "yesterday"), "does not match format"),
        (change(["passes"], []), "no passes"),
        (change(["passes", 0, "day"], "2026-10-02"), "is not on 2026-10-02 in New Zealand"),
        (change(["passes", 0, "stage"], "slack"), "not one of ours"),
        (change(["passes", 0, "rest"], -1), "not a count"),
        (change(["passes", 0, "rest"], True), "not a count"),
        (change(["passes", 0, "rest"], 4.5), "not a count"),
        (change(["passes", 0, "rest"], 6000), "not a count"),
        (change(["passes", 0, "elsewhere", "rest"], 5), "not a count"),
        (change(["passes", 0, "weekend"], "yes"), "neither true nor false"),
        (change(["passes", 0, "height_m"], float("nan")), "cannot be right"),
        (change(["passes", 0, "height_m"], 12.0), "cannot be right"),
        (change(["passes", 0, "clear"], 140), "cannot be right"),
        (change(["passes", 1, "t"], "2026-10-02T22:05Z"), "is not on|repeated or out of order"),
        (change(["passes", 2, "squares_seen"], 3), "saw more squares"),
        (change(["squares", 0, "ring"], ring(174.50, -35.90)[:3]), "four corners"),
        (change(["squares", 0, "ring", 0], [174.50, -35.90, 12.0]), "longitude and a latitude"),
        (change(["squares", 0, "ring", 0, 0], 151.2), "cannot be right"),
        (change(["squares", 0, "ring", 2], [174.56, -35.85]), "about 1 km across"),
        (change(["squares", 0, "fixed"], 1), "neither true nor false"),
        (change(["squares", 0, "seen"], [1, 1, 1]), "one entry for each stage"),
        (change(["squares", 0, "seen"], [1, 2, 0, 1]), "more passes than there were"),
        (change(["squares", 2, "seen"], [0, 0, 0, 0]), "no pass saw"),
        (change(["squares", 0, "rest"], [0, 2, 1, 0]), "never seen at"),
        (change(["squares", 0, "rest"], [0, 3, 0, 1]), "squares hold 5 boats"),
        (change(["squares", 1, "ring"], ring(174.50, -35.90)), "in the file twice"),
        (change(["turn_hours"], 12), "cannot be right"),
    ],
)
def test_parse_refuses_a_file_the_map_could_not_draw_honestly(spoil, complaint):
    with pytest.raises((ValueError, KeyError, TypeError), match=complaint):
        cluster_boats.parse(body(spoil))


def test_parse_refuses_a_pass_later_than_the_count():
    with pytest.raises(ValueError, match="later than the count"):
        cluster_boats.parse(body(made=NOW - timedelta(days=60)))


def test_parse_refuses_what_is_not_a_document():
    for wrong in (b"", b"[]", b'{"schema": 1, "made"', b"<html>"):
        with pytest.raises(ValueError):
            cluster_boats.parse(wrong)


# --- the bands ----------------------------------------------------------------------


def test_a_square_is_banded_by_boats_for_each_clear_pass():
    assert publish.boats_band(5, 2) is None  # clear on too few passes to say
    assert publish.boats_band(0, 6) == 0
    assert publish.boats_band(1, 6) == 1  # one boat in six passes
    assert publish.boats_band(3, 6) == 2  # exactly a half is still the second band
    assert publish.boats_band(4, 6) == 3
    assert publish.boats_band(6, 6) == 3
    assert publish.boats_band(12, 6) == 4
    assert publish.boats_band(13, 6) == 5
    assert len(publish.boats_band_labels()) == len(config.PLANET_BOATS_BREAKS) + 2
    assert publish.boats_band_labels()[:3] == ["Seen, no boat", "Up to 0.25 a pass", "0.25 to 0.5"]
    assert publish.boats_band_labels()[-1] == "Over 2 a pass"


# --- the hourly run -----------------------------------------------------------------


def test_with_no_address_the_source_does_not_exist(tmp_path, responses, monkeypatch):
    monkeypatch.delenv(config.PLANET_BOATS_ENV, raising=False)
    monkeypatch.delenv(config.FINE_WIND_ENV, raising=False)
    calls = []

    code = refresh.run(tmp_path, fake_get(responses, calls), now=NOW)

    assert code == 0
    assert len(calls) == 4  # nothing asked of the cluster's address
    assert "boats_planet.json" not in os.listdir(tmp_path / "published")
    status = read(tmp_path, "status.json")
    assert "cluster_boats" not in [source["id"] for source in status["sources"]]
    assert "optional" not in json.dumps(status)


def test_with_an_address_the_count_is_published(tmp_path, responses, configured):
    code = refresh.run(tmp_path, fake_get(responses), now=NOW)

    assert code == 0
    boats = read(tmp_path, "boats_planet.json")
    assert boats["schema"] == 1 and boats["on_trial"] is True
    assert boats["label"] == "Boats in 3 m pictures"
    assert (boats["first_pass"], boats["last_pass"]) == ("2026-10-03", "2026-10-11")
    assert boats["made"] == "2026-11-24T04:05Z"
    assert boats["show_until"] == "2027-02-07T04:05Z"
    assert boats["groups"] == [
        {"id": "rest", "label": "At rest", "boats": 5, "boats_per_pass": 1.7},
        {"id": "under_way", "label": "Under way", "boats": 4, "boats_per_pass": 1.3},
    ]
    assert boats["stages"] == [
        {"id": "low", "label": "Low water", "passes": 1},
        {"id": "rising", "label": "Rising", "passes": 1},
        {"id": "high", "label": "High water", "passes": 0},
        {"id": "falling", "label": "Falling", "passes": 1},
    ]
    assert boats["weekend_passes"] == 2
    first, second, third = boats["squares"]
    assert (first["seen"], first["rest"], first["under_way"]) == (3, 3, 1)
    assert (first["rest_band"], first["under_way_band"]) == (3, 2)
    assert (second["rest_band"], second["under_way_band"]) == (0, 2)
    assert second["fixed"] is True and boats["fixed_squares"] == 1
    assert (third["seen"], third["rest_band"], third["under_way_band"]) == (1, None, None)
    assert first["by_stage"] == {
        "seen": [1, 1, 0, 1],
        "rest": [0, 2, 0, 1],
        "under_way": [1, 0, 0, 0],
    }
    assert boats["passes"][0] == {
        "t": "2026-10-02T22:05Z",
        "day": "2026-10-03",
        "weekend": True,
        "stage": "rising",
        "height_m": 1.32,
        "clear": 98,
        "squares_seen": 3,
        "rest": 4,
        "under_way": 0,
    }
    # Planet's credit, as its terms ask, with the year the pictures were taken.
    assert boats["credit"] == "Boat counts made from imagery © 2026 Planet Labs"
    assert boats["citation"].startswith("Planet Team (2026). Planet Application Program Interface")
    # The pictures were taken at about eleven in the morning there.
    assert "between 11:01 and 11:10 New Zealand time" in boats["limits"][0]

    status = read(tmp_path, "status.json")
    assert status["ok"] is True
    last = status["sources"][-1]
    assert (last["id"], last["name"]) == ("cluster_boats", "Boats in 3 m pictures")
    assert (last["ok"], last["optional"]) == (True, True)
    assert all("optional" not in source for source in status["sources"][:-1])


def test_the_published_count_is_called_what_it_is(tmp_path, responses, configured):
    refresh.run(tmp_path, fake_get(responses), now=NOW)
    text = (tmp_path / "published" / "boats_planet.json").read_text()
    boats = json.loads(text)

    assert "not where fish are" in boats["note"]
    for wrong in ("fishing spot", "hotspot", "hot spot", "catch", "forecast"):
        assert wrong not in text.lower()
    assert "No person has checked it" in boats["check"]["judged_by"]

    def keys(value):
        if isinstance(value, dict):
            return set(value) | {k for v in value.values() for k in keys(v)}
        if isinstance(value, list):
            return {k for v in value for k in keys(v)}
        return set()

    # The corners of the squares are the only positions in it.
    assert not keys(boats) & {"lon", "lat", "x", "y", "box", "boats_at", "points", "scenes"}


def test_the_years_of_the_pictures_are_in_the_credit():
    count = cluster_boats.parse(body())
    count["passes"][0]["t"] = count["passes"][0]["t"].replace(year=2025)

    boats = publish.build_planet_boats(NOW, count, NOW)

    assert boats["credit"] == "Boat counts made from imagery © 2025–2026 Planet Labs"
    assert boats["citation"].startswith("Planet Team (2026).")


def test_the_cluster_being_down_is_reported_and_is_not_the_sites_trouble(
    tmp_path, responses, configured, capsys
):
    published = tmp_path / "published"
    published.mkdir()
    (published / "boats_planet.json").write_bytes(SENTINEL)

    code = refresh.run(tmp_path, fake_get(responses | {"store.example": DOWN}), now=NOW)

    assert code == 0
    assert (published / "boats_planet.json").read_bytes() == SENTINEL  # the last good one stays
    status = read(tmp_path, "status.json")
    assert status["ok"] is True  # an optional source does not count
    last = status["sources"][-1]
    assert (last["id"], last["ok"], last["optional"]) == ("cluster_boats", False, True)
    assert "connection refused" in last["message"]
    assert "boats_planet.json left as it was" in capsys.readouterr().err


def test_a_count_made_too_long_ago_is_not_shown_however_freshly_fetched(
    tmp_path, responses, configured
):
    def long_ago(document):
        document["made"] = "2026-09-01T03:30:00Z"
        for entry in document["passes"]:
            entry["t"] = entry["t"].replace("2026-10", "2026-07")
            entry["day"] = entry["day"].replace("2026-10", "2026-07")

    refresh.run(tmp_path, fake_get(responses | {"store.example": body(long_ago)}), now=NOW)

    assert "boats_planet.json" not in os.listdir(tmp_path / "published")
    last = read(tmp_path, "status.json")["sources"][-1]
    assert last["ok"] is False
    assert last["message"] == "the newest count was made on 2026-09-01, too long ago to show"


def test_a_count_from_the_future_is_not_shown(tmp_path, responses, configured):
    ahead = body(made=NOW + timedelta(days=30))

    refresh.run(tmp_path, fake_get(responses | {"store.example": ahead}), now=NOW)

    assert "boats_planet.json" not in os.listdir(tmp_path / "published")
    assert "has not come yet" in read(tmp_path, "status.json")["sources"][-1]["message"]


def test_a_broken_file_from_the_cluster_falls_back_to_the_last_good_one(
    tmp_path, responses, configured
):
    refresh.run(tmp_path, fake_get(responses), now=NOW)

    def wrong(document):
        document["squares"][0]["rest"] = [0, 9, 0, 1]  # the squares no longer add up

    later = NOW + timedelta(hours=7)  # past the wait between fetches
    refresh.run(tmp_path, fake_get(responses | {"store.example": body(wrong)}), now=later)

    boats = read(tmp_path, "boats_planet.json")
    assert boats["generated_at"] == "2026-11-26T11:05:12Z"  # republished from the cached copy
    assert boats["squares"][0]["rest"] == 3
    last = read(tmp_path, "status.json")["sources"][-1]
    assert (last["ok"], last["stale"]) == (True, True)
    assert "squares hold" in last["message"]


def test_the_count_is_asked_for_a_few_times_a_day_not_every_hour(tmp_path, responses, configured):
    calls = []
    for hour in range(5):
        refresh.run(tmp_path, fake_get(responses, calls), now=NOW + timedelta(hours=hour))
    assert sum(1 for url in calls if "store.example" in url) == 1

    refresh.run(tmp_path, fake_get(responses, calls), now=NOW + timedelta(hours=7))
    assert sum(1 for url in calls if "store.example" in url) == 2


def test_both_cluster_sources_are_optional_together(tmp_path, responses, monkeypatch):
    from test_cluster_wind import ADDRESS as WIND_ADDRESS
    from test_cluster_wind import body as wind_body

    monkeypatch.setenv(config.FINE_WIND_ENV, WIND_ADDRESS)
    monkeypatch.setenv(config.PLANET_BOATS_ENV, ADDRESS)
    answers = {"results/wind": wind_body(), "results/planet": DOWN} | copy.copy(responses)

    assert refresh.run(tmp_path, fake_get(answers), now=NOW) == 0

    status = read(tmp_path, "status.json")
    assert status["ok"] is True
    assert [(s["id"], s["ok"]) for s in status["sources"][-2:]] == [
        ("cluster_wind", True),
        ("cluster_boats", False),
    ]
