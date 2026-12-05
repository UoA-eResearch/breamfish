"""The catch forecast: the season's habitat index with the hour laid over it.

On trial. For each hour of the forecast, two more factors are laid over the season's
index (habitat.py): how much the tide is moving at a cell, and whether the day's water
is cold. Both are rules of thumb from fishing here; the species file says where each
number comes from and what was not found. It ranks the bay for an hour, in the season's
classes. It gives no figure for the chance of a catch: nothing has been fitted to
catches, because there are no catch records yet.

What comes out is one file for each local day, habitat_<species>_<date>_<version>.json,
and habitat_hours.json, which lists them and is written last. A day's file holds, for
the cells an hourly factor reaches, the index and each factor as stored integers, so
the site only looks values up. Cells it does not name keep the season's index.

    index     for each hour, the index of each cell the tide counts at ("tidal" cells,
              in the order of the grid)
    day       where the day's water temperature lowers anything: which cells, and their
              index for the whole day before the tide
    factors   each hourly factor, by name. One given "by": "point" holds, for each hour,
              its value at each point of the tide model that a tidal cell takes; one
              given "by": "day" holds one value for each cell of "day"

A factor that could not be worked out is left at 1, which changes nothing, and its
"state" says why. If the whole of this fails, the files are left as they were and the
site shows the season's map.

Standard library only: this runs on the server, from what scripts/build_habitat.py left
in the species directory (snapper_hourly.json and .bin.gz).
"""

from __future__ import annotations

import base64
import gzip
import json
import re
import sys
from array import array
from datetime import timedelta
from math import exp, hypot, log
from pathlib import Path

from breamfish import config, currents, habitat, publish

_TYPECODE = {"uint8": "B", "uint16": "H", "uint32": "I"}
FULL = habitat.stored(1.0)
# The logarithm of each stored value, as habitat.hourly_index takes it. Stored 0 is "no
# value" and is never looked up.
_LOG = [0.0] + [log(max(habitat.unstored(code), habitat.FLOOR)) for code in range(1, FULL + 1)]
_SST = next(variable for key, variable, _ in config.MARINE_FIELDS if key == "sst_c")


class Inputs:
    """One row for each cell an hourly factor can reach, as scripts/build_habitat.py
    left them, with the species file the factors are read from."""

    def __init__(self, species: habitat.Species, meta: dict, body: bytes):
        if meta.get("schema") != 1:
            raise ValueError("the hourly inputs are of a schema this code does not read")
        self.species = species
        self.meta = meta
        self.columns: dict[str, array] = {}
        offset = 0
        for name, dtype, count in meta["columns"]:
            values = array(_TYPECODE[dtype])
            size = values.itemsize * count
            if values.itemsize * 8 != int(dtype[4:]) or offset + size > len(body):
                raise ValueError("the hourly inputs do not match their description")
            values.frombytes(body[offset : offset + size])
            if sys.byteorder == "big":
                values.byteswap()
            self.columns[name] = values
            offset += size
        if offset != len(body):
            raise ValueError("the hourly inputs do not match their description")
        self.tide = next((f for f in species.hourly if "counts" in f.spec), None)
        self.cold = next((f for f in species.hourly if "cold" in f.spec), None)

    @classmethod
    def load(cls, key: str = "snapper", directory: Path = habitat.SPECIES_DIR) -> Inputs:
        meta = json.loads((directory / f"{key}_hourly.json").read_text())
        body = gzip.decompress((directory / f"{key}_hourly.bin.gz").read_bytes())
        return cls(habitat.load_species(key, directory), meta, body)


def index_code(index: int, season_weight: float, parts: list[tuple[int, float]]) -> int:
    """habitat.hourly_index over stored values: the season's stored index, and each
    hourly factor's stored value with its weight. Returns the stored hourly index."""
    total = season_weight * _LOG[index] + sum(weight * _LOG[code] for code, weight in parts)
    return habitat.stored(exp(total / season_weight))


def temperature_of(marine: list | None, day: list) -> dict:
    """The water temperature a day is rated on, and whether there is one.

    marine is the parsed Open-Meteo marine forecast, one point for each zone. The figure
    is the mean over the day of the hours' means across the zones: one for the whole
    map, because the three zones' figures are all for the open bay. It is a forecast
    model's sea surface temperature; the species file says what that leaves out.
    """
    rule = config.HABITAT_HOURS
    means = []
    for t in day:
        values = [v for point in marine or [] if (v := point[_SST].get(t)) is not None]
        if values:
            means.append(sum(values) / len(values))
    if not means or len(means) < rule["sst_min_share"] * len(day):
        return {"state": "missing", "sst_c": None, "hours": len(means)}
    sst = publish.rounded(sum(means) / len(means), 1)
    low, high = rule["sst_range_c"]
    state = "ok" if low <= sst <= high else "out_of_range"
    return {"state": state, "sst_c": sst, "hours": len(means)}


