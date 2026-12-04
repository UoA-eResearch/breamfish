"""Boats counted in PlanetScope pictures by a monthly job on our own cluster. Optional.

The job (scripts/planet_monthly.py) orders a few days of 3 m pictures each month,
counts the boats in them and publishes the count: each pass, and the boats seen in
each 1 km square, at rest and under way, by the stage of the tide. No boat's position
and no picture is in it. The server is told its address through the environment. With
no address this source does not exist: nothing is fetched and nothing is said about it.

The site never depends on it. When the file is missing, late or wrong, the last good
one stays, and the map is whole without the layer.

It shows where boats were, not where fish are.
"""

import json
import math
import os
from datetime import UTC, date, datetime, timedelta

from breamfish import config
from breamfish.sources.fetch import fetch_cached

GROUPS = ("rest", "under_way")


def url() -> str | None:
    """Where the cluster publishes its count, or None if we have not been told."""
    return os.environ.get(config.PLANET_BOATS_ENV, "").strip() or None


def _count(value, most: int, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= most:
        raise ValueError(f"{what} is not a count: {value!r}")
    return value


def _number(value, low: float, high: float, what: str, optional: bool = False) -> float | None:
    if value is None and optional:
        return None
    good = isinstance(value, (int, float)) and not isinstance(value, bool)
    if not good or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{what} cannot be right: {value!r}")
    return float(value)


def _flag(value, what: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{what} is neither true nor false: {value!r}")
    return value


def _pass(entry: dict, stages: list[str]) -> dict:
    when = datetime.strptime(entry["t"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=UTC)
    day = date.fromisoformat(entry["day"])
    if when.astimezone(config.NZ).date() != day:
        raise ValueError(f"the pass of {entry['t']} is not on {entry['day']} in New Zealand")
    if entry["stage"] not in stages:
        raise ValueError(
            f"a pass has a stage of the tide that is not one of ours: {entry['stage']!r}"
        )
    most = config.PLANET_BOATS_MAX_A_PASS
    counts = {g: _count(entry[g], most, f"the pass's boats ({g})") for g in GROUPS}
    elsewhere = {
        g: _count(entry["elsewhere"][g], counts[g], f"the pass's boats elsewhere ({g})")
        for g in GROUPS
    }
    return {
        "t": when,
        "day": day,
        "weekend": _flag(entry["weekend"], "weekend"),
        "stage": entry["stage"],
        "height_m": _number(entry["height_m"], -1.0, 5.0, "the tide's height"),
        "clear": _number(entry["clear"], 0.0, 100.0, "the clear share"),
        "sun_deg": _number(entry.get("sun_deg"), 0.0, 90.0, "the sun's height", optional=True),
        "wind_kn": _number(entry.get("wind_kn"), 0.0, 150.0, "the wind", optional=True),
        "squares_seen": _count(
            entry["squares_seen"], config.PLANET_BOATS_MAX_SQUARES, "the squares seen"
        ),
        **counts,
        "elsewhere": elsewhere,
    }


def _square(entry: dict, at_stage: list[int]) -> dict:
    west, south, east, north = config.PLANET_BOATS_AREA
    ring = entry["ring"]
    if not isinstance(ring, list) or len(ring) != 4:
        raise ValueError("a square does not have four corners")
    corners = []
    for corner in ring:
        if not isinstance(corner, list) or len(corner) != 2:
            raise ValueError("a square's corner is not a longitude and a latitude")
        lon = _number(corner[0], west, east, "a square's longitude")
        lat = _number(corner[1], south, north, "a square's latitude")
        corners.append([round(lon, 6), round(lat, 6)])
    for axis in (0, 1):
        span = max(c[axis] for c in corners) - min(c[axis] for c in corners)
        if not 0 < span <= config.PLANET_BOATS_SQUARE_DEG:
            raise ValueError("a square is not about 1 km across")
    tallies = {}
    for key in ("seen", *GROUPS):
        values = entry[key]
        if not isinstance(values, list) or len(values) != len(at_stage):
            raise ValueError(f"a square's {key} does not have one entry for each stage of the tide")
        most = config.PLANET_BOATS_MAX_A_PASS
        tallies[key] = [_count(v, most, f"a square's {key}") for v in values]
    for seen, passes in zip(tallies["seen"], at_stage, strict=True):
        if seen > passes:
            raise ValueError("a square was seen on more passes than there were")
    if not sum(tallies["seen"]):
        raise ValueError("a square that no pass saw is in the file")
    for group in GROUPS:
        for boats, seen in zip(tallies[group], tallies["seen"], strict=True):
            if boats and not seen:
                raise ValueError("a square holds boats at a stage of the tide it was never seen at")
    return {"ring": corners, "fixed": _flag(entry["fixed"], "fixed"), **tallies}


def parse(body: bytes) -> dict:
    """Check the cluster's document and return what we use of it.

    It comes from a machine we run, but it is still read as something that may be
    half-written, out of date or simply wrong: every value the site would show is
    checked here, and anything unexpected raises. Only what is named here is kept, so
    nothing else the file might hold can reach the site: a square's four corners are
    the only positions that pass.
    """
    document = json.loads(body)
    if not isinstance(document, dict) or document.get("schema") != 1:
        raise ValueError("not a schema 1 boat count")
    if document.get("square_m") != 1000:
        raise ValueError("the squares are not 1 km squares")
    stages = document["stages"]
    if not isinstance(stages, list) or sorted(stages) != sorted(config.PLANET_BOATS_STAGES):
        raise ValueError("the stages of the tide are not the four we know")
    made = datetime.strptime(document["made"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)

    entries = document["passes"]
    if not isinstance(entries, list) or not 0 < len(entries) <= config.PLANET_BOATS_MAX_PASSES:
        raise ValueError("there are no passes, or too many to be right")
    passes = [_pass(entry, stages) for entry in entries]
    times = [p["t"] for p in passes]
    if sorted(set(times)) != times:
        raise ValueError("passes are repeated or out of order")
    if times[-1] > made:
        raise ValueError("a pass is later than the count it is in")
    at_stage = [sum(1 for p in passes if p["stage"] == stage) for stage in stages]

    entries = document["squares"]
    if not isinstance(entries, list) or len(entries) > config.PLANET_BOATS_MAX_SQUARES:
        raise ValueError("the squares are missing, or too many to be right")
    squares = [_square(entry, at_stage) for entry in entries]
    if len({tuple(map(tuple, s["ring"])) for s in squares}) != len(squares):
        raise ValueError("a square is in the file twice")
    # Every boat is in a square or counted as elsewhere: the two must add up.
    for group in GROUPS:
        in_squares = sum(sum(s[group]) for s in squares)
        in_passes = sum(p[group] - p["elsewhere"][group] for p in passes)
        if in_squares != in_passes:
            raise ValueError(
                f"the squares hold {in_squares} boats ({group}) and the passes {in_passes}"
            )
    for n, p in enumerate(passes):
        seen = sum(1 for s in squares if s["seen"][stages.index(p["stage"])])
        if p["squares_seen"] > seen:
            raise ValueError(f"pass {n + 1} saw more squares than the file holds for its stage")
    return {
        "made": made,
        "rules": str(document.get("rules", ""))[:40],
        "stages": stages,
        "turn_hours": _number(document["turn_hours"], 0.1, 3.0, "the hours round a turn"),
        "passes": passes,
        "squares": squares,
    }


def fetch(get, cache_dir, now) -> dict | None:
    """The newest count, as a fetch_cached result; None when no address is configured.

    A count made longer ago than config.PLANET_BOATS_MAX_AGE is not used, however
    recently it was fetched: the job writes its file on every monthly run, so a file
    that old means the job has stopped.
    """
    address = url()
    if address is None:
        return None
    result = fetch_cached(
        get,
        cache_dir,
        "cluster_boats.json",
        address,
        {},
        parse=parse,
        now=now,
        max_age=config.PLANET_BOATS_MAX_AGE,
        refetch_after=config.PLANET_BOATS_REFETCH,
    )
    if result["data"] is not None:
        made = result["data"]["made"]
        said = made.strftime("%Y-%m-%d")
        message = None
        if now - made > config.PLANET_BOATS_MAX_AGE:
            message = f"the newest count was made on {said}, too long ago to show"
        elif made - now > timedelta(days=1):
            message = f"the newest count says it was made on {said}, which has not come yet"
        if message:
            return {"data": None, "fetched_at": None, "stale": False, "message": message}
    return result
