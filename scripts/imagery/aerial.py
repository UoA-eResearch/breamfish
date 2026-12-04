"""LINZ's aerial photographs of Northland, laid side by side on the site's frame.

LINZ keeps the country's publicly owned aerial photographs in a public catalogue (STAC),
with the pictures beside it: one GeoTIFF for each sheet of the 1:5,000 map index, in
NZTM, each readable a piece at a time and holding coarser copies of itself. This module
reads the catalogue's entry for one survey, picks the sheets that fall in the site's
frame, keeps a copy of each at the detail the map tiles need, and lays them side by side
a block at a time for scripts/imagery/tiles.py to turn into tiles.

Nothing is done to the colours. The sheets are already pictures, and where the survey
has none the map shows none.
"""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin

import numpy as np

from imagery import tiles, tone
from seabed import grid
from seabed.tiles import HALF_WORLD_M, WEB_MERCATOR, tile_size_m

# "Northland 0.3m Rural Aerial Photos (2023-2025)" in LINZ's imagery catalogue, found
# from https://nz-imagery.s3-ap-southeast-2.amazonaws.com/catalog.json and read on
# 4 December 2026. Its folder is named 2023-2024; its title and dates say 2023 to 2025.
COLLECTION = (
    "https://nz-imagery.s3-ap-southeast-2.amazonaws.com/"
    "northland/northland_2023-2024_0.3m/rgb/2193/collection.json"
)
# The only licence this build will publish under. A catalogue entry that says anything
# else stops the build: somebody has to read the new terms first.
LICENCE = "CC-BY-4.0"
CRS = "EPSG:2193"

# The site's frame: the seabed grid's own rectangle in NZTM, (west, south, east, north).
FRAME = (grid.WEST_E, grid.SOUTH_N, grid.EAST_E, grid.NORTH_N)

# The 1:50,000 sheets are 24 km wide and 36 km high, counted from this corner; a sheet's
# name is two letters for its row (AS is the first; I and O are not used) and a number
# for its column. Each holds ten rows of ten 1:5,000 sheets, named RRCC from its top
# left. This is LINZ's map sheet index as its imagery uses it. The figures were not read
# from a published description: they were worked out from two sheets' own positions
# (AX30_5000_0507 and AY31_5000_0101), and every sheet fetched is checked against the
# place its name gives it, so a wrong figure stops the build.
INDEX_WEST_E, INDEX_NORTH_N = 988_000, 6_234_000
SHEET_50K_M = (24_000, 36_000)
SHEET_M = (2_400, 3_600)
ROW_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ"

# The finest zoom is made a block of tiles at a time, each block one tile at this zoom:
# about 4 km square here, 16 by 16 tiles at zoom 17. A block is small enough to hold in
# memory and blocks do not depend on one another, so several are made at once.
BLOCK_ZOOM = 13
# Pixels of a sheet kept around a block, so that the tiles on its edge are resampled
# from real neighbours.
MARGIN_PX = 8
# A sheet's fourth band says where it has a picture: 255 where it has, 0 where not.
OPAQUE_FROM = 128
TIMEOUT_S = 60


# --- The catalogue ------------------------------------------------------------------------


@dataclass(frozen=True)
class Survey:
    """What the catalogue says of the survey: read from it, not typed in here."""

    id: str
    title: str
    licence: str
    licensor: str
    producer: str
    flown: tuple[str, str]  # first and last day flown, UTC, as the catalogue writes them
    updated: str
    pixel_m: float
    items: dict  # {sheet name: address of its catalogue entry}


def get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "breamfish-build"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
        return response.read()


def read_survey(document: dict, address: str) -> Survey:
    """The catalogue's entry for a survey, checked. Raises ValueError on anything odd."""
    if document.get("type") != "Collection":
        raise ValueError("not a catalogue collection")
    if document.get("license") != LICENCE:
        raise ValueError(
            f"the catalogue gives the licence as {document.get('license')!r}, not {LICENCE}: "
            "read the terms before publishing anything made from it"
        )
    named = {}
    for provider in document.get("providers", []):
        for role in provider.get("roles", []):
            named.setdefault(role, []).append(provider["name"])
    if not named.get("licensor"):
        raise ValueError("the catalogue names no licensor to credit")
    interval = document["extent"]["temporal"]["interval"][0]
    if not (interval[0] and interval[1]):
        raise ValueError("the catalogue does not say when the survey was flown")
    items = {
        link["href"].rsplit("/", 1)[-1].removesuffix(".json"): urljoin(address, link["href"])
        for link in document["links"]
        if link.get("rel") == "item"
    }
    if not items:
        raise ValueError("the catalogue lists no sheets")
    return Survey(
        id=document["id"],
        title=document["title"],
        licence=document["license"],
        licensor=", ".join(named["licensor"]),
        producer=", ".join(named.get("producer", [])),
        flown=(interval[0], interval[1]),
        updated=document.get("updated", ""),
        pixel_m=float(document["gsd"]),
        items=items,
    )


