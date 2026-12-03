#!/usr/bin/env python3
"""A trial: count the boats in one day's PlanetScope pictures of the bay.

    uv run python scripts/planet_boats.py land LAND.tif ORDER_DIR ORDER_DIR ...
    uv run python scripts/planet_boats.py scan ORDER_DIR OUT_DIR --land LAND.tif
    uv run python scripts/planet_boats.py judge OUT_DIR --other-days OUT_DIR OUT_DIR ...
    uv run python scripts/planet_boats.py sheet OUT_DIR --sample 60
    uv run python scripts/planet_boats.py compare OUT_DIR
    uv run python scripts/planet_boats.py tide TIDES.csv 2026-01-10T22:52:29Z

`land` reads several days' pictures and writes the land file: where the land is, and
which banks the tide covers (build_land()). `scan` reads every eight-band picture in
ORDER_DIR (data/planet/raw/<order>/PSScene), finds what might be boats, judges each
one, and writes OUT_DIR/candidates.json and a small colour picture of each under
OUT_DIR/chips/. Without --land it takes the land from the day's own pictures, which
fails on a day of sun glint. `judge` judges a scan's candidates again after a rule
has changed, without reading the pictures. With --other-days, `scan` and `judge` also
drop what other days show to be a rock (fixed()); without it that check is not made,
and a `judge` without it undoes one made before. `sheet` lays a random sample of the
kept and of the dropped candidates out as two sheets of pictures, for judging by eye.
`compare` sets the boats against the Sentinel-2 layer's squares. `tide` says where a
moment fell in the tide at Marsden Point, from one of LINZ's yearly tables (the
pipeline keeps this year's in data/cache/).

OUT_DIR and LAND.tif belong under data/planet/, which git ignores: what is cut from
an order is not for this repo (docs/boats.md, "Counting boats in the 3 m pictures").

It follows the Sentinel-2 count (the cluster repository's boats-scan.py and
boats-map.py), changed for pixels of 3 m instead of 10 m:

  water      Planet's pictures come with a cloud mask but no map of water. In one
             picture, land is what is brighter than LAND_NIR in near-infrared over
             more than LAND_PX pixels. Sun glint is that bright too, so the land file
             is made from several days: land is what every day shows as land.
  shore      SHORE_M from land, not 200 m: a mixed pixel is 3 m wide, not 10 m, and
             boats moor and anchor close in.
  spots      brighter than the water within about 100 m, by SEED_SIGMA times how much
             that water varies and never less than SEED_FLOOR. The Sentinel-2 count
             used one figure for the whole scene; here sun glint and slicks change
             the water from one part of a picture to the next.
  judge      at 10 m a boat is a pixel or two and a vision model looked at each
             picture. At 3 m a boat has a size and a shape, and the rules in judge()
             and rough() are enough for a trial. They were set by looking at
             pictures of the candidates (docs/boats.md).
  rest       a boat with a wake longer than WAKE_M, or whose bright spot sits in a
             different place in bands taken a moment apart, is under way. The rest
             are at rest or moving too slowly to tell.
  fixed      a rock awash is white water one day and bare rock another. A spot where
             other days' counts dropped ground is fixed, not a boat. This needs
             the counts of several days of the same place.
  once       pictures of one pass overlap. A place is searched in the first picture
             that covers it, and a spot within SAME_M of one already found in
             another picture is the same boat.

Every figure below is a judgement. The first were made on the pass of 11 January
2026; those for glint, surf, rough water and wakes were changed after four more days
(docs/boats.md, "The count mended"), so no day here is a test on fresh pictures.
numpy, scipy and rasterio are in the dev group.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The box the pictures were ordered for (BOX in scripts/planet_order.py).
ORDER_BOX = (174.42, -36.00, 174.64, -35.80)

REFLECTANCE = 1e-4  # stored numbers to surface reflectance (the pictures' own metadata)
PX_M = 3.0
BANDS = ("coastal_blue", "blue", "green_i", "green", "yellow", "red", "rededge", "nir")
NIR, RED, GREEN, BLUE = 7, 5, 3, 1

# Water and shore.
LAND_NIR = 0.06  # water is darker than this in near-infrared, on a day without sun glint
LAND_PX = 400  # 3,600 m2: larger than any boat this is meant to count
SHORE_M = 30
LAND, WATER, DRIES, UNSEEN = 1, 0, 2, 255  # what the land file holds
CLEAN_SHARE = 0.03  # see build_land()

# Spots.
BLOCK_PX = 32  # the water around a spot is judged in blocks of about 100 m
SEED_FLOOR = 0.02
SEED_SIGMA = 6.0
GROW_FLOOR = 0.008
GROW_SIGMA = 3.0
MAX_PX = 1500  # a spot larger than this is a ship, a slick edge or surf, not a boat

# The judge.
MIN_PX = 3  # 27 m2
GROUND_WHITE = 1.0  # see judge()
GLINT_WHITE = 1.3
HULL_PX = 30  # 270 m2: the bright middle of a boat, blurred by the camera, is no larger
SURF_M = 75  # see judge()
ROUGH_M = 1000  # see rough()
ROUGH_COUNT = 20
ROUGH_SHORE_M = 100
FIXED_M = 30.0  # see fixed()
FIXED_DAYS = 2

# At rest or under way.
WAKE_M = 30.0
WAKE_RATIO = 1.8
SHIFT_M = 3.0  # how far the spot moves between the first and last band; see band_shift()
# The order the bands are taken in, as places in BANDS: blue first, coastal blue last.
# Measured here, not read from Planet: on 11 January 2026 every boat with a wake had its
# bright spot strung out along its track in this order, green ahead of red and blue.
TIME_ORDER = (1, 5, 2, 3, 4, 6, 7, 0)

SAME_M = 30.0  # two pictures of a pass are about 2 s apart: a fast boat moves 20 m

CHIP_PX = 64  # 192 m across
CHIP_ZOOM = 4
MOORING_NEAR_M = 150
MOORING_COUNT = 5


# ---- pure parts ------------------------------------------------------------------


def judge(c: dict) -> tuple[bool, str]:
    """Whether a candidate is counted as a boat, and why not if it is not.

    The checks, in order, with what each one is for:
      small   fewer than MIN_PX pixels. The Sentinel-2 count's check, kept; at 3 m
              nothing found on 11 January 2026 was this small.
      shore   the middle of the spot is within SHORE_M of land. A spot is looked for
              only further out than that, but one that starts there can reach in to
              the shore: rocks at the foot of a cliff, a wave breaking on a beach.
      ground  the spot stands out no more in the visible bands than in near-infrared
              (white under GROUND_WHITE). Rock, sand, shell banks and plants are like
              that; white paint and white water stand out more in the visible. It
              also drops a boat with a red or dark top.
      glint   barely brighter in the visible bands than in near-infrared (under
              GLINT_WHITE, as a mirror of the sun is), and with no small bright
              middle (more than HULL_PX pixels at half its peak or more): sunlight
              off ruffled water. Until the second run this also asked for the spot
              to be dim; the patches of 6 November 2025 were not.
      surf    within SURF_M of land, and long (WAKE_M or more) or sitting in a
              different place from band to band. A wave breaking on a beach is both.
              So is a boat making a wake that close in, which is rare, and a large
              vessel lying at a wharf, which this drops.

    Two more checks need more than the one candidate: rough() the day's other
    candidates, and fixed() other days' counts. The
    Sentinel-2 count's other checks have no like here yet. Its near-infrared floor is
    the floor the spots are found at (SEED_FLOOR). Its cloud check has none: Planet's
    cloud mask calls some wakes cloud and misses some small clouds. Its check for fixed
    things needs many days.
    """
    if c["px"] < MIN_PX:
        return False, "small"
    if c["shore_m"] < SHORE_M:
        return False, "shore"
    if c["white"] < GROUND_WHITE:
        return False, "ground"
    if c["white"] < GLINT_WHITE and c["core_px"] > HULL_PX:
        return False, "glint"
    if c["shore_m"] < SURF_M and (c["length_m"] >= WAKE_M or c["shift_m"] >= SHIFT_M):
        return False, "surf"
    return True, ""


def rough(places: list[tuple[float, float]], glints: list[tuple[float, float]]) -> list[bool]:
    """Which places lie in water too ruffled to tell a boat from glint.

    glints are the places of the spots already dropped as ground or glint and more
    than ROUGH_SHORE_M from land: out there they are sunlight on rough water, not
    rock. A place with ROUGH_COUNT or more of them within ROUGH_M is rough. Both
    figures were set on two days and are no more than that: on 6 November 2025 the
    patches of glint that judge() let through had 29 or more such neighbours, and on
    7 December 2025, when the whole bay shone, no boat had more than 12. A first try
    (5 within 500 m) took a mooring field's dark-hulled boats for glint and dropped
    nine boats beside them. This is the Sentinel-2 count's rough-sea check.
    """
    return [
        sum(1 for gx, gy in glints if math.hypot(gx - x, gy - y) <= ROUGH_M) >= ROUGH_COUNT
        for x, y in places
    ]


def fixed(
    places: list[tuple[float, float]], grounds: list[list[tuple[float, float]]]
) -> list[bool]:
    """Which places hold something that does not move from day to day: a rock, not a boat.

    grounds has one list for each other day: the places of the spots that day's count
    dropped as ground. A place within FIXED_M of such a spot on FIXED_DAYS or more of
    those days is fixed. Three rocks off Ocean Beach showed the need: bare rock on most
    days and dropped as ground, white water near high water and kept as boats.
    A boat on a mooring is in one place day after day too, but it is white every day
    and is never dropped as ground. One day is not enough, because a boat can lie where
    another day had a patch of glint. Over the six days held, two days dropped five
    false boats and no boat; the figures were set on those days and tested on none.
    This is the Sentinel-2 count's check for fixed things.
    """
    return [
        sum(any(math.hypot(gx - x, gy - y) <= FIXED_M for gx, gy in day) for day in grounds)
        >= FIXED_DAYS
        for x, y in places
    ]


def moving(c: dict) -> str:
    """Whether a boat is "under way" or at "rest": by its wake, or its shift between bands."""
    wake = c["length_m"] >= WAKE_M and c["length_m"] >= WAKE_RATIO * c["width_m"]
    return "under way" if wake or c["shift_m"] >= SHIFT_M else "rest"


def band_shift(centres: list, lifts: list[float]) -> float:
    """How far a spot moved between the first band taken and the last, in pixels.

    The eight bands of one PlanetScope picture are not taken at the same instant, so
    something moving sits in a slightly different place in each. centres holds the
    (row, col) of the spot in each band, in the order of BANDS, or None; lifts how far
    it stands above the water in each. A straight line is fitted through the places
    against the order the bands were taken in (TIME_ORDER), which steadies the answer
    against one band's noise. Bands where the spot barely shows are left out, and with
    fewer than five left the answer is 0: not enough to say it moved. A fast boat's
    answer comes out short, because find_spots looks for each band's spot only within
    two pixels of the near-infrared one; it is still far over SHIFT_M.
    """
    points = [
        (t, centres[b])
        for t, b in enumerate(TIME_ORDER)
        if centres[b] is not None and lifts[b] >= GROW_FLOOR
    ]
    if len(points) < 5:
        return 0.0
    mean_t = sum(t for t, _ in points) / len(points)
    spread = sum((t - mean_t) ** 2 for t, _ in points)
    slopes = []
    for axis in (0, 1):
        mean_v = sum(c[axis] for _, c in points) / len(points)
        slopes.append(sum((t - mean_t) * (c[axis] - mean_v) for t, c in points) / spread)
    return math.hypot(*slopes) * (len(TIME_ORDER) - 1)


def shape(rows: list[float], cols: list[float]) -> tuple[float, float]:
    """Length and width in metres of a spot from the pixels it covers.

    The spread along the spot's long and short directions, taken as a rectangle of
    the same spread: one pixel gives 3 m by 3 m, a straight line of n gives 3n by 3.
    """
    n = len(rows)
    mr, mc = sum(rows) / n, sum(cols) / n
    srr = sum((r - mr) ** 2 for r in rows) / n + 1 / 12
    scc = sum((c - mc) ** 2 for c in cols) / n + 1 / 12
    src = sum((r - mr) * (c - mc) for r, c in zip(rows, cols, strict=True)) / n
    half = (srr + scc) / 2
    root = math.sqrt(max(((srr - scc) / 2) ** 2 + src**2, 0.0))
    return (
        round(PX_M * math.sqrt(12 * (half + root)), 1),
        round(PX_M * math.sqrt(12 * max(half - root, 0.0)), 1),
    )


def groups(points: list[tuple[float, float]], reach_m: float) -> list[int]:
    """Points chained together by gaps of reach_m or less: a group number for each."""
    label = [-1] * len(points)
    current = 0
    for start in range(len(points)):
        if label[start] >= 0:
            continue
        label[start] = current
        stack = [start]
        while stack:
            i = stack.pop()
            for j in range(len(points)):
                if (
                    label[j] < 0
                    and math.hypot(points[i][0] - points[j][0], points[i][1] - points[j][1])
                    <= reach_m
                ):
                    label[j] = current
                    stack.append(j)
        current += 1
    return label


def mooring_fields(points: list[tuple[float, float]]) -> list[bool]:
    """Which boats at rest sit in a field of MOORING_COUNT or more, MOORING_NEAR_M apart.

    One day cannot show what stays put, which is how the Sentinel-2 count finds
    moorings. A crowd of boats at rest close together is the best one picture can do.
    """
    label = groups(points, MOORING_NEAR_M)
    sizes: dict[int, int] = {}
    for g in label:
        sizes[g] = sizes.get(g, 0) + 1
    return [sizes[g] >= MOORING_COUNT for g in label]


def tide_stage(events: list[dict], when) -> dict:
    """Where a moment falls between the tides either side of it at Marsden Point.

    events are what breamfish.sources.linz_tides.parse_csv gives, labelled by
    breamfish.tides.label_high_low. Returns the height and the rate by the site's own
    tide curve, whether the tide was rising or falling, the hours since the last turn
    and until the next, and the hours from the nearest high water (negative before it).
    """
    from breamfish import tides

    pair = tides.bracket(events, when)
    if pair is None:
        raise ValueError("the tide table does not cover that moment")
    before, after = pair
    since = (when - before["t"]).total_seconds() / 3600
    until = (after["t"] - when).total_seconds() / 3600
    from_high = since if before["type"] == "high" else -until
    return {
        "height_m": round(tides.height_at(events, when), 2),
        "rate_m_per_hour": round(tides.rate_at(events, when), 2),
        "state": "rising" if after["h"] > before["h"] else "falling",
        "hours_since_turn": round(since, 2),
        "hours_to_turn": round(until, 2),
        "hours_from_high": round(from_high, 2),
        "range_m": round(abs(after["h"] - before["h"]), 2),
        "last": {"type": before["type"], "t": before["t"].isoformat(), "h": before["h"]},
        "next": {"type": after["type"], "t": after["t"].isoformat(), "h": after["h"]},
    }


def in_ring(lon: float, lat: float, ring: list) -> bool:
    """Whether a point is inside a closed ring of [lon, lat] corners."""
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:], strict=False):
        if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def against_squares(boats: list[dict], squares: list[dict], box: tuple) -> dict:
    """Set one day's boats against the Sentinel-2 layer's 1 km squares.

    squares are the features of web/public/boats/boats.geojson; box is (west, south,
    east, north), and only squares whose middle is inside it are compared. Returns how
    many boats, at rest and under way, fall in squares the layer leaves out as fixed,
    in squares it counts, and where it has no square at all; and how many boats the
    layer sees in the box's counted squares on one pass, on average.
    """
    rings = []
    for feature in squares:
        ring = feature["geometry"]["coordinates"][0]
        cx = sum(p[0] for p in ring[:4]) / 4
        cy = sum(p[1] for p in ring[:4]) / 4
        if box[0] <= cx <= box[2] and box[1] <= cy <= box[3]:
            rings.append((ring, feature["properties"]))
    out = {
        place: {"rest": 0, "under way": 0}
        for place in ("fixed", "counted", "counted, none seen by Sentinel-2", "no square")
    }
    for boat in boats:
        place = "no square"
        for ring, props in rings:
            if in_ring(boat["lon"], boat["lat"], ring):
                place = "fixed" if props["fixed"] else "counted"
                if place == "counted" and props["all_boats"] == 0:
                    out["counted, none seen by Sentinel-2"][boat["state"]] += 1
                break
        out[place][boat["state"]] += 1
    per_pass = {
        group: round(
            sum(
                p[f"{group}_boats"] / p[f"{group}_seen"]
                for _, p in rings
                if not p["fixed"] and p[f"{group}_seen"]
            ),
            1,
        )
        for group in ("all", "weekend", "weekday")
    }
    return {
        "squares": len(rings),
        "fixed_squares": sum(1 for _, p in rings if p["fixed"]),
        "boats": out,
        "sentinel2_boats_per_pass_in_counted_squares": per_pass,
    }


# ---- reading the pictures --------------------------------------------------------


def large_and_bright(nir, valid):
    """Land as one picture shows it: brighter than LAND_NIR over more than LAND_PX pixels."""
    import numpy as np
    from scipy import ndimage

    bright = valid & (nir >= LAND_NIR)
    lab, n = ndimage.label(bright, structure=np.ones((3, 3)))
    sizes = ndimage.sum(bright, lab, range(1, n + 1)) if n else np.array([])
    return np.isin(lab, np.nonzero(sizes > LAND_PX)[0] + 1)


def water_and_shore(nir, valid, known=None):
    """(water, open water, distance to land) for one picture.

    known is the land file's word on each pixel (LAND, DRIES, WATER or UNSEEN), or None
    when there is no land file. With it, land is LAND, and DRIES where this picture
    shows land too. Without it, and where it is UNSEEN, land is what this picture shows:
    see the module's notes on water and shore.
    """
    import numpy as np
    from scipy import ndimage

    land = large_and_bright(nir, valid)
    if known is not None:
        land = np.where(known == UNSEEN, land, (known == LAND) | ((known == DRIES) & land))
    water = valid & ~land
    # Distance to land, and to the edge of the picture, where nothing can be judged.
    far = ndimage.distance_transform_edt(~land) * PX_M
    inside = ndimage.binary_erosion(valid, iterations=BLOCK_PX // 2)
    return water, water & inside & (far >= SHORE_M), far


def build_land(order_dirs: list[Path], out_path: Path) -> dict:
    """Write the land file from several days' pictures, and say what went into it.

    Sun glint can make a whole bay brighter than LAND_NIR on one day, and that day's
    picture then takes the sea for land. Land is bright in near-infrared every day;
    water is dark on any day without glint. Each folder is one day. A pixel is

      LAND    if it was at LAND_NIR or over on every day that saw it, over more than
              LAND_PX pixels together;
      DRIES   if it is not LAND but one of the days without glint shows it as land:
              a bank or a beach that the tide covers on another day;
      WATER   otherwise.

    A day is without glint if under CLEAN_SHARE of what is not LAND looks like land on
    it. On the five days this was set on, the share was 1.3% and 1.5% (the second at
    low water, with the banks dry) on the two days the eye calls clean, and 4.4%, 8.4%
    and 72% on the others. scan takes DRIES for land only where the picture in hand shows
    it as land too. The file is made from ordered pictures: keep it under data/planet/.
    """
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.warp import Resampling, reproject

    days = [sorted(d.glob("*_AnalyticMS_SR_8b_*.tif")) for d in order_dirs]
    paths = [p for day in days for p in day]
    if not paths or not all(days):
        raise SystemExit("a folder has no eight-band pictures")
    with rasterio.open(paths[0]) as first:
        crs = first.crs
    west = south = math.inf
    east = north = -math.inf
    for path in paths:
        with rasterio.open(path) as src:
            if src.crs != crs:
                raise SystemExit(f"{path.name} is on another projection")
            west, south = min(west, src.bounds.left), min(south, src.bounds.bottom)
            east, north = max(east, src.bounds.right), max(north, src.bounds.top)
    width, height = math.ceil((east - west) / PX_M), math.ceil((north - south) / PX_M)
    transform = from_origin(west, north, PX_M, PX_M)

    mosaics = []  # one near-infrared picture a day, 0 where the day saw nothing
    for day in days:
        mosaic = np.zeros((height, width), np.uint16)
        for path in day:
            seen = np.zeros((height, width), np.uint16)
            with rasterio.open(path) as src:
                reproject(
                    rasterio.band(src, NIR + 1),
                    seen,
                    dst_transform=transform,
                    dst_crs=crs,
                    resampling=Resampling.nearest,
                )
            mosaic = np.where(mosaic == 0, seen, mosaic)
        mosaics.append(mosaic)
    darkest = np.zeros((height, width), np.uint16)
    for mosaic in mosaics:
        darkest = np.where((mosaic > 0) & ((darkest == 0) | (mosaic < darkest)), mosaic, darkest)
    valid = darkest > 0
    land = large_and_bright(darkest * REFLECTANCE, valid)

    dries = np.zeros_like(land)
    about_days = []
    for folder, mosaic in zip(order_dirs, mosaics, strict=True):
        seen = mosaic > 0
        shows = large_and_bright(mosaic * REFLECTANCE, seen) & ~land
        share = float(shows.sum()) / max(int((seen & ~land).sum()), 1)
        clean = share < CLEAN_SHARE
        if clean:
            dries |= shows
        about_days.append({"folder": str(folder), "share": round(share, 3), "clean": clean})

    out = np.full((height, width), UNSEEN, np.uint8)
    out[valid] = WATER
    out[dries] = DRIES
    out[land] = LAND
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        out_path,
        "w",
        driver="GTiff",
        width=width,
        height=height,
        count=1,
        dtype="uint8",
        crs=crs,
        transform=transform,
        nodata=UNSEEN,
        compress="deflate",
    ) as dst:
        dst.write(out, 1)
    square_km = PX_M**2 / 1e6
    return {
        "days": about_days,
        "land_km2": round(float(land.sum()) * square_km, 1),
        "dries_km2": round(float(dries.sum()) * square_km, 1),
        "water_km2": round(float((valid & ~land & ~dries).sum()) * square_km, 1),
    }


def background(nir, water):
    """The water's near-infrared level and its variation, block by block, as full grids."""
    import numpy as np
    from scipy import ndimage

    h, w = nir.shape
    bh, bw = math.ceil(h / BLOCK_PX), math.ceil(w / BLOCK_PX)
    padded = np.full((bh * BLOCK_PX, bw * BLOCK_PX), np.nan, np.float32)
    padded[:h, :w] = np.where(water, nir, np.nan)
    blocks = padded.reshape(bh, BLOCK_PX, bw, BLOCK_PX).transpose(0, 2, 1, 3).reshape(bh, bw, -1)
    enough = np.isfinite(blocks).mean(axis=2) >= 0.25
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        level = np.nanmedian(blocks, axis=2)
        spread = 1.4826 * np.nanmedian(np.abs(blocks - level[:, :, None]), axis=2)
    level[~enough] = np.nan
    spread[~enough] = np.nan
    if not enough.any():
        return np.zeros_like(nir), np.full_like(nir, np.inf)
    # Blocks without enough water take the nearest block's figures.
    nearest = ndimage.distance_transform_edt(~enough, return_distances=False, return_indices=True)
    level, spread = level[tuple(nearest)], spread[tuple(nearest)]
    # A wake can fill a block: take the middle of each block and its neighbours.
    level = ndimage.median_filter(level, size=3, mode="nearest")
    spread = ndimage.median_filter(spread, size=3, mode="nearest")
    zoom = (bh * BLOCK_PX / bh, bw * BLOCK_PX / bw)
    full_level = ndimage.zoom(level, zoom, order=1, mode="nearest", grid_mode=True)[:h, :w]
    full_spread = ndimage.zoom(spread, zoom, order=1, mode="nearest", grid_mode=True)[:h, :w]
    return full_level.astype(np.float32), full_spread.astype(np.float32)


