"""The run of the tide at named places: from made-up constants, then from the real ones."""

import gzip
import json
import math
from array import array
from datetime import UTC, datetime, timedelta

import pytest

from breamfish import config, currents, harmonic, publish, tiderun

NOW = datetime(2026, 11, 29, 1, 30, tzinfo=UTC)
HOURS = publish.window(NOW)
KN = 3600 / 1852


def write(tmp_path, *, north=1.0, peak=1.0, places=True):
    """Constants for one wet point whose current runs north and south with M2.

    north is the wave's amplitude and peak the stored usual peak, both in m/s.
    """
    meta = {
        "schema": 2,
        "built": "2026-12-03",
        "version": "abcd0123",
        "lats": [-35.8],
        "lons": [174.5],
        "points": 1,
        "constituents": ["M2"],
        "unit_m_s": 0.0001,
    }
    if places:
        meta["places"] = [
            {
                "id": "channel",
                "name": "In the channel",
                "lat": -35.8,
                "lon": 174.5,
                "point": 0,
                "usual_peak_m_s": peak,
                "flood_deg": 0,
            }
        ]
    # u: nothing. v: the mean, A cos G, A sin G. Then the usual peak.
    values = [0, 0, 0, 0, round(north * 10000), 0, round(peak * 10000)]
    (tmp_path / "c.json").write_text(json.dumps(meta))
    (tmp_path / "c.bin.gz").write_bytes(
        gzip.compress(bytes([0b10000000]) + array("h", values).tobytes())
    )
    return currents.Constants(tmp_path / "c.json", tmp_path / "c.bin.gz")


def north_at(t, amplitude=1.0):
    f, angle = harmonic.argument("M2", t)
    return amplitude * KN * f * math.cos(math.radians(angle))


# --- the pieces ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("east", "north", "bearing"),
    [(0, 1, 0), (1, 0, 90), (0, -1, 180), (-1, 0, 270), (1, 1, 45), (-0.001, 1, 0)],
)
def test_towards_is_where_the_water_is_going(east, north, bearing):
    assert tiderun.towards(east, north) == bearing


def test_along_is_positive_with_the_bearing_and_negative_against_it():
    assert tiderun.along(0, 2, 0) == pytest.approx(2)
    assert tiderun.along(0, 2, 180) == pytest.approx(-2)
    assert tiderun.along(0, 2, 90) == pytest.approx(0)
    assert tiderun.along(1, 1, 45) == pytest.approx(math.sqrt(2))


@pytest.mark.parametrize(
    ("share", "level"), [(0.0, 1), (0.24, 1), (0.25, 2), (0.49, 2), (0.5, 3), (1.3, 3)]
)
def test_the_classes_change_at_a_quarter_and_a_half_of_the_usual_peak(share, level):
    assert tiderun.run_class(share) == level


def test_config_holds_the_agreed_rule():
    assert config.TIDE_RUN["slack_share"] == 0.25
    assert config.TIDE_RUN["running_share"] == 0.5
    assert config.TIDE_RUN["min_peak_kn"] == 0.2
    # The moments looked at are spread evenly through the hour and centred on it.
    assert sum(config.TIDE_RUN["near_minutes"]) == 0
    assert max(config.TIDE_RUN["near_minutes"]) < 30


def test_an_hour_that_holds_the_turn_has_speed_but_went_nowhere():
    speed, east, north = tiderun.hour_of([(0, 0.6), (0, 0.2), (0, -0.2), (0, -0.6)])
    assert speed == pytest.approx(0.4)
    assert (east, north) == pytest.approx((0, 0))


# --- a made-up place ----------------------------------------------------------------


