"""The aerial photo's build: the catalogue, the sheets, and the whole build on made-up sheets.

No network and none of LINZ's files. The made-up survey has two sheets that sit side by
side where real ones do, 12 m to a pixel (the real one is 0.3 m), each holding a copy of
itself at 24 m as the real sheets hold coarser copies:

    AX31_5000_0703   red all over
    AX31_5000_0704   blue in its west half, and no picture in its east half
"""

import json
import math
from pathlib import Path

import numpy as np
import pytest

import build_aerial
from breamfish import aerial as server
from breamfish import config
from imagery import aerial, tiles

# A tile is a picture with no place on the earth of its own; rasterio says so each time.
pytestmark = pytest.mark.filterwarnings("ignore:Dataset has no geotransform")

RED, BLUE = (200, 50, 50), (50, 50, 200)
WEST, EAST = "AX31_5000_0703", "AX31_5000_0704"
SURVEY_M, KEPT_M = 12.0, 24.0
ADDRESS = "https://catalogue.example/northland/rgb/2193/collection.json"


def catalogue(**changes) -> dict:
    document = {
        "type": "Collection",
        "id": "01MADEUP",
        "title": "Northland 12m Made-up Photos (2023-2025)",
        "license": "CC-BY-4.0",
        "providers": [
            {
                "name": "Toitū Te Whenua Land Information New Zealand",
                "roles": ["host", "processor"],
            },
            {"name": "A Flying Company", "roles": ["producer"]},
            {"name": "National Institute of Water and Atmospheric Research", "roles": ["licensor"]},
        ],
        "updated": "2026-06-25T02:00:00Z",
        "extent": {
            "temporal": {"interval": [["2023-11-12T11:00:00Z", "2025-03-24T11:00:00Z"]]},
        },
        "links": [
            {"rel": "self", "href": "./collection.json"},
            {"rel": "item", "href": f"./{WEST}.json"},
            {"rel": "item", "href": f"./{EAST}.json"},
            {"rel": "item", "href": "./AT24_5000_0203.json"},
        ],
        "gsd": SURVEY_M,
    }
    return document | changes