class Tide:
    """The tide's movement at the points the tidal cells take, an hour at a time."""

    def __init__(self, inputs: Inputs, constants: currents.Constants):
        points = inputs.columns["points"]
        if len(points) and constants.usual_peak is None:
            raise ValueError("the tide's constants hold no usual peak")
        self.factor = inputs.tide
        self.constants = constants
        self.u = [[row[p] for p in points] for row in constants.u]
        self.v = [[row[p] for p in points] for row in constants.v]
        self.peak = [constants.usual_peak[p] for p in points]

    def factors(self, day: list) -> bytes:
        """For each hour of a day, the tide factor at each point, as stored values.

        An hour's current is the average of the speeds at the moments tiderun.py uses,
        so the hour that holds the turn of the tide comes out slack here too.
        """
        near = [timedelta(minutes=minutes) for minutes in config.TIDE_RUN["near_minutes"]]
        out = bytearray()
        for t in day:
            speed = [0.0] * len(self.peak)
            for offset in near:
                weights = self.constants.weights(t + offset)
                east = currents.combine(weights, self.u)
                north = currents.combine(weights, self.v)
                speed = [s + hypot(e, n) for s, e, n in zip(speed, east, north, strict=True)]
            out.extend(
                habitat.stored(self.factor.suitability(s / len(near) / peak, ""))
                for s, peak in zip(speed, self.peak, strict=True)
            )
        return bytes(out)


