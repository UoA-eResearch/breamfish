"""The satellite picture: the pieces, then the whole build on a made-up pass.

No network, no key, and none of Planet's files. The made-up pass is two pictures on one
3 m grid in UTM 60S, the second beginning 330 rows before the first ends:

    north picture   land in its west third, water in the rest, and on the water a bright
                    square bank; its water is a little brighter north of a line that lies
                    70 rows above where the south picture begins (the step to level)
    south picture   the same land and water, with no step
"""

import datetime as dt
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

import build_imagery
from imagery import mosaic, tiles, tone
from seabed import tiles as archive

# A tile is a picture with no place on the earth of its own; rasterio says so each time.
pytestmark = pytest.mark.filterwarnings("ignore:Dataset has no geotransform")

ROOT = Path(__file__).resolve().parent.parent

# --- Joining ------------------------------------------------------------------------------


def flat(value: int, rows: int, cols: int, bands: int = 1) -> np.ndarray:
    return np.full((bands, rows, cols), value, dtype=np.uint16)


def test_where_two_pictures_overlap_one_fades_into_the_other():
    north = mosaic.Scene("north", 0, 0, flat(100, 60, 40))
    south = mosaic.Scene("south", 40, 0, flat(200, 60, 40))
    joined, valid = mosaic.blend([north, south], (100, 40))
    column = joined[0, :, 20]
    assert valid.all()
    assert column[:40] == pytest.approx(100) and column[60:] == pytest.approx(200)
    # Across the overlap it climbs steadily, and it starts and ends without a jump.
    assert (np.diff(column[40:60]) > 0).all()
    assert abs(column[40] - 100) < 10 and abs(column[59] - 200) < 10


def test_no_picture_is_no_picture():
    scene = mosaic.Scene("one", 10, 10, flat(100, 20, 20, bands=3))
    scene.bands[:, :5] = 0
    joined, valid = mosaic.blend([scene], (50, 50))
    assert valid.sum() == 15 * 20 and not valid[:15].any() and valid[20, 15]
    assert (joined[:, ~valid] == 0).all()


def slanted(value: int, rows: int, cols: int, slope: float) -> np.ndarray:
    """A picture whose top and bottom edges slant, as a satellite's do on a map grid."""
    bands = flat(value, rows + int(slope * cols) + 1, cols)
    for col in range(cols):
        shift = int(slope * col)
        bands[:, :shift, col] = 0
        bands[:, shift + rows :, col] = 0
    return bands


def test_an_edge_inside_another_picture_is_found_and_an_outside_edge_is_not():
    north = mosaic.Scene("north", 0, 0, slanted(100, 300, 600, 0.2))
    south = mosaic.Scene("south", 200, 0, slanted(100, 300, 600, 0.2))
    _, valid = mosaic.blend([north, south], (700, 600))
    found = {(edge.scene, edge.side): edge for edge in mosaic.edges([north, south], valid)}
    assert set(found) == {("north", "bottom"), ("south", "top")}
    top = found[("south", "top")]
    assert top.slope == pytest.approx(0.2, abs=0.005)
    assert top.rows(np.array([300]))[0] == pytest.approx(200 + 60, abs=1.5)


def test_a_short_edge_is_not_a_line():
    cols = np.arange(mosaic.MIN_EDGE_COLS - 1)
    assert mosaic.fit_line(cols, 0.2 * cols) is None


# --- Levelling ----------------------------------------------------------------------------

LINE = mosaic.Edge("south", "top", 0.2, 450.0)
STEP_AT = -70  # rows from the line
STEP = 50.0


def stepped_water(rows: int = 1300, cols: int = 2500, upto_col: int = 1500) -> np.ndarray:
    """Water that brightens steadily southwards, with a step down across a line parallel
    to LINE in its western columns only."""
    row, col = np.mgrid[0:rows, 0:cols].astype(np.float32)
    band = 300 + 0.05 * row
    north_of_step = row < LINE.slope * col + LINE.at + STEP_AT
    band[north_of_step & (col < upto_col)] += STEP
    return band[None]


def across_step(band: np.ndarray, col: int, rows_away: int) -> float:
    """After less before, rows_away either side of the step, at one column."""
    at = int(LINE.slope * col + LINE.at + STEP_AT)
    return float(band[at + rows_away, col] - band[at - rows_away, col])


