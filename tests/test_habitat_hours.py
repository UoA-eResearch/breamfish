"""The habitat index by the hour: on a made-up bay with a made-up tide, then the real inputs.

The bay is 12 cells square and all sea, sand, far from reef. It deepens eastwards by 3 m
a cell. The tide model has two points where the tide runs hard: one in 6 m of water and
one in 30 m. The made-up tide runs due east at a share of its usual peak that is set hour
by hour. The made-up wind has two cells, one nearest each of the tide's points.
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
# Where the tide model's two points are, and the wind's two cells: the first cell is the
# nearer to the shallow point and the second to the deep one.
TIDE_LATS, TIDE_LONS = [-35.85], [174.50, 174.70]
WIND_CELLS = ([-35.84, 174.52], [-35.86, 174.69])
EASTERLY, WESTERLY, NORTHERLY = 90, 270, 0  # where a wind blows from


def at(row, col):
    return row * N + col


class Tide:
    """Constants whose current at every point is a set share of its usual peak, by hour."""

    def __init__(self, shares=None, version="feedf00d"):
        self.meta = {"version": version, "lats": TIDE_LATS, "lons": TIDE_LONS}
        self.mask = bytes([0b11000000])  # both places of the grid are wet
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


class Turning(Tide):
    """A tide that runs east at its usual peak until a moment and west from then on."""

    def __init__(self, turn):
        super().__init__()
        self.turn = turn

    def weights(self, t):
        self.asked += 1
        return [1.0 if t < self.turn else -1.0]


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


def wind(hours, kn, bearing, second=None):
    """A wind field with the same wind every hour: kn from bearing at both cells, or at
    the first alone when `second` gives the other cell its own (kn, bearing)."""
    winds = [(kn, bearing), second or (kn, bearing)]
    return {
        "points": [
            {
                "cell": list(cell),
                habitat_hours._WIND_KN: dict.fromkeys(hours, speed),
                habitat_hours._WIND_FROM: dict.fromkeys(hours, blowing_from),
            }
            for cell, (speed, blowing_from) in zip(WIND_CELLS, winds, strict=True)
        ]
    }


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
        blown = document["factors"]["wind_tide"]["values"]
        self.wind = base64.b64decode(blown) if blown else None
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

    def wind_at(self, hour, cell):
        if self.wind is None:  # 1 everywhere
            return FULL
        return self.wind[hour * self.points + self.point[cell] - 1]

    def cold_at(self, cell):
        return self.cold[self.cold_cells.index(cell)] if cell in self.cold_cells else FULL


def publish_day(tmp_path, inputs, tide, marine, hours=None, field=None):
    hours = hours or window()
    index = habitat_hours.publish_into(tmp_path, inputs, tide, marine, hours, NOW, field)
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


def test_an_hour_has_a_wind_only_when_every_cell_in_use_has_one_that_could_be_weather(inputs):
    hours = window(1)

    def at(field, t=hours[0]):
        return habitat_hours.Wind(inputs, Tide(), field).at(t)

    assert at(wind(hours, 14.0, 80, second=(6.5, 250))) == {0: (14.0, 80), 1: (6.5, 250)}
    assert at(wind(hours, 14.0, 80), hours[0] - timedelta(hours=1)) is None
    limit = config.HABITAT_HOURS["wind_max_kn"]
    for speed, bearing in ((limit + 1, 80), (-1, 80), (14.0, 361), (14.0, -5), (None, 80)):
        assert at(wind(hours, 14.0, 80, second=(speed, bearing))) is None
    assert at(wind(hours, limit, 360)) is not None


def test_a_days_wind_is_missing_or_light_or_marked_with_what_it_was_made_from(inputs):
    day = window(1)

    def of(field):
        return habitat_hours.Wind(inputs, Tide(), field).of(day)

    none = {"state": "missing", "hours": 0, "made_from": None}
    assert none == habitat_hours.NO_WIND
    assert of(wind(day, 400, 90)) == none
    # Under half the day's hours is not a day's wind; half is.
    assert of(wind(day[:11], 15, 90)) == none | {"hours": 11}
    assert of(wind(day[:12], 15, 90))["state"] == "ok"
    # A wind that never reaches the speed where it starts to count needs no working out.
    starts = inputs.wind.spec["wind"]["points"][0][0]
    assert of(wind(day, starts, 90)) == {"state": "light", "hours": 24, "made_from": None}
    # One cell over that speed at one hour, and it does. The mark follows the wind.
    one = wind(day, starts, 90)
    one["points"][1][habitat_hours._WIND_KN][day[7]] = starts + 0.5
    found = of(one)
    assert found["state"] == "ok" and found["hours"] == 24 and found == of(one)
    one["points"][1][habitat_hours._WIND_FROM][day[7]] = 100
    assert of(one)["made_from"] != found["made_from"]


def test_a_wind_cell_no_point_takes_neither_counts_nor_gets_in_the_way(tmp_path, inputs):
    day = window(1)
    far = [-35.2, 173.9]  # well inland of the made-up bay

    def with_far(field, speed, bearing):
        return {
            "points": field["points"]
            + [
                {
                    "cell": far,
                    habitat_hours._WIND_KN: dict.fromkeys(day, speed),
                    habitat_hours._WIND_FROM: dict.fromkeys(day, bearing),
                }
            ]
        }

    calm = wind(day, 5, 90)
    winds = habitat_hours.Wind(inputs, Tide(), with_far(calm, 30, 90))
    assert winds.used == [0, 1] and winds.cell == [0, 1]
    # A gale over the far cell is not a wind over the bay, and its changes change nothing.
    assert winds.of(day) == {"state": "light", "hours": 24, "made_from": None}
    blowing = wind(day, 15, 90)
    marks = {
        habitat_hours.Wind(inputs, Tide(), with_far(blowing, speed, 90)).of(day)["made_from"]
        for speed in (3, 30, None, 900)
    }
    assert len(marks) == 1 and None not in marks
    # A far cell with nothing in it does not cost the bay its hours.
    index, document = publish_day(
        tmp_path, inputs, Tide(), sea(day, 19.0), day, with_far(blowing, None, None)
    )
    assert index["days"][0]["wind"]["state"] == "ok" and index["wind"]["cells"] == 2
    assert document.wind_at(0, at(*SHALLOW)) == habitat.stored(0.5)


def test_the_tide_models_points_are_placed_from_its_grid_and_its_wet_mask():
    class Model:
        meta = {"lats": [-35.8, -35.9], "lons": [174.4, 174.5, 174.6]}
        mask = bytes([0b10110000])

    assert habitat_hours.positions(Model) == [(-35.8, 174.4), (-35.8, 174.6), (-35.9, 174.4)]
    assert habitat_hours.positions(Tide()) == [(-35.85, 174.50), (-35.85, 174.70)]


def test_the_nearest_wind_cell_is_the_nearest_on_the_ground():
    # Half a degree of latitude is further than 0.6 of a degree of longitude this far south.
    cells = [[-36.5, 174.0], [-36.0, 174.6]]
    assert habitat_hours.nearest_cell(cells, -36.0, 174.0) == 1
    assert habitat_hours.nearest_cell(cells, -36.4, 174.1) == 0
    assert [
        habitat_hours.nearest_cell(list(WIND_CELLS), *place)
        for place in ((-35.85, 174.5), (-35.85, 174.7))
    ] == [0, 1]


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


# --- The wind against the tide --------------------------------------------------------------


def test_a_wind_against_a_running_tide_lowers_a_tidal_cell_by_the_formula(tmp_path, inputs):
    hours = window(1)
    shares = {hours[3]: 0.0, hours[4]: 0.375}
    # The made-up tide runs east, so an easterly is dead against it.
    index, day = publish_day(
        tmp_path, inputs, Tide(shares), sea(hours, 19.0), hours, wind(hours, 15, EASTERLY)
    )
    said = day.document["factors"]["wind_tide"]
    assert said["by"] == "point" and said["state"] == "ok" and said["hours"] == 24
    assert len(said["made_from"]) == 8
    assert index["days"][0]["wind"] == {key: said[key] for key in ("state", "hours", "made_from")}
    assert index["wind"]["max_kn"] == config.HABITAT_HOURS["wind_max_kn"]
    assert index["wind"]["cells"] == 2
    assert len(day.wind) == len(day.tide) == 24 * 2

    cell = at(*SHALLOW)
    factor = inputs.species.factor("wind_tide")
    for hour, share in ((2, 1.0), (3, 0.0), (4, 0.375)):
        expected = habitat.stored(habitat.wind_against(factor, 15, 0, share))
        assert day.wind_at(hour, cell) == expected
        assert day.index_at(hour, cell) == habitat_hours.index_code(
            day.season[cell], 3.0, [(day.tide_at(hour, cell), 1.0), (expected, 1.0)]
        )
    # Running: the lowest value. Slack: no wind is against it, and the tide alone lowers
    # the cell. Between: part of each.
    assert day.wind_at(2, cell) == habitat.stored(0.5)
    assert day.wind_at(3, cell) == FULL and day.index_at(3, cell) < day.season[cell]
    assert day.wind_at(4, cell) == habitat.stored(0.75)
    assert day.index_at(2, cell) == habitat.stored(
        habitat.hourly_index(habitat.unstored(day.season[cell]), 3.0, [(0.5, 1.0)])
    )
    # A cell four hundred metres off has no tide point within reach: no wind against it.
    away = at(SHALLOW[0] - 4, SHALLOW[1])
    assert away not in day.tidal and day.index_at(2, away) == day.season[away]


def test_a_wind_with_the_tide_or_across_it_or_a_light_one_changes_nothing(tmp_path, inputs):
    hours = window(1)
    winds = (
        (15, WESTERLY, "ok"),
        (15, NORTHERLY, "ok"),
        (40, 180, "ok"),
        (9.9, EASTERLY, "light"),
        (0, EASTERLY, "light"),
    )
    for kn, bearing, state in winds:
        index, day = publish_day(
            tmp_path, inputs, Tide(), sea(hours, 19.0), hours, wind(hours, kn, bearing)
        )
        said = day.document["factors"]["wind_tide"]
        assert said["state"] == index["days"][0]["wind"]["state"] == state
        assert said["values"] is None and said["hours"] == 24
        assert (said["made_from"] is None) == (state == "light")
        assert day.document["factors"]["tide"]["values"]  # the tide is still there
        for hour in range(24):
            assert all(day.index_at(hour, cell) == day.season[cell] for cell in day.tidal)


def test_a_wind_partly_against_the_tide_counts_in_part(tmp_path, inputs):
    hours = window(1)
    factor = inputs.species.factor("wind_tide")
    cell = at(*SHALLOW)
    # 11 knots is half way up the wind's curve; a wind from 15 degrees is 75 off dead
    # against water going east, half way down the angle's.
    for kn, bearing, value in (
        (11, EASTERLY, 0.75),
        (15, 15, 0.75),
        (15, 150, 0.5),
        (11, 165, 0.875),
    ):
        _, day = publish_day(
            tmp_path, inputs, Tide(), sea(hours, 19.0), hours, wind(hours, kn, bearing)
        )
        off = habitat.off_against(bearing, 90)
        assert habitat.wind_against(factor, kn, off, 1.0) == pytest.approx(value)
        assert day.wind_at(0, cell) == habitat.stored(value)
        assert day.index_at(0, cell) < day.season[cell]


def test_the_hour_that_holds_the_turn_of_the_tide_has_no_wind_against_it(tmp_path, inputs):
    hours = window(1)
    _, day = publish_day(
        tmp_path, inputs, Turning(hours[6]), sea(hours, 19.0), hours, wind(hours, 15, EASTERLY)
    )
    cell = at(*SHALLOW)
    # Before the turn the water goes east, into the easterly. In the hour of the turn it
    # goes one way and then the other and gets nowhere. After it, the wind is behind it.
    assert day.wind_at(5, cell) == habitat.stored(0.5)
    assert day.wind_at(6, cell) == FULL
    assert day.wind_at(7, cell) == FULL
    # The same tide under a westerly: against it only after the turn.
    _, day = publish_day(
        tmp_path, inputs, Turning(hours[6]), sea(hours, 19.0), hours, wind(hours, 15, WESTERLY)
    )
    assert [day.wind_at(hour, cell) for hour in (5, 6, 7)] == [FULL, FULL, habitat.stored(0.5)]


def test_each_point_of_the_tide_takes_the_wind_of_the_cell_nearest_it(tmp_path, inputs):
    hours = window(1)
    # An easterly over the shallow point and a westerly over the deep one.
    field = wind(hours, 15, EASTERLY, second=(15, WESTERLY))
    _, day = publish_day(tmp_path, inputs, Tide(), sea(hours, 19.0), hours, field)
    shallow, deep = at(*SHALLOW), at(*DEEP)
    assert day.wind_at(0, shallow) == habitat.stored(0.5)
    assert day.wind_at(0, deep) == FULL
    assert day.index_at(0, shallow) < day.season[shallow]
    assert day.index_at(0, deep) == day.season[deep]
    # A light wind over one cell does not stop the other's counting.
    field = wind(hours, 3, EASTERLY, second=(15, EASTERLY))
    _, day = publish_day(tmp_path, inputs, Tide(), sea(hours, 19.0), hours, field)
    assert day.wind_at(0, shallow) == FULL and day.wind_at(0, deep) == habitat.stored(0.5)


def test_with_no_wind_its_factor_is_left_at_one_and_the_file_says_so(tmp_path, inputs):
    hours = window(1)
    one_short = wind(hours, 15, EASTERLY)
    one_short["points"][1][habitat_hours._WIND_FROM] = {}
    fields = (
        (None, 0),
        (wind(hours[:11], 15, EASTERLY), 11),  # under half the day
        (wind(hours, 400, EASTERLY), 0),  # not weather
        (one_short, 0),  # a cell with no direction
    )
    for field, held in fields:
        index, day = publish_day(
            tmp_path, inputs, Tide({hours[3]: 0.0}), sea(hours, 19.0), hours, field
        )
        nothing = {"state": "missing", "hours": held, "made_from": None}
        assert index["days"][0]["wind"] == nothing
        assert day.document["factors"]["wind_tide"] == {"by": "point", "values": None} | nothing
        # The tide still counts, and nothing else is lowered.
        cell = at(*SHALLOW)
        assert day.index_at(3, cell) < day.season[cell]
        assert day.index_at(4, cell) == day.season[cell]


def test_an_hour_with_no_wind_is_left_at_one_in_a_day_that_has_one(tmp_path, inputs):
    hours = window(1)
    index, day = publish_day(
        tmp_path, inputs, Tide(), sea(hours, 19.0), hours, wind(hours[:12], 15, EASTERLY)
    )
    assert index["days"][0]["wind"]["state"] == "ok"
    assert index["days"][0]["wind"]["hours"] == 12
    cell = at(*SHALLOW)
    assert day.wind_at(11, cell) == habitat.stored(0.5) and day.wind_at(12, cell) == FULL


def test_wind_slack_and_cold_together_lower_a_cell_by_all_three(tmp_path, inputs):
    hours = window(1)
    _, day = publish_day(
        tmp_path,
        inputs,
        Tide({hours[3]: 0.375}),
        sea(hours, 15.0),
        hours,
        wind(hours, 15, EASTERLY),
    )
    cell = at(*SHALLOW)
    parts = [(day.tide_at(3, cell), 1.0), (day.wind_at(3, cell), 1.0), (day.cold_at(cell), 1.0)]
    assert all(code < FULL for code, _ in parts)
    assert day.index_at(3, cell) == habitat_hours.index_code(day.season[cell], 3.0, parts)
    # A cell the tide does not reach is lowered by the cold alone, wind or no wind.
    away = at(1, 4)
    assert day.index_at(3, away) == habitat_hours.index_code(
        day.season[away], 3.0, [(day.cold_at(away), 1.0)]
    )


def test_wind_factors_that_do_not_match_the_days_hours_are_refused(inputs):
    tide = bytes([FULL]) * 2
    assert habitat_hours.build_day(inputs, "spring", 1, tide, None, bytes([FULL]) * 2)
    with pytest.raises(ValueError, match="wind"):
        habitat_hours.build_day(inputs, "spring", 1, tide, None, bytes([FULL]) * 3)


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


def test_a_day_is_made_again_when_its_wind_changes_and_the_tide_only_when_it_blows(
    tmp_path, inputs
):
    hours = window(1)
    tide = Tide()
    marine = sea(hours, 19.0)
    once = 24 * len(config.TIDE_RUN["near_minutes"])

    def run(field):
        index = habitat_hours.publish_into(tmp_path, inputs, tide, marine, hours, NOW, field)
        path = tmp_path / index["days"][0]["file"]
        return path.stat().st_mtime_ns, json.loads(path.read_text())["factors"]

    written, first = run(wind(hours, 5, EASTERLY))
    assert tide.asked == once and first["wind_tide"]["state"] == "light"
    # Another light wind: nothing is worked out and the day is not rewritten.
    assert run(wind(hours, 8, 200))[0] == written and tide.asked == once
    # It blows. Which way the tide is going is not kept, so the day is worked out afresh.
    _, blowing = run(wind(hours, 15, EASTERLY))
    assert tide.asked == 2 * once
    assert blowing["wind_tide"]["state"] == "ok" and blowing["wind_tide"]["values"]
    assert blowing["tide"] == first["tide"]
    # The same wind an hour later: nothing.
    written = run(wind(hours, 15, EASTERLY))[0]
    assert run(wind(hours, 15, EASTERLY))[0] == written and tide.asked == 2 * once
    # The forecast wind moves: again.
    _, moved = run(wind(hours, 15, 20))
    assert tide.asked == 3 * once
    assert moved["wind_tide"]["made_from"] != blowing["wind_tide"]["made_from"]
    assert moved["wind_tide"]["values"] != blowing["wind_tide"]["values"]
    # It drops, and then the forecast is lost: made again from the tide already in the file.
    _, dropped = run(wind(hours, 5, EASTERLY))
    assert dropped["wind_tide"] == first["wind_tide"] and dropped["tide"] == first["tide"]
    _, lost = run(None)
    assert lost["wind_tide"]["state"] == "missing" and lost["wind_tide"]["values"] is None
    assert tide.asked == 3 * once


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


def test_the_committed_inputs_take_a_wind_against_the_real_tide():
    inputs = habitat_hours.Inputs.load()
    constants = currents.Constants()
    assert len(habitat_hours.positions(constants)) == len(constants.usual_peak)
    lattice = config.WIND_LATTICE
    cells = [
        [lattice["north"] - row * lattice["dlat"], lattice["west"] + col * lattice["dlon"]]
        for row in range(lattice["nrows"])
        for col in range(lattice["ncols"])
    ]
    hour = [datetime(2026, 12, 5, 0, 0, tzinfo=UTC)]
    field = {
        "points": [
            {
                "cell": cell,
                habitat_hours._WIND_KN: {hour[0]: 20.0},
                habitat_hours._WIND_FROM: {hour[0]: 45.0},
            }
            for cell in cells
        ]
    }
    winds = habitat_hours.Wind(inputs, constants, field)
    points = inputs.columns["points"]
    assert len(winds.cell) == len(points)
    # Every point the forecast uses lies inside the wind's lattice: its cell is beside it.
    where = habitat_hours.positions(constants)
    for point, cell in zip(points, winds.cell, strict=True):
        assert abs(where[point][0] - cells[cell][0]) <= lattice["dlat"] / 2 + 1e-9
        assert abs(where[point][1] - cells[cell][1]) <= lattice["dlon"] / 2 + 1e-9
    assert len(set(winds.cell)) > 4  # and the bay is several cells across

    tide, flows = habitat_hours.Tide(inputs, constants).day(hour)
    blown = winds.factors(hour, flows)
    assert len(blown) == len(points)
    assert min(blown) == habitat.stored(inputs.wind.spec["lowest"]) and max(blown) == FULL
    # A point is lowered only where its net flow is within the angle and running.
    east, north = flows[0]
    for p in range(0, len(points), 97):
        going = habitat_hours.degrees(habitat_hours.atan2(east[p], north[p])) % 360
        share = habitat_hours.hypot(east[p], north[p]) / winds.peak[p]
        value = habitat.wind_against(inputs.wind, 20.0, habitat.off_against(45.0, going), share)
        assert blown[p] == habitat.stored(value)
    plain = base64.b64decode(habitat_hours.build_day(inputs, "summer", 1, tide, 0.0)["index"])
    windy = base64.b64decode(
        habitat_hours.build_day(inputs, "summer", 1, tide, 0.0, blown)["index"]
    )
    # The wind against the tide only lowers, and at this hour it lowers somewhere.
    assert all(a <= b for a, b in zip(windy, plain, strict=True))
    assert any(a < b for a, b in zip(windy, plain, strict=True))
