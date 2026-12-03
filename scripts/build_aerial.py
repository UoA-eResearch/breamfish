#!/usr/bin/env python3
"""Build the aerial photo the map can show, from LINZ's aerial survey of Northland.

Run by hand, once, on a machine with room for it (the cluster; docs/imagery.md):

    uv run python scripts/build_aerial.py

It needs no key. It reads LINZ's public imagery catalogue, keeps a copy of each sheet in
the site's frame at the detail the tiles need (--raw, a few gigabytes), and writes

    data/aerial/build/aerial_<version>.pmtiles   the photo as map tiles
    data/aerial/build/aerial.json                what it is, its size and its SHA-256

Neither is committed: the archive is some hundreds of megabytes. Both are published where
the web server can fetch them, and `breamfish aerial` on the server does the rest. A
second run reads the kept sheets and fetches nothing it already has.

    --sheets AX31_5000_0703 ...   only these sheets: a trial
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from imagery import aerial, tiles  # noqa: E402
from seabed import publish  # noqa: E402
from seabed import tiles as archive  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

# The map's widest view (its zoom 8) is drawn from zoom 9, like the relief and the
# satellite picture.
MIN_ZOOM = 9
# The finest zoom the map reads: its closest view is zoom 15.5, and on a screen with two
# real pixels to a CSS pixel it reads tiles two zooms deeper than that. A pixel there is
# about 1 m on the ground, a third of the survey's own detail. One zoom deeper would
# take four times the room and nothing on the site would read it.
MAX_ZOOM = 17
# The copies of itself a sheet holds are these many times coarser than the survey (seen
# on the sheets read, 4 December 2026). fetch_sheet stops if a sheet has not the one asked.
COARSER_COPIES = (2, 4, 8, 16, 32)
# WebP quality. Judgement: the same as the satellite picture's. docs/imagery.md has the
# sizes at 70, 80 and 90.
QUALITY = 80

LABEL = "Aerial photo"
# LINZ's own wording for a web application, and the page it asks to be linked to
# (read 4 December 2026). The licensor is named beside it, from the catalogue.
CREDIT = "Sourced from LINZ. CC BY 4.0"
CREDIT_URL = (
    "https://www.linz.govt.nz/products-services/data/licensing-and-using-data/"
    "attributing-elevation-or-aerial-imagery-data"
)
NOTE = (
    "It is no one day, and not the water now: sandbanks and channels move. Only the shore "
    "and the islands were flown, not the middle of the bay."
)


@dataclass
class Built:
    encoded: dict  # {(zoom, x, y): WebP bytes}
    facts: dict


def frame_in_degrees(frame) -> tuple[float, float, float, float]:
    from rasterio.warp import transform_bounds

    return transform_bounds(aerial.CRS, "EPSG:4326", *frame, densify_pts=101)


def read_level(max_zoom: int, survey_m: float, frame=aerial.FRAME) -> float:
    """The detail to keep each sheet at, in metres a pixel, for tiles to max_zoom."""
    _, south, _, north = frame_in_degrees(frame)
    tile_m = tiles.pixel_m(max_zoom, (south + north) / 2)
    return survey_m * aerial.level_for(tile_m, survey_m, COARSER_COPIES)


def fetch(survey: aerial.Survey, names: list[str], folder: Path, pixel_m: float, at_once: int):
    """Keep every sheet named; returns them in name order. Many at once: the catalogue
    is overseas, and from the cluster each connection is slow but they add up."""

    def one(name: str) -> aerial.Sheet:
        path = folder / aerial.kept_name(name, pixel_m)
        if not path.exists():
            entry = survey.items[name]
            picture = aerial.picture_of(aerial.read_item(entry), entry)
            aerial.fetch_sheet(picture, name, folder, pixel_m)
        return aerial.Sheet(name, str(path), aerial.sheet_extent(name))

    with ThreadPoolExecutor(max_workers=at_once) as pool:
        return list(pool.map(one, names))


def build(
    sheets: list[aerial.Sheet],
    pixel_m: float,
    min_zoom: int = MIN_ZOOM,
    max_zoom: int = MAX_ZOOM,
    quality: int = QUALITY,
    workers: int = 1,
    frame=aerial.FRAME,
    block_zoom: int = aerial.BLOCK_ZOOM,
) -> Built:
    """Everything between the kept sheets and what is written. No network."""
    zoom = max(min_zoom, min(block_zoom, max_zoom))
    todo = aerial.blocks(frame, zoom)
    arguments = [(sheets, pixel_m, x, y, zoom, max_zoom, quality, frame) for x, y in todo]
    encoded, top, pixels = {}, {}, 0
    if workers > 1:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            results = pool.map(aerial.block, *zip(*arguments, strict=True))
            for done, ((x, y), result) in enumerate(zip(todo, results, strict=True), 1):
                pixels += keep(encoded, top, (x, y), result)
                print(f"  block {done} of {len(todo)}: {len(encoded):,} tiles", end="\r")
    else:
        for (x, y), args in zip(todo, arguments, strict=True):
            pixels += keep(encoded, top, (x, y), aerial.block(*args))
    if not encoded:
        raise ValueError("no sheet has any picture inside the frame")
    encoded |= aerial.further_out(top, zoom, min_zoom, quality)

    used = [sheet.extent for sheet in sheets]
    box = (
        max(frame[0], min(e[0] for e in used)),
        max(frame[1], min(e[1] for e in used)),
        min(frame[2], max(e[2] for e in used)),
        min(frame[3], max(e[3] for e in used)),
    )
    bounds = frame_in_degrees(box)
    top_m = tiles.pixel_m(max_zoom, (bounds[1] + bounds[3]) / 2)
    by_zoom = {}
    for (z, _, _), data in encoded.items():
        count, size = by_zoom.get(z, (0, 0))
        by_zoom[z] = (count + 1, size + len(data))
    facts = {
        "frame_nztm": list(frame),
        "bounds": [round(value, 5) for value in bounds],
        "min_zoom": min_zoom,
        "max_zoom": max_zoom,
        "pixel_m": round(top_m, 2),
        "km2": round(pixels * top_m**2 / 1e6, 1),
        # Keyed by the zoom as text, as JSON will have it.
        "by_zoom": {
            str(z): {"tiles": n, "bytes": size} for z, (n, size) in sorted(by_zoom.items())
        },
    }
    return Built(encoded, facts)


def keep(encoded: dict, top: dict, where, result) -> int:
    made, tile, pixels = result
    encoded |= made
    if tile is not None:
        top[where] = tile
    return pixels


def manifest(survey, sheets, pixel_m, built, written, digest, quality) -> dict:
    version = digest[:12]
    return {
        "schema": 1,
        "built": dt.date.today().isoformat(),
        "on_trial": True,
        "label": LABEL,
        # The first and last day flown, UTC, as the catalogue gives them. It gives no
        # day for a sheet.
        "flown": list(survey.flown),
        "credit": CREDIT,
        "credit_url": CREDIT_URL,
        "licence": survey.licence,
        "licensor": survey.licensor,
        "note": NOTE,
        "bounds": built.facts["bounds"],
        # A tile's pixel on the ground at the finest zoom.
        "pixel_m": built.facts["pixel_m"],
        "archive": {
            # The version is the start of the SHA-256 and part of the name, so a new
            # build is a new file and the old one is never read as the new.
            "file": f"aerial_{version}.pmtiles",
            "version": version,
            "sha256": digest,
            **written,
            "tile_px": archive.TILE_PX,
            "format": "webp",
            "quality": quality,
        },
        "source": {
            "name": survey.title,
            "id": survey.id,
            "catalogue": aerial.COLLECTION,
            "updated": survey.updated,
            "producer": survey.producer,
            "survey_pixel_m": survey.pixel_m,
            "read_at_pixel_m": pixel_m,
            "sheets": [sheet.name for sheet in sheets],
        },
        "method": {
            "frame_nztm": built.facts["frame_nztm"],
            "km2": built.facts["km2"],
            "resampling": "cubic, from the sheets' own copy at read_at_pixel_m",
            "by_zoom": built.facts["by_zoom"],
        },
    }


def write(survey, sheets, pixel_m, built: Built, out: Path, quality: int = QUALITY) -> dict:
    """Write the archive under its version's name, and the manifest; returns the manifest."""
    out.mkdir(parents=True, exist_ok=True)
    part = out / f".aerial.{os.getpid()}.part"
    try:
        written = archive.write_encoded(
            part,
            built.encoded,
            built.facts["min_zoom"],
            built.facts["max_zoom"],
            built.facts["bounds"],
            f"{CREDIT}. Licensed by {survey.licensor}.",
            "webp",
            kind="baselayer",
        )
        digest = hashlib.sha256()
        with open(part, "rb") as handle:
            while chunk := handle.read(1 << 20):
                digest.update(chunk)
        made = manifest(survey, sheets, pixel_m, built, written, digest.hexdigest(), quality)
        part.replace(out / made["archive"]["file"])
    finally:
        part.unlink(missing_ok=True)
    publish.write_json(out / "aerial.json", made)
    return made


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--raw", type=Path, default=ROOT / "data" / "aerial" / "raw")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "aerial" / "build")
    parser.add_argument("--sheets", nargs="+", help="only these sheets, for a trial")
    parser.add_argument("--min-zoom", type=int, default=MIN_ZOOM)
    parser.add_argument("--max-zoom", type=int, default=MAX_ZOOM)
    parser.add_argument("--quality", type=int, default=QUALITY, help="WebP quality, 1 to 100")
    parser.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    parser.add_argument("--fetch-at-once", type=int, default=16, help="sheets fetched at a time")
    parser.add_argument("--fetch-only", action="store_true", help="keep the sheets and stop")
    args = parser.parse_args()
    started = time.monotonic()
    try:
        print(f"reading {aerial.COLLECTION} ...")
        survey = aerial.read_survey(json.loads(aerial.get(aerial.COLLECTION)), aerial.COLLECTION)
        names = aerial.in_frame(survey.items)
        if args.sheets:
            missing = sorted(set(args.sheets) - set(names))
            if missing:
                raise ValueError(f"not sheets of this survey in the frame: {', '.join(missing)}")
            names = sorted(args.sheets)
        pixel_m = read_level(args.max_zoom, survey.pixel_m)
        print(
            f"{survey.title}: {survey.licence}, licensor {survey.licensor}; "
            f"{len(names)} sheets, kept at {pixel_m:g} m a pixel in {args.raw}"
        )
        sheets = fetch(survey, names, args.raw, pixel_m, args.fetch_at_once)
        fetched = time.monotonic()
        kept = sum(Path(sheet.path).stat().st_size for sheet in sheets)
        print(f"sheets: {kept / 1e6:,.0f} MB kept, {fetched - started:.0f} s")
        if args.fetch_only:
            return 0
        print(f"tiles, zoom {args.min_zoom} to {args.max_zoom}, {args.workers} at once ...")
        built = build(sheets, pixel_m, args.min_zoom, args.max_zoom, args.quality, args.workers)
        made = write(survey, sheets, pixel_m, built, args.out, args.quality)
    except (OSError, ValueError, KeyError) as error:
        print(f"Stopped: {error}", file=sys.stderr)
        return 2
    a = made["archive"]
    print(" " * 60, end="\r")
    for zoom, level in built.facts["by_zoom"].items():
        print(f"  zoom {zoom}: {level['tiles']:,} tiles, {level['bytes'] / 1e6:.1f} MB")
    print(
        f"{args.out / a['file']}: {a['bytes'] / 1e6:.1f} MB, {a['tiles']:,} tiles, zoom "
        f"{a['min_zoom']} to {a['max_zoom']} ({made['pixel_m']} m to a pixel), WebP quality "
        f"{a['quality']}, {made['method']['km2']} km² of picture"
    )
    print(f"sha256 {a['sha256']}")
    print(f"credit: {made['credit']}; licensor {made['licensor']}")
    print(f"built in {time.monotonic() - fetched:.0f} s, after {fetched - started:.0f} s fetching")
    return 0


if __name__ == "__main__":
    sys.exit(main())