def test_a_step_is_found_where_it_is_and_levelled():
    bands = stepped_water()
    before = bands.copy()
    water = np.ones(bands.shape[1:], dtype=bool)
    found = mosaic.level(bands, water, [LINE])
    assert len(found) == 1
    assert abs(found[0]["rows_from_edge"] - STEP_AT) <= mosaic.TRY_EVERY_ROWS
    assert found[0]["largest_step"] == pytest.approx(STEP, abs=3)
    # The slope is still there; the step is not.
    assert across_step(before[0], 500, 40) == pytest.approx(-STEP + 4, abs=1)
    assert across_step(bands[0], 500, 40) == pytest.approx(4, abs=4)
    # Far from the step nothing has changed, and nor has the water that had no step.
    reach = mosaic.GAP_ROWS // 2 + mosaic.FADE_ROWS
    far = int(LINE.rows(np.array([500]))[0]) + STEP_AT + reach + 5
    assert bands[0, far:, 500] == pytest.approx(before[0, far:, 500])
    assert bands[0, :, 2200] == pytest.approx(before[0, :, 2200])


def test_land_is_left_alone():
    bands = stepped_water()
    before = bands.copy()
    water = np.ones(bands.shape[1:], dtype=bool)
    water[:, 300:340] = False
    mosaic.level(bands, water, [LINE])
    assert (bands[0][:, 300:340] == before[0][:, 300:340]).all()
    assert not (bands[0][:, 500] == before[0][:, 500]).all()


def test_a_step_in_one_block_alone_is_not_levelled():
    # A slick's edge, not a join: narrower than the run of blocks a step needs.
    bands = stepped_water(upto_col=mosaic.BLOCK_COLS)
    before = bands.copy()
    assert mosaic.level(bands, np.ones(bands.shape[1:], dtype=bool), [LINE]) == []
    assert (bands == before).all()


def test_runs_of_blocks():
    steps = np.array([0, 40, 40, -40, 40, 40, 40, 40, 5, 40, 40, 40], dtype=np.float32)
    kept = mosaic.runs_only(steps)
    assert kept.tolist() == [0, 0, 0, 0, 40, 40, 40, 40, 0, 0, 0, 0]


def test_the_fade_adds_half_before_takes_half_after_and_nothing_far_away():
    gap = mosaic.GAP_ROWS // 2
    rows = np.array([-gap - 1, 0, gap + 1, -5000, 5000], dtype=np.float32)
    before, middle, after, far_before, far_after = mosaic.fade(rows)
    # The step is after less before: taking it out lifts neither side past the other.
    assert before == pytest.approx(0.5, abs=0.01) and after == pytest.approx(-0.5, abs=0.01)
    assert [middle, far_before, far_after] == pytest.approx([0, 0, 0], abs=1e-6)


# --- The stretch --------------------------------------------------------------------------


def drawn(*reflectance: float) -> np.ndarray:
    rgb = np.array(reflectance, dtype=np.float32).reshape(3, 1, 1)
    return tone.stretch(rgb, np.ones((1, 1), dtype=bool))[:, 0, 0].astype(int)


def test_shallow_water_is_spread_out_and_bright_land_is_not():
    channel, bank = drawn(200, 200, 200)[0], drawn(300, 300, 300)[0]
    paddock, roof = drawn(2200, 2200, 2200)[0], drawn(2300, 2300, 2300)[0]
    assert bank - channel > 4 * (roof - paddock) > 0
    assert drawn(tone.WHITE, tone.WHITE, tone.WHITE).tolist() == [255, 255, 255]


def test_colours_keep_their_order_and_grey_stays_grey():
    red, green, blue = drawn(100, 300, 500)
    assert red < green < blue
    assert len(set(drawn(400, 400, 400).tolist())) == 1


def test_no_picture_is_drawn_as_nothing_and_a_dark_pixel_is_still_a_pixel():
    rgb = np.zeros((3, 1, 2), dtype=np.float32)
    out = tone.stretch(rgb, np.array([[True, False]]))
    assert (out[:, 0, 0] >= 1).all() and (out[:, 0, 1] == tone.NO_PICTURE).all()


# --- Tiles --------------------------------------------------------------------------------