def build_day(inputs: Inputs, season: str, hours: int, tide: bytes, cold: float | None) -> dict:
    """The index and the factors of one day: the "index", "day" and "factors" of its file.

    tide is Tide.factors' answer for the day's hours; cold is how cold the day's water
    counts as, from 0 to 1, or None when there is no temperature to go on.
    """
    columns = inputs.columns
    rows = range(len(columns["cell"]))
    season_weight = [inputs.meta["season_weights"][n] for n in columns["season_weight"]]
    index = columns[f"index_{season}"]

    # The water temperature: what cold water leaves of each cell's score on the factor
    # it mixes, stored and read back like every other factor.
    chilled = [FULL] * len(rows)
    weight_cold = 0.0
    if inputs.cold is not None and cold:
        weight_cold = inputs.cold.weight
        own, towards = columns[f"mixed_{season}"], columns[f"mixed_{inputs.cold.spec['towards']}"]
        for r in rows:
            if own[r] and towards[r]:
                left = habitat.held_back(
                    habitat.unstored(own[r]), habitat.unstored(towards[r]), cold
                )
                chilled[r] = habitat.stored(left)
    lowered = [r for r in rows if chilled[r] < FULL]
    day = None
    if lowered:
        mask = bytearray((inputs.meta["grid"]["ncols"] * inputs.meta["grid"]["nrows"] + 7) // 8)
        for r in lowered:
            cell = columns["cell"][r]
            mask[cell >> 3] |= 0x80 >> (cell & 7)
        day = {
            "cells": base64.b64encode(mask).decode(),
            "count": len(lowered),
            "index": packed(
                index_code(index[r], season_weight[r], [(chilled[r], weight_cold)]) for r in lowered
            ),
        }

    # The tide: each tidal cell's index for each hour, from the factor at its point.
    weight_tide = inputs.tide.weight if inputs.tide is not None else 0.0
    tidal = [r for r in rows if columns["tide_weight"][r]]
    points = len(columns["points"])
    if len(tide) != hours * points:
        raise ValueError("the tide factors do not match the day's hours")
    # log(index) = base + share * log(tide factor), with the division already made.
    base = [
        (season_weight[r] * _LOG[index[r]] + weight_cold * _LOG[chilled[r]]) / season_weight[r]
        for r in tidal
    ]
    share = [
        weight_tide * habitat.unstored(columns["tide_weight"][r]) / season_weight[r] for r in tidal
    ]
    place = [columns["tide_point"][r] - 1 for r in tidal]
    by_hour = bytearray()
    for hour in range(hours):
        logs = [_LOG[code] for code in tide[hour * points : (hour + 1) * points]]
        by_hour.extend(
            habitat.stored(exp(b + s * logs[p])) for b, s, p in zip(base, share, place, strict=True)
        )
    return {
        "index": base64.b64encode(by_hour).decode(),
        "day": day,
        "factors": {
            "tide": {"by": "point", "state": "ok", "values": base64.b64encode(tide).decode()},
            "temperature": {
                "by": "day",
                "values": packed(chilled[r] for r in lowered) if lowered else None,
            },
        },
    }


def packed(codes) -> str:
    return base64.b64encode(bytes(codes)).decode()


def day_name(species: str, date: str, version: str) -> str:
    return f"habitat_{species}_{date}_{version}.json"


def read_day(path: Path) -> dict:
    """A day's file as it stands, or {} if there is none that can be read."""
    try:
        document = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return document if isinstance(document, dict) else {}


def publish_into(
    published: Path, inputs: Inputs, constants, marine: list | None, hours: list, now
) -> dict:
    """Write the days that are missing or whose temperature has changed, then the index,
    and drop days that have gone.

    A day's tide never changes while the inputs do not, so it is worked out once and
    kept: a day whose forecast temperature has moved is made again from the tide factors
    already in its file. The index is written last and names only files that are there.
    """
    meta = inputs.meta
    if meta["tide_version"] not in (None, constants.meta["version"]):
        raise ValueError(
            "the tide model has been rebuilt since the habitat build: "
            "run scripts/build_habitat.py and commit what it writes"
        )
    species = inputs.species
    version = meta["version"]
    tide = None
    listed = []
    for date, day in currents.local_days(hours).items():
        name = day_name(species.key, date, version)
        stamps = [publish.iso_minute(t) for t in day]
        season = species.season_of(int(date[5:7]))
        temperature = temperature_of(marine, day)
        cold = None
        if temperature["state"] == "ok" and inputs.cold is not None:
            # Rounded first, so the factor agrees with the figure the file gives.
            cold = publish.rounded(habitat.how_cold(inputs.cold, temperature["sst_c"]), 2)
        temperature["cold"] = cold
        said = {"state": temperature["state"], "cold": cold}

        path = published / name
        old = read_day(path)
        same_tide = (
            old.get("schema") == 1 and old.get("version") == version and old.get("hours") == stamps
        )
        # The tide factors of a file made from the same inputs for the same hours.
        kept = b""
        if same_tide:
            try:
                kept = base64.b64decode(old["factors"]["tide"]["values"])
                old_said = {key: old["factors"]["temperature"][key] for key in said}
            except (KeyError, TypeError, ValueError):
                same_tide = False
        same_tide = same_tide and len(kept) == len(day) * len(inputs.columns["points"])
        if not (same_tide and old_said == said):
            if same_tide:
                factors = kept
            else:
                tide = tide or Tide(inputs, constants)
                factors = tide.factors(day)
            body = build_day(inputs, season, len(day), factors, cold)
            body["factors"]["temperature"] |= said
            publish.write_json(
                path,
                {
                    "schema": 1,
                    "species": species.key,
                    "date": date,
                    "season": season,
                    "version": version,
                    "hours": stamps,
                }
                | body,
            )
        listed.append(
            {
                "date": date,
                "file": name,
                "season": season,
                "hours": stamps,
                "temperature": temperature,
            }
        )
    index = {
        "schema": 1,
        "generated_at": publish.iso_second(now),
        "species": species.key,
        "version": version,
        "tide_version": meta["tide_version"],
        "on_trial": True,
        "temperature": {
            "what": "Open-Meteo marine sea surface temperature: a forecast model's figure "
            "for the open bay, averaged over each day and over the forecast's places",
            "range_c": list(config.HABITAT_HOURS["sst_range_c"]),
        },
        "days": listed,
    }
    publish.write_json(published / "habitat_hours.json", index)
    # A page that loaded the index an hour ago may still ask for the day before.
    keep = {entry["file"] for entry in listed}
    yesterday = (hours[0].astimezone(config.NZ).date() - timedelta(days=1)).isoformat()
    pattern = rf"habitat_{species.key}_(\d{{4}}-\d\d-\d\d)_[0-9a-f]{{8}}\.json"
    for path in published.glob(f"habitat_{species.key}_*.json"):
        match = re.fullmatch(pattern, path.name)
        if match and path.name not in keep and match.group(1) < yesterday:
            path.unlink()
    return index
