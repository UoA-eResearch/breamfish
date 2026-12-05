#!/usr/bin/env python3
"""Build the snapper habitat index the site shows.

Run by hand from the repo root, after scripts/build_seabed.py or after changing the
species file:

    uv run python scripts/build_habitat.py

It reads the seabed grids (web/public/seabed/), the species file
(src/breamfish/species/snapper.toml), the no-take reserve (web/public/layers/), the
table of places snapper were recorded (src/breamfish/species/snapper_records.csv) and
the constants of the tide model (src/breamfish/tide_currents.*), and writes

    web/public/habitat/manifest.json     everything the site prints about the index
    web/public/habitat/*.bin.gz          the index and each factor, per season, and reach
    web/public/habitat/shore.geojson     the index along the mainland shore
    src/breamfish/species/snapper_hourly.json, .bin.gz
                                         what the server needs to lay the hour's tide
                                         and water temperature over the season's index
    docs/habitat-report.md               the numbers of this build

Review the diff and commit those. Run it again after the tide model's constants change
(scripts/build_currents.py): each cell is tied to a point of that model. The formula is
in src/breamfish/habitat.py and the method is described in docs/habitat.md. Standard
library only, and no network.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import hashlib
import json
import random
import sys
from array import array
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from math import inf
from pathlib import Path

from breamfish import config, currents, grids, habitat, nztm

ROOT = Path(__file__).resolve().parent.parent

# Suitabilities and the index run from 0 to 1 and are stored in 200 steps: stored 1 is
# 0, stored 201 is 1, and stored 0 is "not rated" as in every other layer.
STEPS = habitat.STEPS
SCORE = {"dtype": "uint8", "scale": 1 / STEPS, "offset": -1 / STEPS}
stored = habitat.stored
unstored = habitat.unstored

REACH_BIT = {"boat": 1, "kayak": 2, "shore": 4}

SOURCE_LABELS = {
    "tagging": "Caught for tagging (Ministry for Primary Industries tag database)",
    "trawl": "Research trawl tows that caught snapper (NIWA)",
    "sighting": "Photographed by divers and anglers (iNaturalist)",
    "divers": "Diver survey sites (1990 to 1993)",
}

LIMITS = [
    "It ranks places within the bay against each other. It does not say how many "
    "snapper are in the bay: in the November 2020 trawl survey, the stretch of coast "
    "from Bream Bay to Cape Rodney held fewer snapper for its area than any other "
    "part of the survey.",
    "It is for larger snapper, of about 27 cm and over. Small snapper use the harbour "
    "and its seagrass, and are not what this shows.",
    "The season's map knows nothing of the day. The catch forecast, which is on trial, adds "
    "how much the tide is moving, whether the wind is against it and whether the water is "
    "cold, each by a rule of thumb from fishing here. Waves and swell, bait in the water "
    "and the time of day are in neither, and neither says what the fish are doing.",
    "The squares are 100 m across, and bottom type away from charted rock comes from "
    "a habitat map drawn at a coarse scale in 2010. A reef the chart and that map do "
    "not show is not here either.",
    "The weights and several of the curve points are judgement, marked as such on "
    "this page. None of it has been fitted to catches, because no record of catches "
    "in this bay is public.",
]


# What the hourly index cannot say, beside what each of its factors owns up to.
HOURLY_LIMITS = [
    "It ranks squares and hours; it does not give the chance of a catch. Nothing here "
    "says how much likelier a catch is in one class than in the next, because no "
    "record of catches has been used to fit or to test it. It does not know how many "
    "snapper are in the bay.",
    "All three of its factors are rules of thumb from fishing here. Nothing that could be "
    "read measures snapper catch or feeding against the tide or against a wind blowing "
    "against it, or gives a temperature at which snapper leave shallow water, and no "
    "record of catches has tested any of them.",
    "It can only lower a square from its season's class. An hour with the tide running, "
    "no wind against it and the water warm shows the season's map unchanged: that is the "
    "most it says.",
    "Most of the open bay has too little tide for the tide to count, and the wind against "
    "the tide counts only where the tide does. So there the map changes with the hour "
    "only in the harbour, at its entrance and round the heads.",
    "The wind is a forecast model's, in cells about 8 by 10 km, and it is the wind alone: "
    "the forecast knows nothing of the waves or the swell it raises.",
    "The classes are still the season's fifths of the bay, so at slack water less than "
    "a fifth of the map is in the highest class.",
    "The points along the shore, shown for shore fishing, stay the season's.",
]


# Stored in place of a class boundary that no cell reaches; above any stored index.
NEVER = 255


def stored_break(value: float) -> int:
    return NEVER if value == inf else stored(value)


# --- Inputs -----------------------------------------------------------------------------


@dataclass
class Inputs:
    grid: grids.Grid
    sea: list[bool]
    depth: list[float | None]  # metres below chart datum
    bottom: list[str | None]  # class key, None where not mapped
    reef: list[float | None]  # metres to the nearest reef cell
    shore: list[float | None]  # metres to the mainland shore
    reserve: list[bool]  # inside a no-take reserve
    bottom_labels: dict[str, str]
    seabed_built: str
    tide: TidePoints | None = None  # None builds an index the tide never reaches


@dataclass
class TidePoints:
    """The wet points of the tide model, in the order its constants hold them: where
    each one is (NZTM) and the usual peak of the tide there."""

    version: str
    east: list[float]
    north: list[float]
    usual_peak_m_s: list[float]


def load_tide() -> TidePoints | None:
    """The tide model's points, from the constants the server predicts with."""
    constants = currents.Constants()
    if constants.usual_peak is None:
        return None
    lats, lons = constants.meta["lats"], constants.meta["lons"]
    east, north = [], []
    for i in range(len(lats) * len(lons)):
        if constants.mask[i >> 3] & (0x80 >> (i & 7)):
            e, n = nztm.project(lons[i % len(lons)], lats[i // len(lons)])
            east.append(e)
            north.append(n)
    peaks = [knots / currents.KN_PER_M_S for knots in constants.usual_peak]
    return TidePoints(constants.meta["version"], east, north, peaks)


def inside(rings: list[list[tuple[float, float]]], x: float, y: float) -> bool:
    """Is a point inside a polygon? rings is the outline followed by any holes."""
    hit = False
    for ring in rings:
        for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1], strict=True):
            if (y0 > y) != (y1 > y) and x < x0 + (x1 - x0) * (y - y0) / (y1 - y0):
                hit = not hit
    return hit


