"""The pure parts of the PlanetScope boat-count trial (scripts/planet_boats.py)."""

import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import planet_boats as pb  # noqa: E402
from breamfish import tides  # noqa: E402


def candidate(**changes) -> dict:
    """A plain white boat at rest, 250 m off the shore."""
    base = {
        "px": 60,
        "core_px": 20,
        "peak": 0.06,
        "white": 1.6,
        "shore_m": 250.0,
        "length_m": 25.0,
        "width_m": 21.0,
        "shift_m": 0.4,
    }
    return {**base, **changes}


def test_judge_keeps_a_plain_boat():
    assert pb.judge(candidate()) == (True, "")


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"px": 2}, "small"),
        ({"shore_m": 12.0}, "shore"),
        ({"white": 0.4}, "ground"),
        ({"peak": 0.025, "white": 1.1, "core_px": 200}, "glint"),
    ],
)
def test_judge_drops_what_is_not_a_boat(changes, why):
    assert pb.judge(candidate(**changes)) == (False, why)


def test_judge_keeps_a_dim_boat_with_a_small_bright_middle():
    # Dim and not very white, as glint is, but a point: a small boat on a mooring.
    assert pb.judge(candidate(peak=0.03, white=1.2, core_px=20))[0]


def test_moving_by_wake_and_by_shift():
    assert pb.moving(candidate()) == "rest"
    assert pb.moving(candidate(length_m=150.0, width_m=30.0)) == "under way"
    assert pb.moving(candidate(shift_m=6.0)) == "under way"
    # Long but as wide: a big boat at rest, not a wake.
    assert pb.moving(candidate(length_m=45.0, width_m=30.0)) == "rest"


def test_shape_of_a_pixel_a_line_and_a_slanted_line():
    assert pb.shape([5.0], [5.0]) == (3.0, 3.0)
    assert pb.shape([0.0] * 10, [float(c) for c in range(10)]) == (30.0, 3.0)
    length, width = pb.shape([float(i) for i in range(10)], [float(i) for i in range(10)])
    assert length == pytest.approx(30 * 2**0.5, rel=0.02)
    assert width < 3.5


def test_band_shift_of_a_still_and_a_moving_spot():
    still = [(10.0, 20.0)] * 8
    lifts = [0.05] * 8
    assert pb.band_shift(still, lifts) == 0.0
    # Half a pixel along the row for each band in the order they are taken.
    moving = [None] * 8
    for step, band in enumerate(pb.TIME_ORDER):
        moving[band] = (10.0, 20.0 + 0.5 * step)
    assert pb.band_shift(moving, lifts) == pytest.approx(3.5)


def test_band_shift_needs_five_bands_that_show_the_spot():
    moving = [None] * 8
    for step, band in enumerate(pb.TIME_ORDER):
        moving[band] = (10.0, 20.0 + 0.5 * step)
    faint = [0.05, 0.05, 0.05, 0.05, 0.001, 0.001, 0.001, 0.001]
    assert pb.band_shift(moving, faint) == 0.0


def test_one_band_out_of_place_does_not_make_a_spot_move():
    centres = [(10.0, 20.0)] * 8
    centres[3] = (10.0, 21.0)
    assert pb.band_shift(centres, [0.05] * 8) * pb.PX_M < pb.SHIFT_M


def test_groups_chain_points_that_are_close():
    points = [(0.0, 0.0), (100.0, 0.0), (200.0, 0.0), (1000.0, 0.0)]
    assert pb.groups(points, 150.0) == [0, 0, 0, 1]


def test_mooring_fields_need_a_crowd():
    row = [(i * 100.0, 0.0) for i in range(pb.MOORING_COUNT)]
    pair = [(5000.0, 0.0), (5100.0, 0.0)]
    assert pb.mooring_fields(row + pair) == [True] * pb.MOORING_COUNT + [False, False]


def test_in_ring():
    ring = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0], [0.0, 0.0]]
    assert pb.in_ring(0.5, 0.5, ring)
    assert not pb.in_ring(1.5, 0.5, ring)