def sheet_extent(name: str) -> tuple[int, int, int, int]:
    """(west, south, east, north) in NZTM of a 1:5,000 sheet, from its name alone."""
    sheet, scale, place = name.split("_")
    if scale != "5000" or len(sheet) != 4 or len(place) != 4:
        raise ValueError(f"{name} is not a 1:5,000 sheet's name")
    row = (ord(sheet[0]) - ord("A")) * len(ROW_LETTERS) + ROW_LETTERS.index(sheet[1])
    row -= ROW_LETTERS.index("S")
    west = INDEX_WEST_E + int(sheet[2:]) * SHEET_50K_M[0] + (int(place[2:]) - 1) * SHEET_M[0]
    north = INDEX_NORTH_N - row * SHEET_50K_M[1] - (int(place[:2]) - 1) * SHEET_M[1]
    return west, north - SHEET_M[1], west + SHEET_M[0], north


def overlaps(a, b) -> bool:
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def in_frame(names, frame=FRAME) -> list[str]:
    """The sheets any part of which falls in the frame, in name order."""
    return sorted(name for name in names if overlaps(sheet_extent(name), frame))


def picture_of(item: dict, address: str) -> str:
    """Where a sheet's picture is, from its catalogue entry."""
    return urljoin(address, item["assets"]["visual"]["href"])


# --- Keeping the sheets -------------------------------------------------------------------


@dataclass(frozen=True)
class Sheet:
    name: str
    path: str  # the copy kept here
    extent: tuple[int, int, int, int]


def level_for(tile_pixel_m: float, survey_m: float, factors) -> int:
    """How many times coarser than the survey to read a sheet: the coarsest of the
    copies it holds that is still finer than the tiles' own pixels."""
    fits = [f for f in (1, *factors) if survey_m * f <= tile_pixel_m]
    return max(fits) if fits else 1


def kept_name(name: str, pixel_m: float) -> str:
    return f"{name}_{pixel_m:g}m.tif"


def fetch_sheet(address: str, name: str, folder: Path, pixel_m: float) -> Path:
    """Keep a sheet's picture at pixel_m metres a pixel, read from the copy of that
    detail the sheet holds. Returns the file; does nothing if it is already there.

    Only that part of the sheet is read, so the catalogue's checksum of the whole file
    cannot be checked. What is checked: the projection, that the sheet lies where its
    name says, and that it has three colours and a band that says where they are.
    """
    import rasterio

    path = folder / kept_name(name, pixel_m)
    if path.exists():
        return path
    west, south, east, north = sheet_extent(name)
    options = {
        "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
        "GDAL_HTTP_MAX_RETRY": 4,
        "GDAL_HTTP_RETRY_DELAY": 2,
    }
    with rasterio.Env(**options):
        with rasterio.open(address) as full:
            box = full.bounds
            if full.crs is None or full.crs.to_epsg() != 2193:
                raise ValueError(f"{name} is not in NZTM")
            if (box.left, box.bottom, box.right, box.top) != (west, south, east, north):
                raise ValueError(f"{name} does not lie where its name says: {tuple(box)}")
            if full.count != 4 or full.dtypes[0] != "uint8":
                raise ValueError(f"{name} is not three colours and a mask, a byte each")
            factor = round(pixel_m / full.res[0])
            factors = full.overviews(1)
        if factor == 1:
            level = None
        elif factor in factors:
            level = factors.index(factor)
        else:
            raise ValueError(f"{name} holds no copy at {pixel_m:g} m a pixel")
        with rasterio.open(address, **({} if level is None else {"overview_level": level})) as held:
            data = held.read()
            transform = held.transform
    folder.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.name}.part")
    profile = {
        "driver": "GTiff",
        "width": data.shape[2],
        "height": data.shape[1],
        "count": 4,
        "dtype": "uint8",
        "crs": CRS,
        "transform": transform,
        "tiled": True,
        "blockxsize": 512,
        "blockysize": 512,
        # Kept exactly as read: the tiles are the only place detail is given up.
        "compress": "deflate",
        "predictor": 2,
    }
    with rasterio.open(part, "w", **profile) as out:
        out.write(data)
    part.replace(path)
    return path


def read_item(address: str) -> dict:
    return json.loads(get(address))


# --- Side by side -------------------------------------------------------------------------