def find_spots(bands, valid, known=None) -> tuple[list[dict], dict]:
    """Every candidate in one picture, measured, and a few figures about the picture.

    bands is the picture as reflectance, eight layers. Positions are in pixels. known
    is the land file read onto the picture's pixels, if there is one.
    """
    import numpy as np
    from scipy import ndimage

    nir = bands[NIR]
    water, open_water, far = water_and_shore(nir, valid, known)
    level, spread = background(nir, water)
    above = np.where(valid, nir - level, 0.0)
    seed = open_water & (above > np.maximum(SEED_FLOOR, SEED_SIGMA * spread))
    grow = water & (above > np.maximum(GROW_FLOOR, GROW_SIGMA * spread))
    lab, n = ndimage.label(grow, structure=np.ones((3, 3)))
    about = {
        "open_water_km2": round(float(open_water.sum()) * PX_M**2 / 1e6, 2),
        "water_nir": round(float(np.median(nir[open_water])), 4) if open_water.any() else None,
        "spread_nir": round(float(np.median(spread[open_water])), 4) if open_water.any() else None,
    }
    if not n:
        return [], about
    keep = np.unique(lab[seed])
    keep = keep[keep > 0]
    spots = []
    h, w = nir.shape
    for index, box in zip(keep, [ndimage.find_objects(lab)[i - 1] for i in keep], strict=True):
        mask = lab[box] == index
        px = int(mask.sum())
        if px > MAX_PX:
            continue
        rr, cc = np.nonzero(mask)
        r0, c0 = box[0].start, box[1].start
        patch = above[box]
        peak_at = np.unravel_index(np.argmax(np.where(mask, patch, -1)), mask.shape)
        peak = float(patch[peak_at])
        # The hull, as against the wake: the pixels at least half as bright as the peak.
        core = mask & (patch >= peak / 2)
        length_m, width_m = shape((rr + r0).tolist(), (cc + c0).tolist())
        row, col = float(rr.mean() + r0), float(cc.mean() + c0)

        # Each band's own bright spot, in a window a little wider than the spot.
        pad = 4
        ra, rb = max(r0 - pad, 0), min(box[0].stop + pad, h)
        ca, cb = max(c0 - pad, 0), min(box[1].stop + pad, w)
        near = np.zeros((rb - ra, cb - ca), bool)
        near[r0 - ra : r0 - ra + mask.shape[0], c0 - ca : c0 - ca + mask.shape[1]] = mask
        near = ndimage.binary_dilation(near, iterations=2)
        ring = ~ndimage.binary_dilation(near, iterations=2) & water[ra:rb, ca:cb]
        centres, lifts = [], []
        for b in range(len(BANDS)):
            win = bands[b, ra:rb, ca:cb]
            base = float(np.median(win[ring])) if ring.any() else float(np.median(win))
            lift = np.where(near, np.clip(win - base, 0, None), 0.0)
            lifts.append(float(lift.max()))
            # Weighted by the lift squared, so the hull counts for more than the wake.
            weight = lift**2
            total = float(weight.sum())
            if total <= 0:
                centres.append(None)
                continue
            ys, xs = np.mgrid[ra:rb, ca:cb]
            centres.append((float((ys * weight).sum() / total), float((xs * weight).sum() / total)))
        shift = band_shift(centres, lifts)
        visible = min(lifts[BLUE], lifts[GREEN], lifts[RED])
        spots.append(
            {
                "row": round(row, 1),
                "col": round(col, 1),
                "px": px,
                "core_px": int(core.sum()),
                "peak": round(peak, 4),
                "sigmas": round(peak / max(float(spread[box][peak_at]), 1e-4), 1),
                "length_m": length_m,
                "width_m": width_m,
                "shift_m": round(shift * PX_M, 2),
                "white": round(visible / max(lifts[NIR], 1e-4), 2),
                "shore_m": round(float(far[int(row), int(col)]), 0),
                "lifts": [round(v, 4) for v in lifts],
                "centres": [
                    None if c is None else (round(c[0], 2), round(c[1], 2)) for c in centres
                ],
            }
        )
    return spots, about


