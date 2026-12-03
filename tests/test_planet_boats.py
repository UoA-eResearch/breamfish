"""The pure parts of the PlanetScope boat-count trial (scripts/planet_boats.py)."""

import json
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
        # Glint need not be dim: the patches of 6 November 2025 were not.
        ({"peak": 0.09, "white": 1.1, "core_px": 200}, "glint"),
        ({"shore_m": 50.0, "length_m": 60.0, "width_m": 15.0}, "surf"),
        ({"shore_m": 50.0, "shift_m": 5.0}, "surf"),
    ],
)
def test_judge_drops_what_is_not_a_boat(changes, why):
    assert pb.judge(candidate(**changes)) == (False, why)


def test_judge_keeps_a_small_still_boat_close_in_and_a_wake_further_out():
    assert pb.judge(candidate(shore_m=50.0))[0]
    assert pb.judge(candidate(shore_m=pb.SURF_M + 5.0, length_m=60.0, shift_m=5.0))[0]


def test_rough_water_is_where_many_glints_lie_within_reach():
    near = [(100.0 * i, 0.0) for i in range(pb.ROUGH_COUNT)]  # all within 2 km of each end
    places = [(950.0, 0.0), (950.0, 2000.0), (-pb.ROUGH_M, 0.0)]
    # The first has every glint within reach, the second none, the third just one.
    assert pb.rough(places, near) == [True, False, False]
    assert pb.rough(places, near[1:]) == [False, False, False]
    assert pb.rough([], near) == []


def test_fixed_is_where_other_days_dropped_ground_twice_or_more():
    rock, glint_once, mooring = (0.0, 0.0), (500.0, 0.0), (900.0, 0.0)
    days = [
        [(10.0, 5.0)],  # the rock, bare
        [(-8.0, 12.0), (505.0, 0.0)],  # the rock again, and a patch of glint
        [(0.0, pb.FIXED_M + 1.0)],  # something just out of reach of the rock
        [],
    ]
    assert pb.fixed([rock, glint_once, mooring], days) == [True, False, False]
    assert pb.fixed([rock], days[:1]) == [False]
    # Two spots near it on one day are still one day.
    assert pb.fixed([rock], [[(1.0, 0.0), (2.0, 0.0)]]) == [False]
    assert pb.fixed([rock], []) == [False]


def test_finish_drops_white_water_on_a_rock_that_other_days_saw_bare(tmp_path):
    def day(name, candidates):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "candidates.json").write_text(json.dumps({"candidates": candidates}))
        return folder

    def at(x, y, **changes):
        return {**candidate(**changes), "x": x, "y": y}

    def judged(*candidates):
        pb.finish(list(candidates))
        return list(candidates)

    # Two days saw the rock bare; a third had a boat there and a red boat elsewhere.
    bare = [day(f"bare{i}", judged(at(3.0 * i, 0.0, white=0.4))) for i in range(2)]
    busy = day("busy", judged(at(0.0, 0.0), at(400.0, 0.0, white=0.4)))
    today = tmp_path / "today"
    awash, boat, by_red_boat = at(5.0, 5.0), at(200.0, 0.0), at(410.0, 0.0)
    day("today", [awash, boat, by_red_boat])
    grounds = pb.other_grounds(today, [*bare, busy, today])
    assert [len(g) for g in grounds] == [1, 1, 1]  # today itself is left out
    pb.finish([awash, boat, by_red_boat], grounds)
    assert (awash["boat"], awash["why_not"], awash["state"]) == (False, "fixed", None)
    assert boat["boat"]
    assert by_red_boat["boat"]  # ground there on one day only
    # Without the other days the check is not made.
    pb.finish([awash, boat, by_red_boat])
    assert awash["boat"]