def test_against_squares_sorts_boats_by_the_square_they_fall_in():
    def square(west, fixed, boats, seen=100):
        ring = [[west, 0.0], [west + 1, 0.0], [west + 1, 1.0], [west, 1.0], [west, 0.0]]
        props = {"fixed": fixed}
        for group in ("all", "weekend", "weekday"):
            props[f"{group}_boats"] = boats
            props[f"{group}_seen"] = seen
        return {"geometry": {"coordinates": [ring]}, "properties": props}

    squares = [square(0, True, 50), square(1, False, 10), square(2, False, 0), square(9, False, 99)]
    boats = [
        {"lon": 0.5, "lat": 0.5, "state": "rest"},
        {"lon": 1.5, "lat": 0.5, "state": "under way"},
        {"lon": 2.5, "lat": 0.5, "state": "under way"},
        {"lon": 5.5, "lat": 0.5, "state": "rest"},
    ]
    result = pb.against_squares(boats, squares, (0.0, 0.0, 4.0, 1.0))
    assert result["squares"] == 3  # the square at 9 is outside the box
    assert result["fixed_squares"] == 1
    assert result["boats"]["fixed"] == {"rest": 1, "under way": 0}
    assert result["boats"]["counted"] == {"rest": 0, "under way": 2}
    assert result["boats"]["counted, none seen by Sentinel-2"] == {"rest": 0, "under way": 1}
    assert result["boats"]["no square"] == {"rest": 1, "under way": 0}
    # The fixed square's boats are not in what Sentinel-2 counts on a pass.
    assert result["sentinel2_boats_per_pass_in_counted_squares"]["all"] == 0.1


def test_tide_stage_between_a_low_and_a_high():
    events = tides.label_high_low(
        [
            {"t": datetime(2026, 1, 10, 13, 0, tzinfo=UTC), "h": 2.6},
            {"t": datetime(2026, 1, 10, 19, 0, tzinfo=UTC), "h": 0.8},
            {"t": datetime(2026, 1, 11, 1, 0, tzinfo=UTC), "h": 2.4},
            {"t": datetime(2026, 1, 11, 7, 0, tzinfo=UTC), "h": 0.9},
        ]
    )
    stage = pb.tide_stage(events, datetime(2026, 1, 10, 22, 0, tzinfo=UTC))
    assert stage["state"] == "rising"
    assert stage["height_m"] == 1.6  # half way up the half cosine
    assert stage["hours_since_turn"] == 3.0
    assert stage["hours_from_high"] == -3.0
    assert stage["range_m"] == 1.6
    falling = pb.tide_stage(events, datetime(2026, 1, 11, 2, 0, tzinfo=UTC))
    assert falling["state"] == "falling"
    assert falling["hours_from_high"] == 1.0
    with pytest.raises(ValueError, match="does not cover"):
        pb.tide_stage(events, datetime(2026, 1, 12, 0, 0, tzinfo=UTC))


def picture(seed: int = 0):
    """Eight bands of dark, slightly rough water with land down the left side."""
    rng = np.random.default_rng(seed)
    bands = 0.02 + rng.normal(0, 0.002, (8, 200, 200)).astype(np.float32)
    bands[:, :, :40] = 0.3
    return bands, np.ones((200, 200), bool)


def add_boat(bands, row, col, lift=0.08, visible=1.6):
    for band in range(8):
        scale = 1.0 if band >= 6 else visible
        bands[band, row - 1 : row + 2, col - 1 : col + 2] += lift * scale


def test_find_spots_finds_a_boat_on_open_water_and_nothing_else():
    bands, valid = picture()
    add_boat(bands, 100, 120)
    spots, about = pb.find_spots(bands, valid)
    assert len(spots) == 1
    spot = spots[0]
    assert (round(spot["row"]), round(spot["col"])) == (100, 120)
    assert spot["px"] == 9
    assert spot["white"] == pytest.approx(1.6, abs=0.15)
    assert spot["shore_m"] == pytest.approx(80 * pb.PX_M, abs=6)
    assert spot["shift_m"] < pb.SHIFT_M
    assert about["open_water_km2"] > 0
    assert pb.judge(spot) == (True, "")
    assert pb.moving(spot) == "rest"


def test_find_spots_ignores_a_spot_at_the_shore_and_empty_water():
    bands, valid = picture(1)
    assert pb.find_spots(bands, valid)[0] == []
    add_boat(bands, 100, 44)  # 12 m from the land
    assert pb.find_spots(bands, valid)[0] == []


def test_find_spots_sees_a_spot_strung_out_between_bands_as_moving():
    bands, valid = picture(2)
    for step, band in enumerate(pb.TIME_ORDER):
        bands[band, 99:102, 118 + step : 121 + step] += 0.1
    spots, _ = pb.find_spots(bands, valid)
    assert len(spots) == 1
    # Under-read (21 m in truth): only pixels beside the near-infrared spot are used.
    assert 12 < spots[0]["shift_m"] < 22
    assert pb.moving(spots[0]) == "under way"


def test_a_rock_with_plants_is_ground():
    bands, valid = picture(3)
    bands[6:, 99:103, 119:123] += 0.2  # bright in red edge and near-infrared only
    bands[:6, 99:103, 119:123] += 0.02
    spots, _ = pb.find_spots(bands, valid)
    assert len(spots) == 1
    assert pb.judge(spots[0]) == (False, "ground")