def write_png(path: Path, rgb) -> None:
    import numpy as np
    import rasterio

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", rasterio.errors.NotGeoreferencedWarning)
        with rasterio.open(
            path, "w", driver="PNG", width=rgb.shape[1], height=rgb.shape[0], count=3, dtype="uint8"
        ) as out:
            out.write(np.moveaxis(rgb, -1, 0))


def chip(bands, row: float, col: float):
    """A colour picture CHIP_PX pixels across around a place, magnified, as uint8."""
    import numpy as np

    half = CHIP_PX // 2
    rgb = np.stack([bands[RED], bands[GREEN], bands[BLUE]], -1)
    padded = np.pad(rgb, ((half, half), (half, half), (0, 0)))
    r0, c0 = int(row), int(col)
    cut = padded[r0 : r0 + CHIP_PX, c0 : c0 + CHIP_PX]
    # Stretched about the chip's own water, so a boat shows on dark water and on glint.
    low = np.percentile(cut, 20, axis=(0, 1))
    img = (np.clip((cut - low * 0.6) / 0.14, 0, 1) ** 0.7 * 255).astype(np.uint8)
    return img.repeat(CHIP_ZOOM, axis=0).repeat(CHIP_ZOOM, axis=1)


def scan(
    order_dir: Path,
    out_dir: Path,
    box: tuple[float, float, float, float] | None,
    land_path: Path | None = None,
    other_days: list[Path] | None = None,
) -> dict:
    import numpy as np
    import rasterio
    from rasterio.warp import Resampling, reproject, transform, transform_bounds
    from rasterio.windows import Window, from_bounds

    paths = sorted(order_dir.glob("*_AnalyticMS_SR_8b_*.tif"))
    if not paths:
        raise SystemExit(f"no eight-band pictures in {order_dir}")
    # The picture that covers most comes first, and owns the ground it covers.
    sizes = []
    for path in paths:
        with rasterio.open(path) as src:
            sizes.append(
                int((src.read(NIR + 1, out_shape=(src.height // 16, src.width // 16)) > 0).sum())
            )
    paths = [p for _, p in sorted(zip(sizes, paths, strict=True), key=lambda t: -t[0])]

    (out_dir / "chips").mkdir(parents=True, exist_ok=True)
    scenes, candidates, earlier = [], [], []
    for number, path in enumerate(paths):
        scene_id = path.name.split("_3B_")[0]
        meta = json.loads((order_dir / f"{scene_id}_metadata.json").read_text())["properties"]
        with rasterio.open(path) as src:
            win = Window(0, 0, src.width, src.height)
            if box:
                win = (
                    from_bounds(
                        *transform_bounds("EPSG:4326", src.crs, *box), transform=src.transform
                    )
                    .round_offsets()
                    .round_lengths()
                    .intersection(win)
                )
            raw = src.read(window=win)
            tr, crs = src.window_transform(win), src.crs
        udm_path = order_dir / f"{scene_id}_3B_udm2_clip_file_format.tif"
        with rasterio.open(udm_path) as src:
            clear = src.read(1, window=win) == 1
        valid = raw[NIR] > 0
        bands = raw.astype(np.float32) * REFLECTANCE
        del raw
        known = None
        if land_path:
            known = np.full(valid.shape, UNSEEN, np.uint8)
            with rasterio.open(land_path) as src:
                reproject(
                    rasterio.band(src, 1),
                    known,
                    dst_transform=tr,
                    dst_crs=crs,
                    dst_nodata=UNSEEN,
                    resampling=Resampling.nearest,
                )
        spots, about = find_spots(bands, valid, known)
        kept_here = 0
        for spot in spots:
            x, y = tr @ (spot["col"] + 0.5, spot["row"] + 0.5)
            # Counted once: by the first picture that covers the place. A picture looks
            # for spots a little nearer its edge than it is taken to cover, so a spot
            # already found within SAME_M by an earlier picture is the same one too.
            if any(covers(x, y) for covers in earlier) or any(
                c["scene"] != scene_id and math.hypot(c["x"] - x, c["y"] - y) <= SAME_M
                for c in candidates
            ):
                continue
            lon, lat = transform(crs, "EPSG:4326", [x], [y])
            spot.update(
                scene=scene_id,
                x=round(x, 1),
                y=round(y, 1),
                lon=round(lon[0], 6),
                lat=round(lat[0], 6),
                clear=bool(clear[int(spot["row"]), int(spot["col"])]),
                id=f"{number}-{kept_here}",
            )
            write_png(
                out_dir / "chips" / f"{spot['id']}.png", chip(bands, spot["row"], spot["col"])
            )
            candidates.append(spot)
            kept_here += 1
        scenes.append(
            {"id": scene_id, "acquired": meta["acquired"], **about, "candidates": kept_here}
        )
        earlier.append(_cover(valid, tr))
        print(
            f"{scene_id}: {about['open_water_km2']} km2 of open water, {kept_here} candidates",
            flush=True,
        )

    finish(candidates, other_grounds(out_dir, other_days))
    record = {"scenes": scenes, "candidates": candidates}
    (out_dir / "candidates.json").write_text(json.dumps(record, indent=1))
    return record


def _cover(valid, tr):
    """A test of whether a picture covers a place, kept after the picture is let go."""
    import numpy as np
    from scipy import ndimage

    # Not the outermost ring: a spot there was not looked for (see water_and_shore).
    inside = ndimage.binary_erosion(valid, iterations=BLOCK_PX // 2)
    small = inside[::4, ::4].copy()
    inverse = ~tr

    def covers(x: float, y: float) -> bool:
        col, row = inverse @ (x, y)
        r, c = int(row) // 4, int(col) // 4
        return 0 <= r < small.shape[0] and 0 <= c < small.shape[1] and bool(np.asarray(small)[r, c])

    return covers


def other_grounds(out_dir: Path, other_days: list[Path] | None) -> list[list[tuple[float, float]]]:
    """For fixed(): what each other day's count dropped as ground. out_dir itself is left out."""
    grounds = []
    for other in other_days or []:
        if other.resolve() == out_dir.resolve():
            continue
        record = json.loads((other / "candidates.json").read_text())
        grounds.append([(c["x"], c["y"]) for c in record["candidates"] if c["why_not"] == "ground"])
    return grounds


def finish(candidates: list[dict], grounds: list[list[tuple[float, float]]] | None = None) -> None:
    """The judge, at rest or under way, and the mooring fields, written into each candidate.

    grounds is what other days' counts dropped as ground, a list for each day, for the
    check for fixed things. Without it that check is not made.
    """
    for c in candidates:
        c["boat"], c["why_not"] = judge(c)
        c.pop("mooring_field", None)
    kept = [c for c in candidates if c["boat"]]
    for c, is_fixed in zip(
        kept, fixed([(c["x"], c["y"]) for c in kept], grounds or []), strict=True
    ):
        if is_fixed:
            c["boat"], c["why_not"] = False, "fixed"
    glints = [
        (c["x"], c["y"])
        for c in candidates
        if c["why_not"] in ("ground", "glint") and c["shore_m"] >= ROUGH_SHORE_M
    ]
    kept = [c for c in candidates if c["boat"]]
    for c, is_rough in zip(kept, rough([(c["x"], c["y"]) for c in kept], glints), strict=True):
        if is_rough:
            c["boat"], c["why_not"] = False, "rough"
    for c in candidates:
        c["state"] = moving(c) if c["boat"] else None
    rest = [c for c in candidates if c["boat"] and c["state"] == "rest"]
    for c, field in zip(rest, mooring_fields([(c["x"], c["y"]) for c in rest]), strict=True):
        c["mooring_field"] = field


def sheet(out_dir: Path, sample: int, seed: int) -> None:
    """Two sheets of pictures, a random sample of kept and of dropped, and their lists."""
    import numpy as np
    import rasterio

    record = json.loads((out_dir / "candidates.json").read_text())
    rng = random.Random(seed)
    for name, wanted in (("kept", True), ("dropped", False)):
        pool = [c for c in record["candidates"] if c["boat"] is wanted]
        chosen = rng.sample(pool, min(sample, len(pool)))
        per_row = 6
        size = CHIP_PX * CHIP_ZOOM
        rows = math.ceil(len(chosen) / per_row)
        page = np.full((rows * (size + 4), per_row * (size + 4), 3), 255, np.uint8)
        for i, c in enumerate(chosen):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", rasterio.errors.NotGeoreferencedWarning)
                with rasterio.open(out_dir / "chips" / f"{c['id']}.png") as src:
                    img = np.moveaxis(src.read(), 0, -1)
            r, col = divmod(i, per_row)
            page[
                r * (size + 4) : r * (size + 4) + size, col * (size + 4) : col * (size + 4) + size
            ] = img
        write_png(out_dir / f"sample-{name}.png", page)
        (out_dir / f"sample-{name}.json").write_text(json.dumps([c["id"] for c in chosen]))
        print(f"{name}: {len(chosen)} of {len(pool)}, in rows of {per_row}")


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    others_help = "OUT_DIRs of other days of the same place, for the check for fixed things"
    p = sub.add_parser("scan")
    p.add_argument("order_dir", type=Path)
    p.add_argument("out_dir", type=Path)
    p.add_argument("--box", type=float, nargs=4, metavar=("WEST", "SOUTH", "EAST", "NORTH"))
    p.add_argument("--land", type=Path, help="the land file made by the land command")
    p.add_argument("--other-days", type=Path, nargs="*", help=others_help)
    p = sub.add_parser("land")
    p.add_argument("out", type=Path, help="where to write it, under data/planet/")
    p.add_argument("order_dirs", type=Path, nargs="+", help="PSScene folders of several days")
    p = sub.add_parser("judge", help="judge the candidates of a scan again, without the pictures")
    p.add_argument("out_dir", type=Path)
    p.add_argument("--other-days", type=Path, nargs="*", help=others_help)
    p = sub.add_parser("sheet")
    p.add_argument("out_dir", type=Path)
    p.add_argument("--sample", type=int, default=60)
    p.add_argument("--seed", type=int, default=20260111)
    p = sub.add_parser("compare")
    p.add_argument("out_dir", type=Path)
    p = sub.add_parser("tide")
    p.add_argument("csv", type=Path)
    p.add_argument("when", nargs="+", help="moments in UTC, like 2026-01-10T22:52:29Z")
    args = parser.parse_args(argv)
    if args.command == "compare":
        record = json.loads((args.out_dir / "candidates.json").read_text())
        squares = json.loads((ROOT / "web/public/boats/boats.geojson").read_text())["features"]
        boats = [c for c in record["candidates"] if c["boat"]]
        print(json.dumps(against_squares(boats, squares, ORDER_BOX), indent=1))
    elif args.command == "tide":
        import datetime as dt

        sys.path.insert(0, str(ROOT / "src"))
        from breamfish import tides
        from breamfish.sources import linz_tides

        events = tides.label_high_low(linz_tides.parse_csv(args.csv.read_bytes()))
        for text in args.when:
            when = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
            print(text, json.dumps(tide_stage(events, when)))
    elif args.command == "scan":
        box = tuple(args.box) if args.box else None
        record = scan(args.order_dir, args.out_dir, box, args.land, args.other_days)
        boats = [c for c in record["candidates"] if c["boat"]]
        print(f"{len(record['candidates'])} candidates, {len(boats)} kept as boats")
    elif args.command == "land":
        print(json.dumps(build_land(args.order_dirs, args.out)))
    elif args.command == "judge":
        path = args.out_dir / "candidates.json"
        record = json.loads(path.read_text())
        finish(record["candidates"], other_grounds(args.out_dir, args.other_days))
        path.write_text(json.dumps(record, indent=1))
        boats = [c for c in record["candidates"] if c["boat"]]
        print(f"{len(record['candidates'])} candidates, {len(boats)} kept as boats")
    else:
        sheet(args.out_dir, args.sample, args.seed)


if __name__ == "__main__":
    main(sys.argv[1:])