def test_finish_drops_a_boat_in_rough_water_and_keeps_one_in_a_mooring_field():
    def at(x, y, **changes):
        return {**candidate(**changes), "x": x, "y": y}

    # Glint offshore counts towards rough water; rock at the shore does not.
    glints = [at(20.0 * i, 0.0, white=0.5, shore_m=900.0) for i in range(pb.ROUGH_COUNT)]
    rocks = [at(20.0 * i, 50_000.0, white=0.5, shore_m=40.0) for i in range(pb.ROUGH_COUNT)]
    in_glint, by_rocks = at(200.0, 300.0), at(200.0, 50_300.0)
    moored = [at(90_000.0 + 40.0 * i, 0.0) for i in range(pb.MOORING_COUNT)]
    everything = [*glints, *rocks, in_glint, by_rocks, *moored]
    pb.finish(everything)
    assert (in_glint["boat"], in_glint["why_not"], in_glint["state"]) == (False, "rough", None)
    assert (by_rocks["boat"], by_rocks["state"]) == (True, "rest")
    assert all(c["boat"] and c["mooring_field"] for c in moored)
    assert not by_rocks["mooring_field"]
    # Judging again gives the same answer: nothing is left over from the first time.
    pb.finish(everything)
    assert in_glint["why_not"] == "rough"
    assert "mooring_field" not in in_glint


def test_judge_keeps_a_dim_boat_with_a_small_bright_middle():
    # Dim and not very white, as glint is, but a point: a small boat on a mooring.
    assert pb.judge(candidate(peak=0.03, white=1.2, core_px=20))[0]


def test_moving_by_wake_and_by_shift():
    assert pb.moving(candidate()) == "rest"
    assert pb.moving(candidate(length_m=150.0, width_m=30.0)) == "under way"
    assert pb.moving(candidate(shift_m=6.0)) == "under way"
    # A short wake on dark winter water: twice as long as wide is enough.
    assert pb.moving(candidate(length_m=40.0, width_m=20.0)) == "under way"
    assert pb.moving(candidate(length_m=28.0, width_m=9.0)) == "rest"
    assert pb.moving(candidate(shift_m=pb.SHIFT_M - 0.2)) == "rest"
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


def glinting(seed: int = 4):
    """The picture() with a wide patch of sun glint out on the water, as bright as land."""
    bands, valid = picture(seed)
    rng = np.random.default_rng(seed + 100)
    bands[:, 40:170, 70:190] = 0.09 + rng.normal(0, 0.004, (8, 130, 120))
    return bands, valid


def land_file(shape=(200, 200)):
    known = np.full(shape, pb.WATER, np.uint8)
    known[:, :40] = pb.LAND
    return known


def test_glint_is_land_to_one_picture_and_water_with_the_land_file():
    bands, valid = glinting()
    add_boat(bands, 100, 130)
    alone, about_alone = pb.find_spots(bands, valid)
    assert alone == []
    spots, about = pb.find_spots(bands, valid, land_file())
    assert [(round(s["row"]), round(s["col"])) for s in spots] == [(100, 130)]
    assert pb.judge(spots[0]) == (True, "")
    assert about["open_water_km2"] > about_alone["open_water_km2"]


def test_a_bank_that_dries_is_land_only_when_the_picture_shows_it():
    bands, valid = picture(5)
    known = land_file()
    known[80:120, 100:140] = pb.DRIES
    covered, _, _ = pb.water_and_shore(bands[pb.NIR], valid, known)
    assert covered[100, 120]  # high water: the bank is under it
    bands[:, 80:120, 100:140] = 0.2
    dry, open_water, far = pb.water_and_shore(bands[pb.NIR], valid, known)
    assert not dry[100, 120]
    assert far[100, 150] == pytest.approx(11 * pb.PX_M)
    assert not open_water[100, 142]  # within SHORE_M of the dry bank
    # Where the land file calls it water, a patch as bright is glint, and stays water.
    assert pb.water_and_shore(bands[pb.NIR], valid, land_file())[0][100, 120]


def test_where_the_land_file_saw_nothing_the_picture_decides():
    bands, valid = picture(6)
    known = np.full((200, 200), pb.UNSEEN, np.uint8)
    with_file = pb.water_and_shore(bands[pb.NIR], valid, known)
    without = pb.water_and_shore(bands[pb.NIR], valid)
    assert all(np.array_equal(a, b) for a, b in zip(with_file, without, strict=True))
    assert not with_file[0][100, 20]
    assert with_file[0][100, 120]