def test_each_hour_is_the_average_of_the_moments_around_it(tmp_path):
    (place,) = tiderun.build(write(tmp_path), HOURS)
    near = [timedelta(minutes=m) for m in config.TIDE_RUN["near_minutes"]]
    for n in (0, 7, 100):
        flows = [north_at(HOURS[n] + offset) for offset in near]
        speed = sum(abs(v) for v in flows) / len(flows)
        assert place["speed_kn"][n] == pytest.approx(speed, abs=0.006)
        assert place["along_kn"][n] == pytest.approx(sum(flows) / len(flows), abs=0.006)
        assert place["share"][n] == pytest.approx(speed / place["usual_peak_kn"], abs=0.006)


def test_a_place_says_which_way_and_how_hard_for_every_hour(tmp_path):
    (place,) = tiderun.build(write(tmp_path), HOURS)
    assert place["id"] == "channel" and place["rated"] is True
    assert place["usual_peak_kn"] == 1.94
    for key in ("speed_kn", "towards_deg", "along_kn", "share", "state", "run"):
        assert len(place[key]) == len(HOURS)
    assert set(place["state"]) == {"flood", "ebb", "slack"}
    assert set(place["run"]) == {1, 2, 3}
    for n in range(len(HOURS)):
        # The class is the one the published share gives, and the state follows the class.
        assert place["run"][n] == tiderun.run_class(place["share"][n])
        assert (place["state"][n] == "slack") == (place["run"][n] == 1)
        if place["state"][n] == "flood":
            assert place["along_kn"][n] > 0 and place["towards_deg"][n] == 0
        if place["state"][n] == "ebb":
            assert place["along_kn"][n] < 0 and place["towards_deg"][n] == 180


def test_the_hour_nearest_a_turn_is_slack(tmp_path):
    (place,) = tiderun.build(write(tmp_path), HOURS)
    turns = 0
    for n in range(len(HOURS) - 1):
        before, after = north_at(HOURS[n]), north_at(HOURS[n + 1])
        if (before < 0) == (after < 0):
            continue
        turns += 1
        # The turn is nearer one of the two hours, by how far each is from nought.
        nearest = n if abs(before) < abs(after) else n + 1
        assert place["state"][nearest] == "slack"
    assert turns >= 28  # two tides a day for eight days, near enough


def test_a_weak_place_is_not_rated(tmp_path):
    (place,) = tiderun.build(write(tmp_path, north=0.05, peak=0.05), HOURS)
    assert place["rated"] is False
    assert place["usual_peak_kn"] == 0.1
    assert set(place["share"]) == {None} and set(place["state"]) == {None}
    assert set(place["run"]) == {0}
    # What it does is still given.
    assert max(place["speed_kn"]) > 0.05


def test_constants_without_places_give_none(tmp_path):
    assert tiderun.build(write(tmp_path, places=False), HOURS) == []


# --- the committed constants --------------------------------------------------------


def test_every_zone_has_its_place_in_the_committed_constants():
    made = currents.Constants()
    named = {place["id"] for place in made.meta["places"]}
    assert {zone["tide_place"] for zone in config.ZONES} <= named
    for place in made.meta["places"]:
        assert 0 <= place["point"] < made.meta["points"]
        stored = made.usual_peak[place["point"]] / KN
        assert place["usual_peak_m_s"] == pytest.approx(stored, abs=0.001)


def test_the_entrance_is_rated_and_the_open_bay_is_not():
    places = {place["id"]: place for place in tiderun.build(currents.Constants(), HOURS)}
    entrance = places["home_point"]
    assert entrance["rated"] is True
    assert 1.5 < entrance["usual_peak_kn"] < 2.5
    # The flood runs into the harbour, to the north and west; the ebb is the stronger.
    assert 270 <= entrance["flood_deg"] <= 360
    assert -min(entrance["along_kn"]) > max(entrance["along_kn"]) > 0.5
    assert {"flood", "ebb", "slack"} == set(entrance["state"])
    # Slack is short: an hour or two a turn, four turns a day.
    slack = entrance["state"].count("slack") / len(HOURS)
    assert 0.1 < slack < 0.4
    assert places["bream_bay"]["rated"] is False
    assert places["outer_bay"]["rated"] is False