def write_sheet(folder: Path, name: str, colour, extent=None, bands: int = 4, clear_east=False):
    """A made-up sheet as LINZ publishes one: colours and a mask, with a coarser copy inside."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import from_origin

    west, south, east, north = extent or aerial.sheet_extent(name)
    cols, rows = round((east - west) / SURVEY_M), round((north - south) / SURVEY_M)
    data = np.zeros((4, rows, cols), dtype=np.uint8)
    for band, value in enumerate(colour):
        data[band] = value
    data[3] = 255
    if clear_east:
        data[:, :, cols // 2 :] = 0
    path = folder / f"{name}.tiff"
    profile = {
        "driver": "GTiff",
        "width": cols,
        "height": rows,
        "count": bands,
        "dtype": "uint8",
        "crs": aerial.CRS,
        "transform": from_origin(west, north, SURVEY_M, SURVEY_M),
    }
    with rasterio.open(path, "w", **profile) as out:
        out.write(data[:bands])
        out.build_overviews([2], Resampling.nearest)
    return path


@pytest.fixture(scope="module")
def sheets(tmp_path_factory) -> list[aerial.Sheet]:
    """The two made-up sheets, published and then kept as the build keeps them."""
    published = tmp_path_factory.mktemp("published")
    kept = tmp_path_factory.mktemp("kept")
    made = []
    for name, colour, clear_east in ((WEST, RED, False), (EAST, BLUE, True)):
        address = write_sheet(published, name, colour, clear_east=clear_east)
        path = aerial.fetch_sheet(str(address), name, kept, KEPT_M)
        made.append(aerial.Sheet(name, str(path), aerial.sheet_extent(name)))
    return made


def frame_of(sheets) -> tuple:
    """A frame that holds both sheets but for the west 600 m of the first."""
    west, south, _, north = sheets[0].extent
    return (west + 600, south, sheets[1].extent[2], north)


def tile_at(zoom: int, easting: float, northing: float) -> tuple[int, int]:
    from rasterio.warp import transform

    (lon,), (lat,) = transform(aerial.CRS, "EPSG:4326", [easting], [northing])
    n = 2**zoom
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return x, y


def decode(data: bytes) -> np.ndarray:
    from rasterio.io import MemoryFile

    with MemoryFile(data) as memory, memory.open() as picture:
        return picture.read()


# --- The catalogue ------------------------------------------------------------------------


def test_a_sheets_place_comes_from_its_name():
    # The two sheets the index's figures were worked out from, as their own files place them.
    assert aerial.sheet_extent("AX30_5000_0507") == (1_722_400, 6_036_000, 1_724_800, 6_039_600)
    assert aerial.sheet_extent("AY31_5000_0101") == (1_732_000, 6_014_400, 1_734_400, 6_018_000)
    # Neighbours share an edge.
    assert aerial.sheet_extent(EAST)[0] == aerial.sheet_extent(WEST)[2]
    for name in ("AX31_1000_0703", "AX31_5000_073", "collection"):
        with pytest.raises(ValueError):
            aerial.sheet_extent(name)


def test_only_sheets_that_touch_the_frame_are_picked():
    names = [EAST, "AT24_5000_0203", WEST, "AX30_5000_0506", "AX30_5000_0507"]
    # AX30_5000_0507 ends 700 m inside the frame's west edge; 0506 ends at 1,722,400, outside.
    assert aerial.in_frame(names) == ["AX30_5000_0507", WEST, EAST]


def test_the_survey_is_read_from_the_catalogue_not_typed_in():
    survey = aerial.read_survey(catalogue(), ADDRESS)

    assert survey.licence == "CC-BY-4.0"
    assert survey.licensor == "National Institute of Water and Atmospheric Research"
    assert survey.producer == "A Flying Company"
    assert survey.flown == ("2023-11-12T11:00:00Z", "2025-03-24T11:00:00Z")
    assert survey.pixel_m == SURVEY_M
    assert survey.items[WEST] == f"https://catalogue.example/northland/rgb/2193/{WEST}.json"
    assert len(survey.items) == 3
    item = {"assets": {"visual": {"href": f"./{WEST}.tiff"}}}
    assert aerial.picture_of(item, survey.items[WEST]).endswith(f"/2193/{WEST}.tiff")


@pytest.mark.parametrize(
    ("changes", "complaint"),
    [
        ({"license": "CC-BY-NC-4.0"}, "read the terms"),
        ({"providers": [{"name": "LINZ", "roles": ["host"]}]}, "no licensor"),
        ({"links": [{"rel": "self", "href": "./collection.json"}]}, "no sheets"),
        ({"type": "Catalog"}, "not a catalogue collection"),
        ({"extent": {"temporal": {"interval": [[None, None]]}}}, "when the survey was flown"),
    ],
)
def test_a_catalogue_entry_that_cannot_be_published_from_stops_the_build(changes, complaint):
    with pytest.raises(ValueError, match=complaint):
        aerial.read_survey(catalogue(**changes), ADDRESS)


def test_a_sheet_is_read_at_the_coarsest_copy_still_finer_than_the_tiles():
    copies = (2, 4, 8, 16, 32)
    assert aerial.level_for(0.97, 0.3, copies) == 2  # zoom 17: the 0.6 m copy
    assert aerial.level_for(1.93, 0.3, copies) == 4  # zoom 16: the 1.2 m copy
    assert aerial.level_for(0.48, 0.3, copies) == 1  # zoom 18: the survey itself
    assert aerial.level_for(0.1, 0.3, copies) == 1  # finer than the survey: still itself
    assert build_aerial.read_level(17, 0.3) == pytest.approx(0.6)


# --- Keeping the sheets -------------------------------------------------------------------


def test_a_kept_sheet_is_the_copy_asked_for_and_is_fetched_once(sheets, tmp_path):
    import rasterio

    with rasterio.open(sheets[0].path) as kept:
        assert kept.res == (KEPT_M, KEPT_M)
        assert tuple(kept.bounds) == (
            sheets[0].extent[0],
            sheets[0].extent[1],
            sheets[0].extent[2],
            sheets[0].extent[3],
        )
        assert kept.read()[:, 10, 10].tolist() == [*RED, 255]
    # A second ask does not go back to the source: there is none at this address.
    again = aerial.fetch_sheet("/nowhere.tiff", WEST, Path(sheets[0].path).parent, KEPT_M)
    assert str(again) == sheets[0].path


def test_a_sheet_that_is_not_where_its_name_says_is_refused(tmp_path):
    elsewhere = aerial.sheet_extent(EAST)
    address = write_sheet(tmp_path, WEST, RED, extent=elsewhere)
    with pytest.raises(ValueError, match="does not lie where its name says"):
        aerial.fetch_sheet(str(address), WEST, tmp_path / "kept", KEPT_M)
    assert not (tmp_path / "kept").exists()


def test_a_sheet_without_a_mask_or_without_the_copy_asked_for_is_refused(tmp_path):
    address = write_sheet(tmp_path, WEST, RED, bands=3)
    with pytest.raises(ValueError, match="three colours and a mask"):
        aerial.fetch_sheet(str(address), WEST, tmp_path / "kept", KEPT_M)
    address = write_sheet(tmp_path, EAST, BLUE)
    with pytest.raises(ValueError, match="holds no copy at 96 m"):
        aerial.fetch_sheet(str(address), EAST, tmp_path / "kept", 96.0)


# --- Side by side -------------------------------------------------------------------------


def test_sheets_lie_side_by_side_and_no_picture_stays_no_picture(sheets):
    west, south, _, north = sheets[0].extent
    east = sheets[1].extent[2]
    picture, transform = aerial.mosaic(sheets, (west, south, east, north), KEPT_M)

    assert picture.shape == (3, 150, 200)
    assert (transform.c, transform.f, transform.a) == (west, north, KEPT_M)
    assert picture[:, 75, 50].tolist() == list(RED)
    assert picture[:, 75, 125].tolist() == list(BLUE)
    assert not picture[:, :, 150:].any()  # the east sheet's empty half

    # A box inside one sheet reads only that part; a box off the sheets reads nothing.
    part, transform = aerial.mosaic(sheets, (west + 240, north - 480, west + 720, north), KEPT_M)
    assert part.shape == (3, 20, 20) and (transform.c, transform.f) == (west + 240, north)
    assert aerial.mosaic(sheets, (west - 5000, south, west - 100, north), KEPT_M) == (None, None)
    assert aerial.mosaic(sheets, (east - 1000, south, east, north), KEPT_M) == (None, None)


def test_tiles_can_be_kept_to_a_range(sheets):
    west, south, east, north = sheets[0].extent
    picture, transform = aerial.mosaic(sheets, (west, south, east, north), KEPT_M)
    everything = tiles.finest(picture, transform, aerial.CRS, 13)
    x, y = sorted(everything)[0]

    kept = tiles.finest(picture, transform, aerial.CRS, 13, within=(x, y, x + 1, y + 1))

    assert len(everything) > 1 and set(kept) == {(x, y)}
    assert np.array_equal(kept[(x, y)], everything[(x, y)])


# --- The whole build ----------------------------------------------------------------------


@pytest.fixture(scope="module")
def built(sheets) -> build_aerial.Built:
    return build_aerial.build(
        sheets, KEPT_M, min_zoom=9, max_zoom=12, quality=80, frame=frame_of(sheets), block_zoom=11
    )


def test_the_build_makes_every_zoom_and_shows_each_sheet_in_its_place(sheets, built):
    assert {zoom for zoom, _, _ in built.encoded} == {9, 10, 11, 12}
    assert built.facts["min_zoom"] == 9 and built.facts["max_zoom"] == 12

    def colour_at(easting, northing):
        from rasterio.warp import transform

        x, y = tile_at(12, easting, northing)
        tile = decode(built.encoded[(12, x, y)])
        (mx,), (my,) = transform(aerial.CRS, "EPSG:3857", [easting], [northing])
        size = tiles.tile_size_m(12)
        col = int((mx + tiles.HALF_WORLD_M - x * size) / size * 256)
        row = int((tiles.HALF_WORLD_M - my - y * size) / size * 256)
        return tile[:, row, col].tolist()

    west, south, east, north = sheets[0].extent
    middle = (south + north) / 2
    red = colour_at(west + 1800, middle)
    assert red[:3] == pytest.approx(list(RED), abs=6)
    blue = colour_at(east + 600, middle)
    assert blue[:3] == pytest.approx(list(BLUE), abs=6)
    # Outside the frame, which cuts 600 m off the west sheet, and in the east sheet's empty
    # half, there is no picture: see-through.
    assert colour_at(west + 300, middle)[3] == 0
    assert colour_at(east + 1800, middle)[3] == 0
    assert red[3] == 255

    # 1,800 m of the first sheet and 1,200 m of the second, 3,600 m high.
    assert built.facts["km2"] == pytest.approx(3.0 * 3.6, rel=0.05)
    assert built.facts["frame_nztm"] == list(frame_of(sheets))


def test_several_at_once_makes_the_same_tiles_as_one_at_a_time(sheets, built):
    again = build_aerial.build(
        sheets,
        KEPT_M,
        min_zoom=9,
        max_zoom=12,
        quality=80,
        workers=2,
        frame=frame_of(sheets),
        block_zoom=11,
    )
    assert again.encoded == built.encoded
    assert again.facts == built.facts


def test_nothing_in_the_frame_is_an_error_not_an_empty_archive(sheets):
    west, south, _, north = sheets[0].extent
    with pytest.raises(ValueError, match="no sheet has any picture"):
        build_aerial.build(
            sheets, KEPT_M, 9, 12, frame=(west - 9000, south, west - 5000, north), block_zoom=11
        )


def test_what_is_written_is_what_the_server_will_accept(sheets, built, tmp_path, monkeypatch):
    from pmtiles.reader import MmapSource, Reader

    survey = aerial.read_survey(catalogue(), ADDRESS)
    out = tmp_path / "build"

    made = build_aerial.write(survey, sheets, KEPT_M, built, out, quality=80)

    # One archive, named by its version, and its manifest; nothing part-written.
    archive = made["archive"]
    assert sorted(path.name for path in out.iterdir()) == ["aerial.json", archive["file"]]
    assert archive["file"] == f"aerial_{archive['version']}.pmtiles"
    assert archive["sha256"].startswith(archive["version"]) and len(archive["version"]) == 12
    assert archive["bytes"] == (out / archive["file"]).stat().st_size
    assert archive["tiles"] == len(built.encoded)
    assert (archive["min_zoom"], archive["max_zoom"]) == (9, 12)
    with open(out / archive["file"], "rb") as handle:
        reader = Reader(MmapSource(handle))
        assert reader.header()["max_zoom"] == 12
        assert "Sourced from LINZ. CC BY 4.0" in reader.metadata()["attribution"]
        zoom, x, y = max(built.encoded)
        assert reader.get(zoom, x, y) == built.encoded[(zoom, x, y)]

    # The credit is LINZ's wording, and the licensor is the catalogue's, not typed in.
    assert made["credit"] == "Sourced from LINZ. CC BY 4.0"
    assert made["credit_url"].startswith("https://www.linz.govt.nz/")
    assert made["licence"] == "CC-BY-4.0"
    assert made["licensor"] == "National Institute of Water and Atmospheric Research"
    assert made["flown"] == ["2023-11-12T11:00:00Z", "2025-03-24T11:00:00Z"]
    assert made["source"]["sheets"] == [WEST, EAST]
    assert made["source"]["read_at_pixel_m"] == KEPT_M
    assert json.loads((out / "aerial.json").read_text()) == made

    # The two sides agree: the server's check takes the manifest as written ...
    checked = server.parse((out / "aerial.json").read_bytes())
    assert checked["archive"]["url"] == f"/aerial/{archive['file']}"
    assert checked["bounds"] == made["bounds"] and checked["licensor"] == made["licensor"]
    # ... and `breamfish aerial` fetches, checks and publishes the build from where it lies.
    monkeypatch.setenv(config.AERIAL_ENV, (out / "aerial.json").as_uri())
    data = tmp_path / "data"
    assert server.run(data) == 0
    assert (data / "aerial" / archive["file"]).read_bytes() == (out / archive["file"]).read_bytes()
    assert json.loads((data / "published" / "aerial.json").read_text()) == checked