def write_picture(folder: Path, name: str, bands, west=300_000.0, north=6_000_000.0) -> None:
    """One picture of an order as Planet delivers it: the bands, its mask and its record."""
    import rasterio
    from rasterio.transform import from_origin

    folder.mkdir(parents=True, exist_ok=True)
    stored = np.round(bands / pb.REFLECTANCE).astype(np.uint16)
    about = {
        "driver": "GTiff",
        "height": stored.shape[1],
        "width": stored.shape[2],
        "crs": "EPSG:32760",
        "transform": from_origin(west, north, pb.PX_M, pb.PX_M),
    }
    path = folder / f"{name}_3B_AnalyticMS_SR_8b_clip_file_format.tif"
    with rasterio.open(path, "w", count=8, dtype="uint16", nodata=0, **about) as dst:
        dst.write(stored)
    with rasterio.open(
        folder / f"{name}_3B_udm2_clip_file_format.tif", "w", count=1, dtype="uint8", **about
    ) as dst:
        dst.write(np.ones(stored.shape[1:], np.uint8), 1)
    (folder / f"{name}_metadata.json").write_text(
        '{"properties": {"acquired": "2026-01-10T22:52:29Z"}}'
    )


def test_build_land_tells_land_from_a_drying_bank_and_from_a_day_of_glint(tmp_path):
    import rasterio

    high, _ = picture(7)
    low, _ = picture(8)
    low[:, 85:110, 105:135] = 0.2  # a bank, dry at low water: 2% of the water
    shining, _ = glinting(9)
    for name, bands in (("high", high), ("low", low), ("shining", shining)):
        write_picture(tmp_path / name, name, bands)
    about = pb.build_land(
        [tmp_path / "high", tmp_path / "low", tmp_path / "shining"], tmp_path / "land.tif"
    )
    assert [day["clean"] for day in about["days"]] == [True, True, False]
    with rasterio.open(tmp_path / "land.tif") as src:
        land = src.read(1)
    assert land[100, 20] == pb.LAND
    assert land[100, 120] == pb.DRIES
    assert land[60, 160] == pb.WATER  # in the glint of the third day, and not on the bank
    assert land[150, 120] == pb.WATER
    assert int((land == pb.DRIES).sum()) == 25 * 30


def test_scan_counts_a_boat_once_where_two_pictures_overlap(tmp_path):
    # Two pictures of one pass, the second 240 m to the east: they share 360 m.
    left, _ = picture(10)
    right = 0.02 + np.random.default_rng(11).normal(0, 0.002, (8, 200, 200)).astype(np.float32)
    add_boat(left, 100, 100)  # in the left picture alone
    add_boat(left, 60, 140)  # in both, well inside the left one
    add_boat(right, 60, 60)
    add_boat(right, 150, 150)  # in the right picture alone
    # In both, and found by both: it starts inside the part of the left picture that is
    # searched, and its middle lies just outside the part taken as covered. The right
    # picture, a moment later, has it a pixel on.
    add_boat(left, 150, 184)
    add_boat(right, 151, 105)
    order = tmp_path / "order"
    write_picture(order, "a_left", left)
    write_picture(order, "b_right", right, west=300_000.0 + 80 * pb.PX_M)
    record = pb.scan(order, tmp_path / "out", None)
    assert [scene["candidates"] for scene in record["scenes"]] == [3, 1]
    boats = sorted(
        (int((c["x"] - 300_000.0) // pb.PX_M), int((6_000_000.0 - c["y"]) // pb.PX_M))
        for c in record["candidates"]
        if c["boat"]
    )
    assert boats == [(100, 100), (140, 60), (184, 150), (230, 150)]
    assert all(
        (tmp_path / "out" / "chips" / f"{c['id']}.png").exists() for c in record["candidates"]
    )
