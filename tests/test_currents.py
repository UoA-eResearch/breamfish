"""Tidal currents: predicted from a made-up set of constants, then from the real ones."""

import base64
import gzip
import json
import math
from array import array
from datetime import UTC, datetime, timedelta

import pytest

from breamfish import config, currents, harmonic, publish

NOW = datetime(2026, 11, 29, 1, 30, tzinfo=UTC)


def write(tmp_path, *, points=3, mask=0b11010000, columns=3, values=None, version="abcd0123"):
    """Constants on a lattice of two rows by three, with one constituent, M2."""
    meta = {
        "schema": 1,
        "built": "2026-11-29",
        "version": version,
        "lats": [-35.8, -35.9],
        "lons": [174.4, 174.5, 174.6],
        "points": points,
        "constituents": ["M2"],
        "unit_m_s": 0.0001,
    }
    if values is None:
        # u: mean 0, A cos G 5000 steps (0.5 m/s), A sin G 0. v: a mean of 0.1 m/s.
        values = [0] * 3 + [5000] * 3 + [0] * 3 + [1000] * 3 + [0] * 3 + [0] * 3
    body = bytes([mask]) + array("h", values).tobytes()
    (tmp_path / "c.json").write_text(json.dumps(meta))
    (tmp_path / "c.bin.gz").write_bytes(gzip.compress(body))
    return tmp_path / "c.json", tmp_path / "c.bin.gz"


def decode(text):
    return array("b", base64.b64decode(text))


def test_a_current_is_the_sum_of_its_waves(tmp_path):
    made = currents.Constants(*write(tmp_path))
    u, v = made.at(NOW)
    f, angle = harmonic.argument("M2", NOW)
    assert u == pytest.approx([0.5 * 3600 / 1852 * f * math.cos(math.radians(angle))] * 3)
    assert v == pytest.approx([0.1 * 3600 / 1852] * 3)


def test_files_that_do_not_match_each_other_are_refused(tmp_path):
    with pytest.raises(ValueError, match="does not match"):
        currents.Constants(*write(tmp_path, values=[0] * 17))
    with pytest.raises(ValueError, match="wet mask"):
        currents.Constants(*write(tmp_path, mask=0b11110000))


def test_days_are_written_once_and_the_index_names_only_files_that_exist(tmp_path):
    published = tmp_path / "published"
    published.mkdir()
    made = currents.Constants(*write(tmp_path))
    hours = publish.window(NOW)
    index = currents.publish_into(published, made, hours, NOW)

    listed = [t for day in index["days"] for t in day["hours"]]
    assert listed == [publish.iso_minute(t) for t in hours]
    first = published / index["days"][0]["file"]
    day = json.loads(first.read_text())
    assert len(decode(day["u"])) == 3 * len(day["hours"])
    t = hours[0]
    u, _ = made.at(t)
    assert decode(day["u"])[0] * currents.STEP_KN == pytest.approx(u[0], abs=currents.STEP_KN / 2)

    stamp = first.stat().st_mtime_ns
    currents.publish_into(published, made, hours, NOW + timedelta(hours=1))
    assert first.stat().st_mtime_ns == stamp


def test_old_days_go_and_yesterday_stays(tmp_path):
    published = tmp_path / "published"
    published.mkdir()
    made = currents.Constants(*write(tmp_path))
    for offset in (0, 1, 2):
        later = NOW + timedelta(days=offset)
        currents.publish_into(published, made, publish.window(later), later)
    dates = sorted(p.name.split("_")[1] for p in published.glob("currents_*.json"))
    assert dates[0] == "2026-11-30"  # the day before the last window's first day


def write_with_peaks(tmp_path):
    """The same lattice as a file of schema 2: a row of usual peaks follows the constants."""
    meta_path, data_path = write(tmp_path)
    meta = json.loads(meta_path.read_text()) | {"schema": 2}
    meta["places"] = [
        {
            "id": "here",
            "name": "Here",
            "lat": -35.8,
            "lon": 174.5,
            "point": 1,
            "usual_peak_m_s": 0.6,
            "flood_deg": 90,
        }
    ]
    meta["usual_peak"] = "how it is worked out"
    values = [0] * 3 + [5000] * 3 + [0] * 3 + [1000] * 3 + [0] * 3 + [0] * 3 + [4000, 6000, 8000]
    meta_path.write_text(json.dumps(meta))
    data_path.write_bytes(gzip.compress(bytes([0b11010000]) + array("h", values).tobytes()))
    return meta_path, data_path


def test_a_newer_file_holds_each_points_usual_peak(tmp_path):
    made = currents.Constants(*write_with_peaks(tmp_path))
    assert made.usual_peak == pytest.approx(
        [0.4 * 3600 / 1852, 0.6 * 3600 / 1852, 0.8 * 3600 / 1852]
    )
    # The constants before it are read as they were.
    assert made.at(NOW) == currents.Constants(*write(tmp_path)).at(NOW)


def test_an_older_file_has_no_usual_peak(tmp_path):
    assert currents.Constants(*write(tmp_path)).usual_peak is None


def test_a_newer_file_without_its_peaks_is_refused(tmp_path):
    meta_path, data_path = write(tmp_path)
    meta_path.write_text(json.dumps(json.loads(meta_path.read_text()) | {"schema": 2}))
    with pytest.raises(ValueError, match="does not match"):
        currents.Constants(meta_path, data_path)


def test_a_series_at_a_few_points_is_what_the_whole_lattice_gives(tmp_path):
    made = currents.Constants(*write_with_peaks(tmp_path))
    times = [NOW, NOW + timedelta(minutes=15), NOW + timedelta(hours=7)]
    first, last = made.series([0, 2], times)
    for n, t in enumerate(times):
        u, v = made.at(t)
        assert first[n] == pytest.approx((u[0], v[0]))
        assert last[n] == pytest.approx((u[2], v[2]))


def test_the_index_carries_the_places_and_the_rule_for_the_methods_page(tmp_path):
    published = tmp_path / "published"
    published.mkdir()
    made = currents.Constants(*write_with_peaks(tmp_path))
    index = currents.publish_into(published, made, publish.window(NOW), NOW)
    assert index["places"][0]["id"] == "here"
    assert index["tide_run"] == config.TIDE_RUN
    assert index["usual_peak"] == "how it is worked out"
    # An older file has none of them, and the index says nothing.
    older = currents.publish_into(
        published, currents.Constants(*write(tmp_path)), publish.window(NOW), NOW
    )
    assert "places" not in older and "tide_run" not in older


def test_too_fast_a_current_is_held_at_the_largest_that_fits():
    assert list(decode(currents.packed([[9.0, -9.0, 0.0125 * 3]]))) == [127, -127, 2]


def test_the_committed_constants_load_and_are_sane():
    made = currents.Constants()
    assert set(made.meta["constituents"]) <= set(harmonic.NAMES)
    assert "M2" in made.meta["constituents"]
    # The usual peak is an ordinary tide's fastest: under the fastest of a spring tide.
    assert len(made.usual_peak) == made.meta["points"]
    assert 1.5 < max(made.usual_peak) < 3.0 and min(made.usual_peak) >= 0
    fastest = 0.0
    # A spring tide and its ebb, hour by hour.
    for hour in range(13):
        u, v = made.at(datetime(2026, 11, 25, tzinfo=UTC) + timedelta(hours=hour))
        fastest = max(fastest, max(math.hypot(a, b) for a, b in zip(u, v, strict=True)))
    assert 1.5 < fastest < 127 * currents.STEP_KN