def mosaic(sheets: list[Sheet], box, pixel_m: float):
    """The sheets' pictures inside a box in NZTM, on the pixel grid they share.

    Returns (picture, transform): the picture (3, rows, cols) uint8 with 0 in every
    colour where there is none, or (None, None) when no sheet has anything in the box.
    Sheets of one survey do not overlap and lie whole pixels apart, so nothing is
    resampled and nothing is blended.
    """
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.windows import Window

    touching = [sheet for sheet in sheets if overlaps(sheet.extent, box)]
    if not touching:
        return None, None
    # Pixels are counted from the first sheet's corner.
    west0, north0 = sheets[0].extent[0], sheets[0].extent[3]
    c0 = int(np.floor((box[0] - west0) / pixel_m))
    c1 = int(np.ceil((box[2] - west0) / pixel_m))
    r0 = int(np.floor((north0 - box[3]) / pixel_m))
    r1 = int(np.ceil((north0 - box[1]) / pixel_m))
    picture = np.zeros((3, r1 - r0, c1 - c0), dtype=np.uint8)
    for sheet in touching:
        col, row = (sheet.extent[0] - west0) / pixel_m, (north0 - sheet.extent[3]) / pixel_m
        if abs(col - round(col)) > 1e-6 or abs(row - round(row)) > 1e-6:
            raise ValueError(f"{sheet.name} is shifted by part of a pixel from {sheets[0].name}")
        col, row = round(col), round(row)
        with rasterio.open(sheet.path) as held:
            lo_c, hi_c = max(c0, col), min(c1, col + held.width)
            lo_r, hi_r = max(r0, row), min(r1, row + held.height)
            if lo_c >= hi_c or lo_r >= hi_r:
                continue
            data = held.read(window=Window(lo_c - col, lo_r - row, hi_c - lo_c, hi_r - lo_r))
        there = data[3] >= OPAQUE_FROM
        # A pixel that is there is never 0 in every colour: that means no picture.
        part = np.where(there, np.maximum(data[:3], 1), tone.NO_PICTURE).astype(np.uint8)
        picture[:, lo_r - r0 : hi_r - r0, lo_c - c0 : hi_c - c0] = part
    if not picture.any():
        return None, None
    return picture, from_origin(west0 + c0 * pixel_m, north0 - r0 * pixel_m, pixel_m, pixel_m)


def blocks(frame, zoom: int) -> list[tuple[int, int]]:
    """The tiles at one zoom that touch the frame: the blocks the build works through."""
    from rasterio.warp import transform_bounds

    box = transform_bounds(CRS, WEB_MERCATOR, *frame, densify_pts=101)
    x0, y0, x1, y1 = tiles.tile_range(zoom, *box)
    return [(x, y) for y in range(y0, y1) for x in range(x0, x1)]


def block(
    sheets: list[Sheet],
    pixel_m: float,
    x: int,
    y: int,
    zoom: int,
    max_zoom: int,
    quality: int,
    frame=FRAME,
):
    """Every tile under one block, from max_zoom out to the block's own zoom.

    Returns (encoded, top, pixels): {(zoom, x, y): WebP bytes}, the block's own tile as
    an array for the zooms further out (None if it has no picture), and how many pixels
    at max_zoom have a picture.
    """
    from rasterio.warp import transform_bounds

    size = tile_size_m(zoom)
    west, north = x * size - HALF_WORLD_M, HALF_WORLD_M - y * size
    w, s, e, n = transform_bounds(WEB_MERCATOR, CRS, west, north - size, west + size, north, 21)
    pad = MARGIN_PX * pixel_m
    # Cut to the frame: the picture ends where the rest of the map's own layers end.
    box = (
        max(w - pad, frame[0]),
        max(s - pad, frame[1]),
        min(e + pad, frame[2]),
        min(n + pad, frame[3]),
    )
    if box[0] >= box[2] or box[1] >= box[3]:
        return {}, None, 0
    picture, transform = mosaic(sheets, box, pixel_m)
    if picture is None:
        return {}, None, 0
    span = 2 ** (max_zoom - zoom)
    within = (x * span, y * span, (x + 1) * span, (y + 1) * span)
    levels = {max_zoom: tiles.finest(picture, transform, CRS, max_zoom, within=within)}
    del picture
    pixels = sum(int(tiles.has_picture(tile).sum()) for tile in levels[max_zoom].values())
    for level in range(max_zoom - 1, zoom - 1, -1):
        levels[level] = tiles.coarser(levels[level + 1])
    return tiles.encode(levels, quality), levels[zoom].get((x, y)), pixels


def further_out(top: dict, zoom: int, min_zoom: int, quality: int) -> dict:
    """The zooms wider than the blocks, from the blocks' own tiles: {(zoom, x, y): bytes}."""
    levels = {}
    level = top
    for z in range(zoom - 1, min_zoom - 1, -1):
        level = tiles.coarser(level)
        levels[z] = level
    return tiles.encode(levels, quality)