def test_the_finest_zoom_is_the_first_that_keeps_all_the_picture():
    # At Bream Bay a zoom 15 pixel is 3.9 m and a zoom 16 pixel 1.9 m: a 3 m picture
    # loses detail at 15 and gains none past 16.
    assert tiles.pixel_m(15, -35.9) == pytest.approx(3.87, abs=0.01)
    assert tiles.pixel_m(16, -35.9) == pytest.approx(1.93, abs=0.01)
    assert tiles.finest_zoom(3.0, -35.9) == 16
    assert tiles.finest_zoom(4.0, -35.9) == 15
    assert tiles.finest_zoom(10.0, -35.9) == 14


def test_coarser_tiles_are_means_of_what_has_a_picture():
    child = np.zeros((3, tiles.TILE_PX, tiles.TILE_PX), dtype=np.uint8)
    child[:, :, : tiles.TILE_PX // 2] = np.array([40, 80, 120], dtype=np.uint8)[:, None, None]
    child[0, ::2, : tiles.TILE_PX // 2] = 60
    parents = tiles.coarser({(6, 4): child})
    assert list(parents) == [(3, 2)]
    parent = parents[(3, 2)]
    quarter = tiles.TILE_PX // 4
    assert parent[:, 10, 10].tolist() == [50, 80, 120]
    assert (parent[:, :, quarter:] == tone.NO_PICTURE).all()  # no child there, or no picture
    lone = np.zeros_like(child)
    lone[:, 0, 0] = 200
    assert tiles.coarser({(6, 4): lone}) == {}  # one pixel in four is not enough


def read_webp(data: bytes) -> np.ndarray:
    from rasterio.io import MemoryFile

    with MemoryFile(data) as memory, memory.open() as source:
        return source.read()


def test_a_tile_is_a_webp_and_see_through_where_there_is_no_picture():
    tile = np.zeros((3, tiles.TILE_PX, tiles.TILE_PX), dtype=np.uint8)
    assert tiles.webp(tile, 80) is None
    tile[:] = np.array([30, 90, 150], dtype=np.uint8)[:, None, None]
    whole = tiles.webp(tile, 80)
    assert whole[:4] == b"RIFF" and whole[8:12] == b"WEBP" and whole == tiles.webp(tile, 80)
    assert read_webp(whole).shape[0] == 3
    tile[:, :, 128:] = tone.NO_PICTURE
    part = read_webp(tiles.webp(tile, 80))
    assert part.shape[0] == 4
    assert (part[3, :, :128] == 255).all() and (part[3, :, 128:] == 0).all()
    assert part[:3, 100, 60].tolist() == pytest.approx([30, 90, 150], abs=4)


# --- The whole build, on a made-up pass ---------------------------------------------------

PIXEL_M = 3.0
WEST_E, NORTH_N = 270000.0, 6030000.0  # UTM 60S, in Bream Bay
ROWS, COLS = 1300, 2600
SOUTH_BEGINS = 470  # the row of the joined picture where the south picture begins
NORTH_ROWS = 800
LAND_COLS = 800
BANK = (slice(150, 250), slice(1700, 1800))  # rows and columns of the joined picture
WATER = {"red": 150, "green": 250, "blue": 350, "nir": 100}
LAND = {"red": 600, "green": 800, "blue": 450, "nir": 3500}
SAND = {"red": 2400, "green": 2300, "blue": 2000, "nir": 2600}


def ground() -> dict:
    """What the made-up satellite looks down on, band by band, on the joined grid."""
    scene = {}
    for name in WATER:
        band = np.full((ROWS, COLS), WATER[name], dtype=np.uint16)
        band[:, :LAND_COLS] = LAND[name]
        band[BANK] = SAND[name]
        scene[name] = band
    return scene


def write_picture(folder: Path, scene_id: str, row: int, bands: dict, taken: str) -> None:
    import rasterio
    from rasterio.transform import from_origin

    names = ("coastal_blue", "blue", "green_i", "green", "yellow", "red", "rededge", "nir")
    rows = next(iter(bands.values())).shape[0]
    with rasterio.open(
        folder / f"{scene_id}_3B_AnalyticMS_SR_8b_clip.tif",
        "w",
        driver="GTiff",
        width=COLS,
        height=rows,
        count=8,
        dtype="uint16",
        nodata=0,
        crs="EPSG:32760",
        transform=from_origin(WEST_E, NORTH_N - row * PIXEL_M, PIXEL_M, PIXEL_M),
        compress="deflate",
    ) as out:
        for index, name in enumerate(names, start=1):
            out.write(bands.get(name, bands["green"]), index)
            out.set_band_description(index, name)
    described = {"properties": {"acquired": taken, "clear_percent": 98, "instrument": "PSB.SD"}}
    (folder / f"{scene_id}_metadata.json").write_text(json.dumps(described))


@pytest.fixture(scope="module")
def folder(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("pass")
    scene = ground()
    north = {name: band[:NORTH_ROWS].copy() for name, band in scene.items()}
    # The step: the north picture's water is brighter in green and blue north of a line
    # 70 rows above where the south picture begins.
    for name in ("green", "blue"):
        north[name][: SOUTH_BEGINS - 70, LAND_COLS:] += 50
    south = {name: band[SOUTH_BEGINS:].copy() for name, band in scene.items()}
    write_picture(path, "20260110_225229_12_2506", 0, north, "2026-01-10T22:52:29.12Z")
    write_picture(path, "20260110_225231_26_2506", SOUTH_BEGINS, south, "2026-01-10T22:52:31.26Z")
    return path


@pytest.fixture(scope="module")
def sky(folder) -> build_imagery.Pass:
    return build_imagery.read_pass(folder)


@pytest.fixture(scope="module")
def built(sky) -> build_imagery.Built:
    return build_imagery.build(sky)


def lonlat(row: float, col: float) -> tuple[float, float]:
    from rasterio.warp import transform

    lon, lat = transform(
        "EPSG:32760", "EPSG:4326", [WEST_E + col * PIXEL_M], [NORTH_N - row * PIXEL_M]
    )
    return lon[0], lat[0]


def colour_at(levels: dict, zoom: int, row: float, col: float):
    """The colour a pyramid holds at a pixel of the joined picture; None if no tile."""
    lon, lat = lonlat(row, col)
    world = 2**zoom
    x = (lon + 180) / 360 * world
    y = (1 - np.arcsinh(np.tan(np.radians(lat))) / np.pi) / 2 * world
    tile = levels[zoom].get((int(x), int(y)))
    if tile is None:
        return None
    return tile[:, int((y % 1) * tiles.TILE_PX), int((x % 1) * tiles.TILE_PX)].astype(int)


def test_the_pictures_are_read_onto_one_grid(sky):
    assert sky.shape == (ROWS, COLS) and sky.pixel_m == PIXEL_M
    assert [(scene.row, scene.col) for scene in sky.scenes] == [(0, 0), (SOUTH_BEGINS, 0)]
    # Red, green, blue, near infrared, in that order.
    assert sky.scenes[1].bands[:, 100, 1000].tolist() == [150, 250, 350, 100]
    assert sky.taken[0] == dt.datetime(2026, 1, 10, 22, 52, 29, 120000, tzinfo=dt.UTC)


def test_a_folder_with_no_pictures_or_a_picture_off_the_grid_stops_the_build(tmp_path, folder):
    with pytest.raises(FileNotFoundError):
        build_imagery.read_pass(tmp_path)
    scene = {name: band[:50] for name, band in ground().items()}
    for name in ("a", "b"):
        write_picture(tmp_path, name, 0, scene, "2026-01-10T22:52:29Z")
    import rasterio
    from rasterio.transform import from_origin

    with rasterio.open(tmp_path / "b_3B_AnalyticMS_SR_8b_clip.tif", "r+") as shifted:
        shifted.transform = from_origin(WEST_E + 1.5, NORTH_N, PIXEL_M, PIXEL_M)
    with pytest.raises(ValueError, match="part of a pixel"):
        build_imagery.read_pass(tmp_path)


def test_the_step_is_found_on_the_water_and_levelled(built):
    steps = {step["band"]: step for step in built.facts["steps"]}
    assert set(steps) == {"green", "blue"}
    for step in steps.values():
        assert step["edge"] == "top" and abs(step["rows_from_edge"] + 70) <= 10
        assert step["largest_step"] == pytest.approx(50, abs=5)
    # Water either side of where the step was is now nearly one colour.
    top = max(built.levels)
    north = colour_at(built.levels, top, SOUTH_BEGINS - 120, 2000)
    south = colour_at(built.levels, top, SOUTH_BEGINS - 20, 2000)
    assert np.abs(north - south).max() <= 6


def test_the_picture_is_in_the_right_place(built):
    top = max(built.levels)
    assert top == 16 and min(built.levels) == build_imagery.MIN_ZOOM
    row, col = (BANK[0].start + BANK[0].stop) / 2, (BANK[1].start + BANK[1].stop) / 2
    bank = colour_at(built.levels, top, row, col)
    water = colour_at(built.levels, top, row, col + 150)
    land = colour_at(built.levels, top, row, 400)
    assert bank.min() > 200  # sand is nearly white
    assert water[2] > water[1] > water[0] and water.max() < 160  # water is blue, and darker
    assert land[1] > land[0] > land[2]  # land is green
    # Two pixels inside the bank's edge it is still the bank; two outside, the water.
    edge = BANK[1].stop
    assert colour_at(built.levels, top, row, edge - 4).min() > 180
    assert colour_at(built.levels, top, row, edge + 4).max() < 170
    # Beyond the picture there is none, and every zoom out still has the bank in place.
    beyond = colour_at(built.levels, top, -40, col)
    assert beyond is None or not beyond.any()
    for zoom in range(top - 1, top - 4, -1):
        assert colour_at(built.levels, zoom, row, col).min() > 180


def test_written_files_match_what_the_manifest_says(sky, built, tmp_path):
    from pmtiles.reader import MmapSource, Reader
    from pmtiles.tile import TileType

    made = build_imagery.write(sky, built, tmp_path / "tiles", tmp_path / "imagery")
    assert made == json.loads((tmp_path / "imagery" / "manifest.json").read_text())
    assert made["schema"] == 1 and made["on_trial"] is True
    assert made["taken"] == "2026-01-10T22:52:31Z"
    # The wording the plan's terms ask for, with the year the picture was taken.
    assert made["credit"] == "Imagery © 2026 Planet Labs"
    assert made["citation"] == (
        "Planet Team (2026). Planet Application Program Interface: In Space for Life on "
        "Earth. San Francisco, CA. https://api.planet.com."
    )
    assert made["source"]["scenes"] == [scene.id for scene in sky.scenes]
    west, south, east, north = made["bounds"]
    assert west < lonlat(0, 0)[0] + 1e-4 and north > lonlat(0, 0)[1] - 1e-4
    assert east > lonlat(ROWS, COLS)[0] - 1e-4 and south < lonlat(ROWS, COLS)[1] + 1e-4

    described = made["archive"]
    path = tmp_path / "tiles" / described["url"].removeprefix("/tiles/")
    data = path.read_bytes()
    assert described["bytes"] == len(data)
    assert described["version"] == hashlib.sha256(data).hexdigest()[:12]
    assert described["format"] == "webp" and described["tile_px"] == archive.TILE_PX
    with path.open("rb") as handle:
        reader = Reader(MmapSource(handle))
        header = reader.header()
        assert header["tile_type"] == TileType.WEBP
        assert (header["min_zoom"], header["max_zoom"]) == (9, 16)
        assert reader.metadata()["attribution"] == made["credit"]
        (x, y), tile = next(iter(built.levels[16].items()))
        assert reader.get(16, x, y) == tiles.webp(tile, described["quality"])
    assert described["tiles"] == sum(len(level) for level in built.levels.values())
    # The same pictures give the same archive.
    build_imagery.write(sky, built, tmp_path / "again", tmp_path / "again")
    assert (tmp_path / "again" / build_imagery.ARCHIVE).read_bytes() == data


# --- What is committed --------------------------------------------------------------------


def test_the_committed_archive_is_the_one_the_manifest_describes():
    path = ROOT / "web" / "public" / "imagery" / "manifest.json"
    if not path.exists():
        pytest.skip("no picture is committed: retired from the map, docs/imagery.md")
    made = json.loads(path.read_text())
    data = (ROOT / "web" / "public" / made["archive"]["url"].removeprefix("/")).read_bytes()
    assert made["archive"]["bytes"] == len(data)
    assert made["archive"]["version"] == hashlib.sha256(data).hexdigest()[:12]
    assert "Planet" in made["credit"] and made["on_trial"] is True
    assert dt.datetime.fromisoformat(made["taken"]).tzinfo is not None
    # No zoom past the first that keeps all the satellite saw: the one before the last
    # is still coarser than its pixels.
    middle = (made["bounds"][1] + made["bounds"][3]) / 2
    assert tiles.pixel_m(made["archive"]["max_zoom"] - 1, middle) > made["pixel_m"]
