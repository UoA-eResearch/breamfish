"""The habitat index by the hour: on a made-up bay with a made-up tide, then the real inputs.

The bay is 12 cells square and all sea, sand, far from reef. It deepens eastwards by 3 m
a cell. The tide model has two points where the tide runs hard: one in 6 m of water and
one in 30 m. The made-up tide runs at a share of its usual peak that is set hour by hour.
"""

import base64
import json
import random
from datetime import UTC, datetime, timedelta

import pytest

import build_habitat
from breamfish import config, currents, grids, habitat, habitat_hours, publish

N = 12
GRID = grids.Grid(west_e=1_724_100.0, north_n=6_039_600.0, cell_m=100.0, ncols=N, nrows=N)
SHALLOW, DEEP = (6, 2), (6, 10)  # (row, col) of the two cells with a tide point in them
# 13:00 on 15 September 2026 in New Zealand: spring, and before daylight time.
NOW = datetime(2026, 9, 15, 1, 0, tzinfo=UTC)
FULL = habitat.stored(1.0)


def at(row, col):
    return row * N + col


class Tide:
    """Constants whose current at every point is a set share of its usual peak, by hour."""

    def __init__(self, shares=None, version="feedf00d"):
        self.meta = {"version": version}
        self.usual_peak = [0.6, 0.6]  # knots
        self.u = [list(self.usual_peak)]
        self.v = [[0.0, 0.0]]
        self.shares = shares or {}
        self.asked = 0

    def weights(self, t):
        self.asked += 1
        # The moments of an hour are within half an hour of it: all take the hour's share.
        hour = (t + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
        return [self.shares.get(hour, 1.0)]


@pytest.fixture(scope="module")
def inputs():
    cells = [divmod(i, N) for i in range(N * N)]
    bay = build_habitat.Inputs(
        grid=GRID,
        sea=[True] * (N * N),
        depth=[col * 3.0 for _, col in cells],
        bottom=["sand"] * (N * N),
        reef=[5000.0] * (N * N),
        shore=[(col + 1) * 100.0 for _, col in cells],
        reserve=[False] * (N * N),
        bottom_labels={key: key for key in ("rock", "sand", "mud", "soft", "shell", "coarse")},
        seabed_built="2026-01-01",
        tide=build_habitat.TidePoints(
            version="feedf00d",
            east=[GRID.centre(at(*cell))[0] for cell in (SHALLOW, DEEP)],
            north=[GRID.centre(at(*cell))[1] for cell in (SHALLOW, DEEP)],
            usual_peak_m_s=[0.31, 0.31],
        ),
    )
    species = habitat.load_species("snapper")
    built = build_habitat.build(species, bay, [])
    return habitat_hours.Inputs(species, built.hourly.meta, built.hourly.body)


def sea(hours, degrees):
    """A marine forecast of one zone with the same sea surface temperature every hour."""
    return [{habitat_hours._SST: dict.fromkeys(hours, degrees)}]


def window(days=2):
    return publish.window(NOW)[: 24 * days]


def read(published, name):
    return json.loads((published / name).read_text())


class Day:
    """A day's file, unpacked the way the site unpacks it."""

    def __init__(self, inputs, document):
        self.document = document
        columns = inputs.columns
        self.tidal = [c for c, w in zip(columns["cell"], columns["tide_weight"], strict=True) if w]
        self.point = dict(zip(columns["cell"], columns["tide_point"], strict=True))
        self.season = dict(
            zip(columns["cell"], columns[f"index_{document['season']}"], strict=True)
        )
        self.index = base64.b64decode(document["index"])
        self.tide = base64.b64decode(document["factors"]["tide"]["values"])
        self.points = len(columns["points"])
        self.cold_cells, self.cold, self.day_index = [], b"", b""
        if document["day"]:
            mask = base64.b64decode(document["day"]["cells"])
            self.cold_cells = [i for i in range(N * N) if mask[i >> 3] & (0x80 >> (i & 7))]
            self.cold = base64.b64decode(document["factors"]["temperature"]["values"])
            self.day_index = base64.b64decode(document["day"]["index"])

    def index_at(self, hour, cell):
        """The stored index the site would paint at a cell for an hour of the day."""
        if cell in self.tidal:
            return self.index[hour * len(self.tidal) + self.tidal.index(cell)]
        if cell in self.cold_cells:
            return self.day_index[self.cold_cells.index(cell)]
        return self.season.get(cell)  # a cell the file does not name keeps the season's

    def tide_at(self, hour, cell):
        return self.tide[hour * self.points + self.point[cell] - 1]

    def cold_at(self, cell):
        return self.cold[self.cold_cells.index(cell)] if cell in self.cold_cells else FULL


def publish_day(tmp_path, inputs, tide, marine, hours=None):
    hours = hours or window()
    index = habitat_hours.publish_into(tmp_path, inputs, tide, marine, hours, NOW)
    return index, Day(inputs, read(tmp_path, index["days"][0]["file"]))


# --- The pieces ---------------------------------------------------------------------------


def test_the_index_over_stored_values_is_the_formula_in_habitat():
    chooser = random.Random(3)
    for _ in range(500):
        index, tide, cold = (chooser.randint(1, FULL) for _ in range(3))
        weight, share = chooser.choice([2.0, 3.0]), chooser.random()
        expected = habitat.hourly_index(
            habitat.unstored(index),
            weight,
            [(habitat.unstored(tide), share), (habitat.unstored(cold), 1.0)],
        )
        got = habitat_hours.index_code(index, weight, [(tide, share), (cold, 1.0)])
        assert got == habitat.stored(expected)
    assert habitat_hours.index_code(120, 3.0, [(FULL, 1.0)]) == 120


def test_a_days_temperature_is_its_mean_over_the_hours_and_the_zones():
    day = window(1)
    cool, warm = dict.fromkeys(day, 16.0), dict.fromkeys(day, 17.0)
    warm[day[0]] = None  # a missing value is left out of that hour's mean
    marine = [{habitat_hours._SST: cool}, {habitat_hours._SST: warm}]
    found = habitat_hours.temperature_of(marine, day)
    assert found == {"state": "ok", "sst_c": 16.5, "hours": 24}


def test_a_day_with_too_few_hours_or_a_wild_figure_has_no_temperature_to_use():
    day = window(1)
    assert habitat_hours.temperature_of(None, day)["state"] == "missing"
    few = [{habitat_hours._SST: dict.fromkeys(day[:11], 16.0)}]
    assert habitat_hours.temperature_of(few, day) == {
        "state": "missing",
        "sst_c": None,
        "hours": 11,
    }
    half = [{habitat_hours._SST: dict.fromkeys(day[:12], 16.0)}]
    assert habitat_hours.temperature_of(half, day)["state"] == "ok"
    low, high = config.HABITAT_HOURS["sst_range_c"]
    for wild in (low - 0.5, high + 0.5, -999.0):
        found = habitat_hours.temperature_of(sea(day, wild), day)
        assert found["state"] == "out_of_range" and found["sst_c"] == wild
    assert habitat_hours.temperature_of(sea(day, low), day)["state"] == "ok"


# --- A day's file ---------------------------------------------------------------------------


def test_a_file_is_written_for_each_local_day_and_the_index_names_them(tmp_path, inputs):
    hours = window(2)
    index, day = publish_day(tmp_path, inputs, Tide(), sea(hours, 19.0), hours)
    version = inputs.meta["version"]
    assert [entry["date"] for entry in index["days"]] == ["2026-09-15", "2026-09-16"]
    assert index["days"][0]["file"] == f"habitat_snapper_2026-09-15_{version}.json"
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(
        [entry["file"] for entry in index["days"]] + ["habitat_hours.json"]
    )
    assert read(tmp_path, "habitat_hours.json") == index
    assert index["schema"] == 1 and index["version"] == version and index["on_trial"] is True
    assert index["tide_version"] == "feedf00d"
    entry = index["days"][0]
    assert entry["season"] == "spring" and len(entry["hours"]) == 24
    assert entry["hours"][0] == "2026-09-14T12:00Z"  # local midnight
    assert entry["temperature"] == {"state": "ok", "sst_c": 19.0, "hours": 24, "cold": 0.0}

    document = day.document
    assert document["schema"] == 1 and document["version"] == version
    assert document["date"] == "2026-09-15" and document["season"] == "spring"
    assert document["hours"] == entry["hours"]
    assert len(day.index) == 24 * len(day.tidal) and len(day.tide) == 24 * 2
    assert at(*SHALLOW) in day.tidal and at(*DEEP) in day.tidal


def test_with_the_tide_running_and_the_water_warm_it_is_the_seasons_index(tmp_path, inputs):
    hours = window(1)
    _, day = publish_day(tmp_path, inputs, Tide(), sea(hours, 19.0), hours)
    assert day.document["day"] is None
    assert day.document["factors"]["temperature"]["values"] is None
    for hour in range(24):
        for cell in day.tidal:
            assert day.tide_at(hour, cell) == FULL
            assert day.index_at(hour, cell) == day.season[cell]


def test_slack_water_lowers_a_cell_the_tide_counts_at_and_no_other(tmp_path, inputs):
    hours = window(1)
    shares = {hours[3]: 0.0, hours[4]: 0.25, hours[5]: 0.375, hours[6]: 0.5}
    _, day = publish_day(tmp_path, inputs, Tide(shares), sea(hours, 19.0), hours)
    cell = at(*SHALLOW)
    tide = habitat.load_species("snapper").factor("tide")
    for hour, share in ((3, 0.0), (4, 0.25), (5, 0.375), (6, 0.5), (7, 1.0)):
        factor = habitat.stored(tide.suitability(share, ""))
        assert day.tide_at(hour, cell) == factor
        expected = habitat.hourly_index(
            habitat.unstored(day.season[cell]), 3.0, [(habitat.unstored(factor), 1.0)]
        )
        assert day.index_at(hour, cell) == habitat.stored(expected)
    assert day.tide_at(3, cell) == habitat.stored(0.3)
    assert day.index_at(3, cell) < day.index_at(4, cell) < day.index_at(5, cell)
    assert day.index_at(6, cell) == day.index_at(7, cell) == day.season[cell]
    # A cell four hundred metres off has no tide point within reach: the season's index.
    away = at(SHALLOW[0] - 4, SHALLOW[1])
    assert away not in day.tidal and day.index_at(3, away) == day.season[away]


def test_cold_water_holds_the_shallows_back_for_the_whole_day(tmp_path, inputs):
    hours = window(1)
    index, day = publish_day(tmp_path, inputs, Tide(), sea(hours, 15.0), hours)
    assert index["days"][0]["temperature"]["cold"] == 1.0
    said = day.document["factors"]["temperature"]
    assert said["by"] == "day" and said["state"] == "ok" and said["cold"] == 1.0
    assert day.document["day"]["count"] == len(day.cold_cells) > 0

    species = inputs.species
    depth = species.factor("depth")
    shallow, deep, away = at(*SHALLOW), at(*DEEP), at(1, 4)  # 6 m, 30 m, and 12 m with no tide
    # Fully cold, a spring cell scores on depth what the winter curve gives it.
    for cell, metres in ((shallow, 6.0), (away, 12.0)):
        own = habitat.stored(depth.suitability(metres, "spring"))
        winter = habitat.stored(depth.suitability(metres, "winter"))
        left = habitat.held_back(habitat.unstored(own), habitat.unstored(winter), 1.0)
        assert day.cold_at(cell) == habitat.stored(left) < FULL
        expected = habitat.hourly_index(habitat.unstored(day.season[cell]), 3.0, [(left, 1.0)])
        assert abs(day.index_at(0, cell) - habitat.stored(expected)) <= 1  # the factor is stored
        assert day.index_at(0, cell) < day.season[cell]
        assert day.index_at(0, cell) == day.index_at(23, cell)
    # Deep water, where the winter curve is the higher one, is left alone.
    assert deep not in day.cold_cells and day.index_at(0, deep) == day.season[deep]


def test_cold_and_slack_together_lower_a_cell_by_both(tmp_path, inputs):
    hours = window(1)
    _, day = publish_day(tmp_path, inputs, Tide({hours[3]: 0.0}), sea(hours, 15.0), hours)
    cell = at(*SHALLOW)
    expected = habitat_hours.index_code(
        day.season[cell], 3.0, [(day.tide_at(3, cell), 1.0), (day.cold_at(cell), 1.0)]
    )
    assert day.index_at(3, cell) == expected < day.index_at(4, cell) < day.season[cell]


def test_between_the_two_temperatures_the_water_counts_as_partly_cold(tmp_path, inputs):
    hours = window(1)
    index, day = publish_day(tmp_path, inputs, Tide(), sea(hours, 16.2), hours)
    cold = index["days"][0]["temperature"]["cold"]
    assert cold == 0.52  # (17.3 - 16.2) / (17.3 - 15.2), to two places
    cell = at(1, 4)
    fully = habitat.held_back(
        *(inputs.species.factor("depth").suitability(12.0, s) for s in ("spring", "winter")), 1.0
    )
    partly = 1 - cold * (1 - fully)
    assert fully < partly < 1
    assert habitat.unstored(day.cold_at(cell)) == pytest.approx(partly, abs=0.006)


def test_with_no_temperature_its_factor_is_left_at_one_and_the_file_says_so(tmp_path, inputs):
    hours = window(1)
    for marine, state in ((None, "missing"), (sea(hours, 45.0), "out_of_range")):
        index, day = publish_day(tmp_path, inputs, Tide({hours[3]: 0.0}), marine, hours)
        assert index["days"][0]["temperature"]["state"] == state
        assert index["days"][0]["temperature"]["cold"] is None
        said = day.document["factors"]["temperature"]
        assert said == {"by": "day", "values": None, "state": state, "cold": None}
        assert day.document["day"] is None
        # The tide still counts, and a cell it does not reach keeps the season's index.
        assert day.index_at(3, at(*SHALLOW)) < day.season[at(*SHALLOW)]
        assert day.index_at(4, at(*SHALLOW)) == day.season[at(*SHALLOW)]


def test_in_winter_cold_water_changes_nothing(tmp_path, inputs):
    winter = datetime(2026, 7, 15, 1, 0, tzinfo=UTC)
    hours = publish.window(winter)[:24]
    index = habitat_hours.publish_into(tmp_path, inputs, Tide(), sea(hours, 13.0), hours, winter)
    entry = index["days"][0]
    assert entry["season"] == "winter" and entry["temperature"]["cold"] == 1.0
    day = Day(inputs, read(tmp_path, entry["file"]))
    assert day.document["day"] is None
    assert all(day.index_at(0, cell) == day.season[cell] for cell in day.tidal)


# --- Publishing -----------------------------------------------------------------------------


def test_a_day_is_made_once_and_made_again_only_when_its_temperature_moves(tmp_path, inputs):
    hours = window(2)
    tide = Tide()
    index = habitat_hours.publish_into(tmp_path, inputs, tide, sea(hours, 19.0), hours, NOW)
    asked = tide.asked
    assert asked == 2 * 24 * len(config.TIDE_RUN["near_minutes"])
    paths = [tmp_path / entry["file"] for entry in index["days"]]
    written = [path.stat().st_mtime_ns for path in paths]
    before = [path.read_bytes() for path in paths]

    # The same again, an hour later: nothing is worked out and no day is rewritten.
    later = NOW + timedelta(hours=1)
    again = habitat_hours.publish_into(tmp_path, inputs, tide, sea(hours, 19.4), hours, later)
    assert tide.asked == asked
    assert [path.stat().st_mtime_ns for path in paths] == written
    assert again["generated_at"] == publish.iso_second(later)
    assert again["days"][0]["temperature"]["sst_c"] == 19.4  # the index has the new figure

    # The forecast turns cold: the days are made again, from the tide already in them.
    habitat_hours.publish_into(tmp_path, inputs, tide, sea(hours, 15.0), hours, later)
    assert tide.asked == asked
    after = [json.loads(path.read_text()) for path in paths]
    assert all(document["day"] is not None for document in after)
    assert [d["factors"]["tide"] for d in after] == [
        json.loads(text)["factors"]["tide"] for text in before
    ]


def test_a_day_file_that_cannot_be_read_is_made_again(tmp_path, inputs):
    hours = window(1)
    index = habitat_hours.publish_into(tmp_path, inputs, Tide(), sea(hours, 19.0), hours, NOW)
    path = tmp_path / index["days"][0]["file"]
    good = path.read_text()
    for broken in ("not json", "[]", json.dumps(json.loads(good) | {"factors": {}})):
        path.write_text(broken)
        habitat_hours.publish_into(tmp_path, inputs, Tide(), sea(hours, 19.0), hours, NOW)
        assert json.loads(path.read_text()) == json.loads(good)


def test_inputs_tied_to_another_tide_model_are_refused_and_nothing_is_written(tmp_path, inputs):
    hours = window(1)
    with pytest.raises(ValueError, match="run scripts/build_habitat.py"):
        habitat_hours.publish_into(
            tmp_path, inputs, Tide(version="0ddba11e"), sea(hours, 19.0), hours, NOW
        )
    assert list(tmp_path.iterdir()) == []


def test_days_that_have_gone_are_dropped_but_yesterdays_is_kept(tmp_path, inputs):
    version = inputs.meta["version"]
    names = {
        "old": f"habitat_snapper_2026-09-10_{version}.json",
        "yesterday": f"habitat_snapper_2026-09-14_{version}.json",
        "other": "habitat_snapper_notes.json",
        "currents": "currents_2026-09-10_abcd0123.json",
    }
    for name in names.values():
        (tmp_path / name).write_text("{}")
    hours = window(1)
    habitat_hours.publish_into(tmp_path, inputs, Tide(), sea(hours, 19.0), hours, NOW)
    left = {path.name for path in tmp_path.iterdir()}
    assert names["old"] not in left
    assert {names["yesterday"], names["other"], names["currents"]} <= left


def test_inputs_that_do_not_match_their_description_are_refused(inputs):
    body = b"".join(column.tobytes() for column in inputs.columns.values())  # the columns, in order
    assert habitat_hours.Inputs(inputs.species, inputs.meta, body).meta == inputs.meta
    for wrong in (body[:-1], body + b"\x00"):
        with pytest.raises(ValueError):
            habitat_hours.Inputs(inputs.species, inputs.meta, wrong)
    with pytest.raises(ValueError):
        habitat_hours.Inputs(inputs.species, inputs.meta | {"schema": 2}, body)


# --- What is committed ----------------------------------------------------------------------


def test_the_committed_inputs_make_an_hour_of_the_real_bay():
    inputs = habitat_hours.Inputs.load()
    constants = currents.Constants()
    assert inputs.meta["tide_version"] == constants.meta["version"]
    hour = [datetime(2026, 12, 5, 0, 0, tzinfo=UTC)]
    tide = habitat_hours.Tide(inputs, constants).factors(hour)
    points = len(inputs.columns["points"])
    assert len(tide) == points > 1000
    assert min(tide) >= habitat.stored(0.3) and max(tide) == FULL
    body = habitat_hours.build_day(inputs, "summer", 1, tide, 0.0)
    index = base64.b64decode(body["index"])
    columns = inputs.columns
    tidal = [r for r in range(len(columns["cell"])) if columns["tide_weight"][r]]
    assert len(index) == len(tidal) > 10_000
    season = columns["index_summer"]
    # Nothing is raised, and somewhere at this hour the tide is slack enough to lower.
    assert all(code <= season[r] for code, r in zip(index, tidal, strict=True))
    assert any(code < season[r] for code, r in zip(index, tidal, strict=True))
    assert body["day"] is None
