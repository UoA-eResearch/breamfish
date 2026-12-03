#!/usr/bin/env python3
"""Build the satellite picture the map can show, from the PlanetScope pictures of one pass.

Run by hand from the repo root, with the folder scripts/planet_order.py fetched an order
into (it holds one *_AnalyticMS_SR_8b_*.tif and one *_metadata.json for each picture):

    uv run python scripts/build_imagery.py data/planet/raw/ORDER/PSScene

It needs no key and fetches nothing. It writes

    web/public/tiles/imagery.pmtiles    the picture as map tiles
    web/public/imagery/manifest.json    when it was taken, the credit, how it was made

Review the two and commit them together. The files it reads are Planet's and are never
committed: only what is made from them. The method is described in docs/imagery.md.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from imagery import mosaic, tiles, tone  # noqa: E402
from seabed import publish  # noqa: E402
from seabed import tiles as archive  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

# The bands of an eight-band PlanetScope picture that are read, by their place in the
# file: red, green and blue for the picture, near infrared to tell water from land.
RED, GREEN, BLUE, NEAR_INFRARED = 6, 4, 2, 8
BAND_NAMES = {RED: "red", GREEN: "green", BLUE: "blue", NEAR_INFRARED: "nir"}
# Water takes in near infrared and land throws it back. Below this reflectance (in the
# files' ten-thousandths) a pixel is taken as water when the steps are levelled.
# Judgement: open water here reads 30 to 300, pasture and bush 2,000 to 5,000.
WATER_BELOW = 600.0

# The map's widest view (its zoom 8) is drawn from zoom 9, like the relief.
MIN_ZOOM = 9
# WebP quality. Judgement: 80 keeps the texture of the water; docs/imagery.md has the sizes.
QUALITY = 80

ARCHIVE = "imagery.pmtiles"
LABEL = "Satellite picture"
# The two lines the plan's terms ask for (their section 5, as the owner read it and passed
# it on, 3 December 2026). The first goes on or beside the picture, with the year it was
# taken; the second goes among the site's sources. The terms write the second year only
# as "20xx": the year the picture was taken is used there too (judgement).
CREDIT = "Imagery © {year} Planet Labs"
CREDIT_URL = "https://www.planet.com"
CITATION = (
    "Planet Team ({year}). Planet Application Program Interface: In Space for Life on "
    "Earth. San Francisco, CA. https://api.planet.com."
)
NOTE = (
    "One moment, not the water now. Sandbanks and channels move, and the bright and dark "
    "streaks on open water are sunlight on the surface, not the bottom."
)


# --- Reading ------------------------------------------------------------------------------


@dataclass
class Pass:
    """The pictures of one pass, on one pixel grid."""

    scenes: list[mosaic.Scene]
    shape: tuple[int, int]
    transform: object  # the affine of the joined picture
    crs: object
    pixel_m: float
    taken: list[dt.datetime]  # when each picture was taken, UTC
    properties: list[dict]  # Planet's own description of each


def read_pass(folder: Path) -> Pass:
    """Read every picture in a folder. They must share a projection and a pixel grid."""
    import rasterio
    from rasterio.transform import from_origin

    paths = sorted(folder.glob("*_AnalyticMS_SR_8b*.tif"))
    if not paths:
        raise FileNotFoundError(f"no *_AnalyticMS_SR_8b*.tif in {folder}")
    read = []
    for path in paths:
        scene_id = path.name.split("_3B_")[0]
        with rasterio.open(path) as source:
            names = tuple(source.descriptions)
            for band, name in BAND_NAMES.items():
                if names[band - 1] != name:
                    raise ValueError(f"{path.name}: band {band} is {names[band - 1]}, not {name}")
            bands = source.read([RED, GREEN, BLUE, NEAR_INFRARED])
            read.append((scene_id, source.crs, source.transform, bands))
        print(f"  {path.name}: {bands.shape[2]} by {bands.shape[1]} pixels")
    crs, first = read[0][1], read[0][2]
    size = first.a
    for scene_id, other, transform, _ in read:
        if other != crs or transform.a != size or transform.e != -size or transform.b:
            raise ValueError(f"{scene_id} is not on the grid of {read[0][0]}")
    west = min(t.c for _, _, t, _ in read)
    north = max(t.f for _, _, t, _ in read)
    scenes, east, south = [], west, north
    for scene_id, _, transform, bands in read:
        col, row = (transform.c - west) / size, (north - transform.f) / size
        if col != round(col) or row != round(row):
            raise ValueError(f"{scene_id} is shifted by part of a pixel from {read[0][0]}")
        scenes.append(mosaic.Scene(scene_id, round(row), round(col), bands))
        east = max(east, transform.c + size * bands.shape[2])
        south = min(south, transform.f - size * bands.shape[1])
    properties = [described(folder, scene.id) for scene in scenes]
    return Pass(
        scenes=scenes,
        shape=(round((north - south) / size), round((east - west) / size)),
        transform=from_origin(west, north, size, size),
        crs=crs,
        pixel_m=size,
        taken=[dt.datetime.fromisoformat(p["acquired"]) for p in properties],
        properties=properties,
    )


def described(folder: Path, scene_id: str) -> dict:
    path = folder / f"{scene_id}_metadata.json"
    if not path.exists():
        raise FileNotFoundError(f"{path.name} is not beside its picture: it says when it was taken")
    return json.loads(path.read_text())["properties"]


# --- The build ----------------------------------------------------------------------------


@dataclass
class Built:
    levels: dict  # {zoom: {(x, y): tile}}
    facts: dict


def build(sky: Pass, max_zoom: int | None = None) -> Built:
    """Everything between the pictures and what is written. No network, no files."""
    print("joining ...")
    joined, valid = mosaic.blend(sky.scenes, sky.shape)
    water = valid & (joined[3] < WATER_BELOW)
    lines = mosaic.edges(sky.scenes, valid)
    print(f"levelling across {len(lines)} lines ...")
    steps = mosaic.level(joined[:3], water, lines)
    for step in steps:
        step["band"] = ("red", "green", "blue")[step["band"]]
    picture = tone.stretch(joined[:3], valid)

    from rasterio.transform import array_bounds
    from rasterio.warp import transform_bounds

    bounds = transform_bounds(
        sky.crs, "EPSG:4326", *array_bounds(*sky.shape, sky.transform), densify_pts=101
    )
    finest = tiles.finest_zoom(sky.pixel_m, (bounds[1] + bounds[3]) / 2)
    top = finest if max_zoom is None else min(max_zoom, finest)
    print(f"tiles, zoom {MIN_ZOOM} to {top} ...")
    levels = tiles.pyramid(picture, sky.transform, sky.crs, MIN_ZOOM, top)
    facts = {
        "bounds": [round(value, 5) for value in bounds],
        "km2": round(float(valid.sum()) * sky.pixel_m**2 / 1e6, 1),
        "water_km2": round(float(water.sum()) * sky.pixel_m**2 / 1e6, 1),
        "finest_zoom": finest,
        "pixel_m_at_top_zoom": round(tiles.pixel_m(top, (bounds[1] + bounds[3]) / 2), 2),
        "edges": [
            {"scene": line.scene, "edge": line.side, "slope": round(line.slope, 4)}
            for line in lines
        ],
        "steps": steps,
    }
    return Built(levels, facts)


# --- Writing ------------------------------------------------------------------------------


def manifest(sky: Pass, built: Built, written: dict, version: str, quality: int) -> dict:
    taken = sorted(sky.taken)[len(sky.taken) // 2]
    credit = CREDIT.format(year=taken.year)
    clear = min(p.get("clear_percent", 0) for p in sky.properties)
    return {
        "schema": 1,
        "built": dt.date.today().isoformat(),
        "on_trial": True,
        "label": LABEL,
        # UTC, like every time in the site's data. The map shows it in New Zealand time.
        "taken": taken.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "credit": credit,
        "credit_url": CREDIT_URL,
        "citation": CITATION.format(year=taken.year),
        "note": NOTE,
        "bounds": built.facts["bounds"],
        "pixel_m": sky.pixel_m,
        "archive": {
            "url": f"/tiles/{ARCHIVE}",
            # Part of the address the map asks for, so that a rebuilt archive is never
            # read through a cached piece of the one before it.
            "version": version,
            **written,
            "tile_px": archive.TILE_PX,
            "format": "webp",
            "quality": quality,
        },
        "source": {
            "name": "PlanetScope surface reflectance, 3 m, eight bands",
            "instrument": sorted({p.get("instrument", "") for p in sky.properties}),
            "scenes": [scene.id for scene in sky.scenes],
            "clear_percent": clear,
            "sun_elevation_deg": sky.properties[0].get("sun_elevation"),
            "licence": "Planet Education and Research Program, non-commercial. "
            "The pictures themselves are not published here.",
        },
        "method": {
            "bands": {"red": RED, "green": GREEN, "blue": BLUE, "water_from": NEAR_INFRARED},
            "water_below_reflectance": WATER_BELOW / 1e4,
            "stretch": {
                "curve": "asinh of the mean of red, green and blue; colours scaled with it",
                "bend_reflectance": tone.BEND / 1e4,
                "white_reflectance": tone.WHITE / 1e4,
                "colour": tone.COLOUR,
            },
            "km2": built.facts["km2"],
            "water_km2": built.facts["water_km2"],
            "pixel_m_at_top_zoom": built.facts["pixel_m_at_top_zoom"],
            "joins": built.facts["edges"],
            # Reflectance in ten-thousandths, as in Planet's files.
            "steps_levelled": built.facts["steps"],
        },
    }


def write(sky: Pass, built: Built, tiles_dir: Path, out: Path, quality: int = QUALITY) -> dict:
    """Write the archive and the manifest; returns the manifest."""
    taken = sorted(sky.taken)[len(sky.taken) // 2]
    encoded = tiles.encode(built.levels, quality)
    written = archive.write_encoded(
        tiles_dir / ARCHIVE,
        encoded,
        min(built.levels),
        max(built.levels),
        built.facts["bounds"],
        CREDIT.format(year=taken.year),
        "webp",
        kind="baselayer",
    )
    version = hashlib.sha256((tiles_dir / ARCHIVE).read_bytes()).hexdigest()[:12]
    made = manifest(sky, built, written, version, quality)
    out.mkdir(parents=True, exist_ok=True)
    publish.write_json(out / "manifest.json", made)
    return made


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("folder", type=Path, help="the folder of pictures an order was fetched to")
    parser.add_argument("--tiles", type=Path, default=ROOT / "web" / "public" / "tiles")
    parser.add_argument("--out", type=Path, default=ROOT / "web" / "public" / "imagery")
    parser.add_argument("--max-zoom", type=int, help="stop short of the picture's own detail")
    parser.add_argument("--quality", type=int, default=QUALITY, help="WebP quality, 1 to 100")
    args = parser.parse_args()
    try:
        print(f"reading {args.folder} ...")
        sky = read_pass(args.folder)
    except (FileNotFoundError, ValueError) as error:
        print(f"Stopped: {error}", file=sys.stderr)
        return 2
    built = build(sky, args.max_zoom)
    made = write(sky, built, args.tiles, args.out, args.quality)
    for step in built.facts["steps"]:
        print(
            f"  levelled a step of up to {step['largest_step']:.0f} in {step['band']}, "
            f"{step['rows_from_edge']} rows from the {step['edge']} of {step['scene']}"
        )
    a = made["archive"]
    print(
        f"{a['url']}: {a['bytes'] / 1e6:.1f} MB, {a['tiles']:,} tiles, zoom {a['min_zoom']} to "
        f"{a['max_zoom']} ({made['method']['pixel_m_at_top_zoom']} m to a pixel), "
        f"WebP quality {a['quality']}"
    )
    print(f"taken {made['taken']}; credit: {made['credit']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