def polygons_nztm(collection: dict) -> list[list[list[tuple[float, float]]]]:
    """Every polygon of a GeoJSON collection in degrees, as rings of NZTM points."""
    out = []
    for feature in collection.get("features", []):
        geometry = feature["geometry"]
        polygons = (
            [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
        )
        for polygon in polygons:
            out.append([[nztm.project(lon, lat) for lon, lat, *_ in ring] for ring in polygon])
    return out


def cells_inside(grid: grids.Grid, polygons) -> list[bool]:
    """Which cells have their centre inside any of the polygons."""
    out = [False] * grid.cells
    for rings in polygons:
        xs = [x for x, _ in rings[0]]
        ys = [y for _, y in rings[0]]
        col0 = max(0, int((min(xs) - grid.west_e) // grid.cell_m))
        col1 = min(grid.ncols - 1, int((max(xs) - grid.west_e) // grid.cell_m))
        row0 = max(0, int((grid.north_n - max(ys)) // grid.cell_m))
        row1 = min(grid.nrows - 1, int((grid.north_n - min(ys)) // grid.cell_m))
        for row in range(row0, row1 + 1):
            for col in range(col0, col1 + 1):
                index = row * grid.ncols + col
                if not out[index] and inside(rings, *grid.centre(index)):
                    out[index] = True
    return out


def load_inputs(seabed: Path, reserves: Path) -> Inputs:
    manifest = grids.load_manifest(seabed)
    grid = grids.grid_of(manifest)
    layers = manifest["layers"]
    source = grids.read_stored(seabed / layers["depth_source"]["file"], "uint8", grid.cells)
    kinds = grids.read_stored(seabed / layers["bottom"]["file"], "uint8", grid.cells)
    key_of = {c["code"]: c["key"] for c in layers["bottom"]["classes"]}
    return Inputs(
        grid=grid,
        sea=[code != 0 for code in source],
        depth=grids.read_scaled(seabed, layers["depth"], grid.cells),
        bottom=[None if key_of[k] == "unknown" else key_of[k] for k in kinds],
        reef=grids.read_scaled(seabed, layers["reef_distance"], grid.cells),
        shore=grids.read_scaled(seabed, layers["shore_distance"], grid.cells),
        reserve=cells_inside(grid, polygons_nztm(json.loads(reserves.read_text()))),
        bottom_labels={c["key"]: c["label"] for c in layers["bottom"]["classes"]},
        seabed_built=manifest["built"],
        tide=load_tide(),
    )


def load_records(path: Path) -> list[dict]:
    with path.open() as handle:
        return list(csv.DictReader(line for line in handle if not line.startswith("#")))


# --- The index ----------------------------------------------------------------------------


@dataclass
class Built:
    """The grids as stored integers, keyed by file name, and everything said about them."""

    layers: dict[str, array]
    manifest: dict
    shore: dict
    facts: dict
    hourly: Hourly


@dataclass
class Hourly:
    """What the server reads to work out an hour: one row for each cell an hourly factor
    can reach, as columns of integers, and what describes them."""

    meta: dict  # snapper_hourly.json
    body: bytes  # snapper_hourly.bin.gz, before compression
    grids: dict[str, array]  # for the site: which tide point a cell takes, and its weight
    manifest: dict  # the "hourly" entry of manifest.json
    facts: dict


def nearest_points(
    grid: grids.Grid, wanted: list[bool], tide: TidePoints, within_m: float
) -> list[int | None]:
    """For each wanted cell, the tide point nearest its centre, if one is within reach."""
    buckets: dict[tuple[int, int], list[int]] = {}
    for point, (east, north) in enumerate(zip(tide.east, tide.north, strict=True)):
        buckets.setdefault((int(east // within_m), int(north // within_m)), []).append(point)
    out: list[int | None] = [None] * grid.cells
    for i in range(grid.cells):
        if not wanted[i]:
            continue
        east, north = grid.centre(i)
        col, row = int(east // within_m), int(north // within_m)
        best, nearest = None, within_m**2
        for near in ((col + dc, row + dr) for dc in (-1, 0, 1) for dr in (-1, 0, 1)):
            for point in buckets.get(near, ()):
                distance = (tide.east[point] - east) ** 2 + (tide.north[point] - north) ** 2
                if distance < nearest or (best is None and distance == nearest):
                    best, nearest = point, distance
        out[i] = best
    return out


_TYPECODE = {"uint8": "B", "uint16": "H", "uint32": "I"}


def build_hourly(
    species: habitat.Species,
    inputs: Inputs,
    layers: dict[str, array],
    season_weight: list[float],
) -> Hourly:
    """Tie each cell to what the hour's factors need, and keep only the cells they reach.

    season_weight is, for each cell, the weight of the season's factors that had data
    for it: what the hourly index divides by (habitat.hourly_index).
    """
    grid = inputs.grid
    cells = grid.cells
    seasons = list(species.seasons)
    index = {s: layers[f"{species.key}_index_{s}.bin.gz"] for s in seasons}
    has_index = [index[seasons[0]][i] != 0 for i in range(cells)]
    by_tide = next((f for f in species.hourly if "counts" in f.spec), None)
    by_cold = next((f for f in species.hourly if "cold" in f.spec), None)

    # The tide: each cell takes the model's nearest point, and the tide counts there by
    # that point's usual peak.
    tide_weight = array("B", bytes(cells))
    tide_point = array("H", [0]) * cells
    points: list[int] = []
    too_far = 0
    if by_tide is not None and inputs.tide is not None:
        counts = by_tide.spec["counts"]
        nearest = nearest_points(grid, has_index, inputs.tide, counts["within_m"])
        chosen: dict[int, int] = {}
        for i, point in enumerate(nearest):
            if point is None:
                too_far += has_index[i]
                continue
            share = habitat.interpolate(counts["points"], inputs.tide.usual_peak_m_s[point])
            if stored(share) > stored(0.0):
                tide_weight[i] = stored(share)
                chosen[point] = 0
        points = sorted(chosen)
        place = {point: n + 1 for n, point in enumerate(points)}
        for i, point in enumerate(nearest):
            if tide_weight[i]:
                tide_point[i] = place[point]

    # The water temperature: the cells cold water can lower in some season.
    mixed: dict[str, array] = {}
    lowered = dict.fromkeys(seasons, 0)
    can_lower = [False] * cells
    if by_cold is not None:
        of, towards = by_cold.spec["of"], by_cold.spec["towards"]
        mixed = {s: layers[f"{species.key}_{of}_{s}.bin.gz"] for s in seasons}
        for i in range(cells):
            if not has_index[i] or not mixed[towards][i]:
                continue
            other = unstored(mixed[towards][i])
            for season in seasons:
                if stored(habitat.held_back(unstored(mixed[season][i]), other, 1.0)) <= STEPS:
                    lowered[season] += 1
                    can_lower[i] = True

    rows = [i for i in range(cells) if tide_weight[i] or can_lower[i]]
    weights = sorted({season_weight[i] for i in rows})
    columns: list[tuple[str, str, list[int]]] = [
        ("cell", "uint32", rows),
        ("season_weight", "uint8", [weights.index(season_weight[i]) for i in rows]),
        ("tide_point", "uint16", [tide_point[i] for i in rows]),
        ("tide_weight", "uint8", [tide_weight[i] for i in rows]),
    ]
    columns += [(f"index_{s}", "uint8", [index[s][i] for i in rows]) for s in seasons]
    columns += [(f"mixed_{s}", "uint8", [mixed[s][i] for i in rows]) for s in mixed]
    columns.append(("points", "uint16", points))
    body = b""
    for _, dtype, values in columns:
        column = array(_TYPECODE[dtype], values)
        if column.itemsize != int(dtype[4:]) // 8:
            raise ValueError(f"this machine's {dtype} is not {dtype[4:]} bits")
        if sys.byteorder == "big":
            column.byteswap()
        body += column.tobytes()

    tide_version = inputs.tide.version if inputs.tide is not None and points else None
    described = {
        "species": species.key,
        "tide_version": tide_version,
        "grid": {"ncols": grid.ncols, "nrows": grid.nrows},
        "steps": STEPS,
        "season_weights": weights,
        "layout": "gzip of the columns one after another, each little-endian, in this order",
        "columns": [[name, dtype, len(values)] for name, dtype, values in columns],
    }
    # A day's file is named for this, so it changes whenever what a day is made from does:
    # the cells, the tide model, or a number of an hourly factor.
    specs = [f.spec for f in species.hourly]
    digest = hashlib.sha256(body + json.dumps([described, specs], sort_keys=True).encode())
    version = digest.hexdigest()[:8]
    meta = {"schema": 1, "version": version} | described

    tidal = sum(1 for code in tide_weight if code)
    cell_counts = {
        "tide": tidal,
        "tide_in_full": sum(1 for code in tide_weight if code == stored(1.0)),
        "tide_points": len(points),
        "temperature": lowered,
    }
    spec = species.spec
    manifest = {
        "label": spec["hourly"]["label"],
        "on_trial": True,
        "summary": " ".join(spec["hourly"]["summary"].split()),
        "how": "The season's index, times each hourly factor raised to its weight over the "
        "weight of the season's factors. With every hourly factor at 1 it is the season's "
        "index exactly, and it is shown in the season's own classes.",
        "version": version,
        "tide_version": tide_version,
        "published": "habitat_hours.json",
        "grids": {
            "tide_point": {"file": f"{species.key}_tide_point.bin.gz", "dtype": "uint16"},
            "tide_weight": {"file": f"{species.key}_tide_weight.bin.gz", "dtype": "uint8"},
        },
        "cells": cell_counts,
        "factors": [
            {k: v for k, v in f.spec.items() if k != "input" and not isinstance(v, bool)}
            for f in species.hourly
        ],
        "limits": HOURLY_LIMITS,
    }
    grids_out = {
        manifest["grids"]["tide_point"]["file"]: tide_point,
        manifest["grids"]["tide_weight"]["file"]: tide_weight,
    }
    # The factors that count wherever the tide does, by the same share (the wind against it).
    beside = [
        f.label
        for f in species.hourly
        if by_tide is not None and f.spec.get("counts_with") == by_tide.key
    ]
    facts = cell_counts | {
        "rows": len(rows),
        "too_far": too_far,
        "version": version,
        "with_tide": beside,
    }
    return Hourly(meta, body, grids_out, manifest, facts)


def window_mean(values: list[float | None], grid: grids.Grid, half: int) -> list[float | None]:
    """The mean of the rated cells within `half` cells east-west and north-south of each
    cell. None where there are none."""
    ncols, nrows = grid.ncols, grid.nrows
    width = ncols + 1
    total = [0.0] * (width * (nrows + 1))
    count = [0] * (width * (nrows + 1))
    for row in range(nrows):
        run_total, run_count = 0.0, 0
        above, here = row * width, (row + 1) * width
        for col in range(ncols):
            value = values[row * ncols + col]
            if value is not None:
                run_total += value
                run_count += 1
            total[here + col + 1] = total[above + col + 1] + run_total
            count[here + col + 1] = count[above + col + 1] + run_count
    out: list[float | None] = [None] * grid.cells
    for row in range(nrows):
        top, bottom = max(0, row - half) * width, min(nrows, row + half + 1) * width
        for col in range(ncols):
            left, right = max(0, col - half), min(ncols, col + half + 1)
            n = (
                count[bottom + right]
                - count[top + right]
                - count[bottom + left]
                + count[top + left]
            )
            if n:
                t = (
                    total[bottom + right]
                    - total[top + right]
                    - total[bottom + left]
                    + total[top + left]
                )
                out[row * ncols + col] = t / n
    return out


def rank_in(ranked: list[float], value: float) -> float:
    """The share of a sorted background that lies below a value (a tie counts half)."""
    return (bisect_left(ranked, value) + bisect_right(ranked, value)) / 2 / len(ranked)


def validate(species, index: dict[str, list], inputs: Inputs, records: list[dict]) -> dict:
    """How the index ranks the places snapper were recorded, against the bay as a whole.

    Each record is compared with the index of its own season. Its place is taken as the
    window around its stated position (config.RECORD_WINDOW_M), and so is every place it
    is compared with.
    """
    grid = inputs.grid
    half = round(config.RECORD_WINDOW_M / grid.cell_m)
    smoothed = {season: window_mean(values, grid, half) for season, values in index.items()}
    background = {
        season: sorted(
            v for i, v in enumerate(values) if v is not None and index[season][i] is not None
        )
        for season, values in smoothed.items()
    }
    ranks: dict[tuple[str, str], list[float]] = {}
    unused = {"no_month": 0, "outside_or_no_water": 0}
    for record in records:
        if not record["month"]:
            unused["no_month"] += 1
            continue
        season = species.season_of(int(record["month"]))
        cell = grid.cell_of(*nztm.project(float(record["lon"]), float(record["lat"])))
        value = None if cell is None else smoothed[season][cell]
        if value is None:
            unused["outside_or_no_water"] += 1
            continue
        ranks.setdefault((record["source"], season), []).append(rank_in(background[season], value))

    def group(label_key: str, season: str | None, values: list[float]) -> dict:
        chooser = random.Random(1)
        n = len(values)
        row = {
            "source": label_key,
            "label": SOURCE_LABELS.get(label_key, "All records"),
            "season": season,
            "places": n,
            "auc": round(sum(values) / n, 3),
            "share_in_top_two_fifths": round(sum(v >= 0.6 for v in values) / n, 3),
        }
        if n >= 20:
            means = sorted(sum(chooser.choices(values, k=n)) / n for _ in range(2000))
            row["auc_low"], row["auc_high"] = round(means[50], 3), round(means[1949], 3)
        return row

    groups = []
    everything: list[float] = []
    for source in SOURCE_LABELS:
        of_source: list[float] = []
        for season in species.seasons:
            values = ranks.get((source, season), [])
            if values:
                groups.append(group(source, season, values))
                of_source += values
        if of_source:
            groups.append(group(source, None, of_source))
            everything += of_source
    if everything:
        groups.append(group("all", None, everything))
    return {
        "window_m": config.RECORD_WINDOW_M,
        "records": len(records),
        "unused": unused,
        "groups": groups,
        "how_to_read": "AUC is the chance that the index at a place snapper were recorded "
        "is higher than at a place picked at random from the bay's rated water in the "
        "same season. 0.5 is no better than chance. With no skill, 0.4 of the places "
        "would fall in the top two fifths.",
        "cautions": [
            "These are places someone caught or saw snapper, not a survey of where "
            "snapper are and are not. Tagging boats and trawlers work ground that suits "
            "their gear: trawls cannot fish reef.",
            "Most of the tagging records are one programme in November and December "
            "1993, and their positions are given to the nearest minute of arc, about "
            "1.5 km by 1.9 km. Each place is therefore compared as the average of the "
            "index within 1 km of it, which blurs anything finer.",
            "Places fishing is good are not the same as places snapper are: gear, "
            "bait, tide and time of day decide a catch.",
        ],
    }


def build(species: habitat.Species, inputs: Inputs, records: list[dict]) -> Built:
    grid = inputs.grid
    cells = grid.cells
    seasons = list(species.seasons)
    rated = [inputs.sea[i] and not inputs.reserve[i] for i in range(cells)]
    values_of = {"depth": inputs.depth, "bottom": inputs.bottom, "reef_distance": inputs.reef}
    weights = {factor.key: factor.weight for factor in species.factors}

    # Each factor's suitability, stored and read back so that the index is worked out
    # from exactly the numbers the site shows beside it.
    layers: dict[str, array] = {}
    parts: dict[tuple[str, str], list[float | None]] = {}
    files: dict[str, dict | str] = {}
    for factor in species.factors:
        source = values_of[factor.input]
        for season in seasons if factor.seasonal else [""]:
            codes = array(
                "B",
                (
                    stored(factor.suitability(source[i], season)) if rated[i] else 0
                    for i in range(cells)
                ),
            )
            name = f"{species.key}_{factor.key}{'_' + season if season else ''}.bin.gz"
            layers[name] = codes
            parts[(factor.key, season)] = [unstored(code) for code in codes]
            if season:
                files.setdefault(factor.key, {})[season] = name
            else:
                files[factor.key] = name

    index: dict[str, list[float | None]] = {}
    for season in seasons:
        columns = [(f.key, parts[(f.key, season if f.seasonal else "")]) for f in species.factors]
        codes = array("B", bytes(cells))
        for i in range(cells):
            if rated[i]:
                codes[i] = stored(habitat.combine({key: col[i] for key, col in columns}, weights))
        layers[f"{species.key}_index_{season}.bin.gz"] = codes
        index[season] = [unstored(code) for code in codes]
    # The weight of the factors that had data for each cell: the same in every season,
    # because a factor with a curve for each season has data in all of them or none.
    season_weight = [
        sum(weights[key] for key, col in columns if col[i] is not None) if rated[i] else 0.0
        for i in range(cells)
    ]
    hourly = build_hourly(species, inputs, layers, season_weight)

    # Five classes, each a fifth of the season's rated water. The curves give the shape
    # of each season, not how one season compares with another, so the classes are cut
    # season by season: "highest" is the best fifth of the bay for that time of year.
    breaks = {
        season: habitat.fifths([v for v in index[season] if v is not None]) for season in seasons
    }
    class_cells = {
        season: [
            sum(
                1
                for v in index[season]
                if v is not None and habitat.class_of(v, breaks[season]) == c
            )
            for c in range(1, 6)
        ]
        for season in seasons
    }

    # Reach: which styles of fishing get to each cell.
    reach = array("B", bytes(cells))
    for i in range(cells):
        if not inputs.sea[i]:
            continue
        for style, limit in config.REACH_M.items():
            if limit is None or (inputs.shore[i] is not None and inputs.shore[i] <= limit):
                reach[i] |= REACH_BIT[style]
    layers["reach.bin.gz"] = reach

    # The shore: each cell a cast can reach, rated by the water around it.
    features = []
    for i in range(cells):
        if not (reach[i] & REACH_BIT["shore"]) or not rated[i]:
            continue
        row, col = divmod(i, grid.ncols)
        near = [
            r * grid.ncols + c
            for r in range(max(0, row - 1), min(grid.nrows, row + 2))
            for c in range(max(0, col - 1), min(grid.ncols, col + 2))
        ]
        classes = {}
        for season in seasons:
            around = [index[season][j] for j in near if index[season][j] is not None]
            classes[season] = habitat.class_of(sum(around) / len(around), breaks[season])
        lon, lat = nztm.unproject(*grid.centre(i))
        features.append(
            {
                "type": "Feature",
                "properties": classes,
                "geometry": {"type": "Point", "coordinates": [round(lon, 5), round(lat, 5)]},
            }
        )
    shore = {"type": "FeatureCollection", "features": features}

    validation = validate(species, index, inputs, records)
    spec = species.spec
    factors = []
    for factor in species.factors:
        entry = {
            k: v for k, v in factor.spec.items() if k not in ("input",) and not isinstance(v, bool)
        }
        entry["files"] = files[factor.key]
        if "scores" in entry:
            entry["class_labels"] = {key: inputs.bottom_labels[key] for key in entry["scores"]}
        factors.append(entry)

    reserve_cells = sum(1 for i in range(cells) if inputs.sea[i] and inputs.reserve[i])
    manifest = {
        "schema": 1,
        "built": dt.date.today().isoformat(),
        "seabed_built": inputs.seabed_built,
        "species": {
            key: " ".join(str(spec[key]).split())
            for key in ("key", "name", "scientific_name", "applies_to", "summary")
        },
        "grid": {
            "west_e": grid.west_e,
            "north_n": grid.north_n,
            "cell_m": grid.cell_m,
            "ncols": grid.ncols,
            "nrows": grid.nrows,
        },
        "seasons": species.seasons,
        # value = offset + scale * stored, for the index and for every factor.
        "score": SCORE,
        "index": {
            "files": {season: f"{species.key}_index_{season}.bin.gz" for season in seasons},
            "how": "The weighted geometric mean of the factors that have data for the cell.",
        },
        "classes": {
            "method": spec["classes"]["method"],
            "labels": spec["classes"]["labels"],
            # A cell is in the class above every boundary its stored index reaches. A
            # boundary no cell reaches (the class above it is empty) is NEVER.
            "breaks_stored": {s: [stored_break(b) for b in breaks[s]] for s in seasons},
            "cells": class_cells,
            "note": "The classes are cut season by season, a fifth of that season's rated "
            "water to each as nearly as can be, so the highest class is the best of the "
            "bay for that time of year. Water with the same index always shares a class, "
            "and where the curves are flat much of the bay has the same index, so a class "
            "can hold far more or less than a fifth. One season's map cannot be compared "
            "with another's.",
        },
        "factors": factors,
        "references": spec["reference"],
        "not_rated": {
            "reserve_cells": reserve_cells,
            "note": "Water inside a no-take marine reserve is not rated.",
        },
        "reach": {
            "file": "reach.bin.gz",
            "dtype": "uint8",
            "bits": REACH_BIT,
            "within_m_of_mainland_shore": config.REACH_M,
            "cells": {
                style: sum(1 for i in range(cells) if rated[i] and reach[i] & bit)
                for style, bit in REACH_BIT.items()
            },
            "shore_points": "shore.geojson",
            "note": "Round figures, not rules and not safety limits. Islands do not "
            "count as shore. Whether a stretch of shore can be reached on foot is not "
            "checked.",
        },
        "validation": validation,
        "limits": LIMITS,
        "hourly": hourly.manifest,
    }
    layers |= hourly.grids
    facts = {
        "rated_cells": sum(rated),
        "reserve_cells": reserve_cells,
        "sea_cells": sum(inputs.sea),
        "breaks": breaks,
        "class_cells": class_cells,
        "shore_points": len(features),
        "reach": manifest["reach"]["cells"],
        "validation": validation,
        "bottom_not_mapped": sum(1 for i in range(cells) if rated[i] and inputs.bottom[i] is None),
        "mean_suitability": {
            f"{key}{' (' + season + ')' if season else ''}": round(
                sum(v for v in values if v is not None)
                / max(1, sum(1 for v in values if v is not None)),
                3,
            )
            for (key, season), values in parts.items()
        },
    }
    facts["hourly"] = hourly.facts
    return Built(layers, manifest, shore, facts, hourly)


# --- Writing ------------------------------------------------------------------------------


def report(species: habitat.Species, facts: dict, built: str) -> str:
    seasons = list(species.seasons)
    lines = [
        f"# {species.name} habitat index: what this build holds",
        "",
        f"Written by `scripts/build_habitat.py` on {built}. Do not edit by hand; the "
        "method is in [habitat.md](habitat.md).",
        "",
        f"- Water rated: {facts['rated_cells']:,} cells of 100 m "
        f"(of {facts['sea_cells']:,}; {facts['reserve_cells']:,} are inside the no-take "
        "reserve and are not rated).",
        f"- Bottom type not mapped, so left out of the index there: "
        f"{facts['bottom_not_mapped']:,} cells.",
        f"- Within reach: kayak {facts['reach']['kayak']:,} cells, shore "
        f"{facts['reach']['shore']:,} cells; {facts['shore_points']:,} points along the shore.",
        "",
        "## Share of the rated water in each class, by season",
        "",
        "A boundary is the lowest index in the class above it. Water with the same index "
        "shares a class, so a class is larger or smaller than a fifth where much of the "
        'bay has one index, and "none" marks a class nothing reaches.',
        "",
        "| Season | Boundaries | Lowest | Low | Middle | High | Highest |",
        "|---|---|---|---|---|---|---|",
    ]
    for season in seasons:
        counts = facts["class_cells"][season]
        lines.append(
            f"| {season.capitalize()} | "
            + ", ".join("none" if b == inf else f"{b:.3f}" for b in facts["breaks"][season])
            + " | "
            + " | ".join(f"{100 * c / sum(counts):.0f}%" for c in counts)
            + " |"
        )
    lines += [
        "",
        "## Mean suitability of each factor over the rated water",
        "",
        "| Factor | Mean |",
        "|---|---|",
    ]
    lines += [f"| {name} | {value:.2f} |" for name, value in facts["mean_suitability"].items()]
    v = facts["validation"]
    lines += [
        "",
        "## Against the places snapper were recorded",
        "",
        v["how_to_read"],
        "",
        f"{v['records']} places and times are in the table. {v['unused']['no_month']} give no "
        f"month and {v['unused']['outside_or_no_water']} have no rated water within "
        f"{v['window_m']} m; those are not used.",
        "",
        "| Records | Season | Places | AUC | 95% interval | In the top two fifths |",
        "|---|---|---|---|---|---|",
    ]
    for g in v["groups"]:
        interval = f"{g['auc_low']:.2f} to {g['auc_high']:.2f}" if "auc_low" in g else "too few"
        lines.append(
            f"| {g['label']} | {(g['season'] or 'all').capitalize()} | {g['places']} | "
            f"{g['auc']:.2f} | {interval} | {100 * g['share_in_top_two_fifths']:.0f}% |"
        )
    lines += ["", "Cautions:", ""] + [f"- {text}" for text in v["cautions"]]
    h = facts["hourly"]
    lines += [
        "",
        "## By the hour",
        "",
        "What the hourly index (on trial) can reach. It is worked out on the server for "
        "each hour of the forecast; this build only ties the cells to what it needs.",
        "",
        f"- The tide counts at {h['tide']:,} cells, in full at {h['tide_in_full']:,} of "
        f"them, through {h['tide_points']:,} points of the tide model. "
        f"{h['too_far']:,} rated cells are too far from any point of the model to have "
        "a tide factor.",
    ]
    lines += [
        f"- {label} counts at the same cells, by the same share, through the same points: "
        "nothing where the tide is too weak to be rated."
        for label in h["with_tide"]
    ]
    lines += [
        "- Cold water can lower "
        + ", ".join(f"{n:,} cells in {season}" for season, n in h["temperature"].items())
        + ".",
        f"- The server reads {h['rows']:,} rows (version {h['version']}).",
        "",
    ]
    return "\n".join(lines)


def write(
    species: habitat.Species, built: Built, out: Path, report_path: Path, package: Path
) -> None:
    """package is where the server's own files go: the species directory."""
    out.mkdir(parents=True, exist_ok=True)
    for stale in out.glob("*.bin.gz"):
        stale.unlink()
    for name, values in built.layers.items():
        grids.write_stored(out / name, values)
    (package / f"{species.key}_hourly.json").write_text(
        json.dumps(built.hourly.meta, indent=1) + "\n"
    )
    (package / f"{species.key}_hourly.bin.gz").write_bytes(
        gzip.compress(built.hourly.body, compresslevel=9, mtime=0)
    )
    (out / "shore.geojson").write_text(json.dumps(built.shore, separators=(",", ":")) + "\n")
    (out / "manifest.json").write_text(
        json.dumps(built.manifest, indent=1, ensure_ascii=False) + "\n"
    )
    report_path.write_text(report(species, built.facts, built.manifest["built"]))
    size = sum(path.stat().st_size for path in out.iterdir())
    print(f"wrote {len(built.layers) + 2} files to {out} ({size / 1024:.0f} kB) and {report_path}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--species", default="snapper")
    parser.add_argument("--seabed", type=Path, default=ROOT / "web" / "public" / "seabed")
    parser.add_argument(
        "--reserves", type=Path, default=ROOT / "web" / "public" / "layers" / "reserves.geojson"
    )
    parser.add_argument("--out", type=Path, default=ROOT / "web" / "public" / "habitat")
    parser.add_argument("--report", type=Path, default=ROOT / "docs" / "habitat-report.md")
    args = parser.parse_args()
    species = habitat.load_species(args.species)
    inputs = load_inputs(args.seabed, args.reserves)
    records = load_records(habitat.SPECIES_DIR / f"{args.species}_records.csv")
    write(species, build(species, inputs, records), args.out, args.report, habitat.SPECIES_DIR)
    return 0


if __name__ == "__main__":
    sys.exit(main())
