"""The habitat index: how well a cell of seabed suits a species, from published evidence.

This is the only place the index is worked out. The site displays what comes out of
here and never recomputes it.

A species file (species/snapper.toml) lists factors. Each factor turns one thing known
about a cell (its depth, its bottom type, its distance from reef) into a suitability
from 0 to 1, by a curve or a table drawn from published studies and cited there. The
index is the weighted geometric mean of the factors, so a cell is only as good as its
factors together, and every cell can show what each factor contributed.

It is a habitat index: it ranks places, and nothing here knows how many fish there
are.

A factor marked hourly (the tide, the wind against it, the water temperature) is not
part of that index. It is worked out for each hour of the forecast (habitat_hours.py)
and laid over the season's index as the catch forecast, which is on trial. hourly_index below is the
whole of how. The forecast is a ranking in the season's classes too: a figure for the
chance of a catch would need catch records to fit it to.

Standard library only: this module runs on the server.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from math import exp, inf, log
from pathlib import Path

SPECIES_DIR = Path(__file__).parent / "species"

# A suitability of exactly 0 would make the whole index 0 whatever the other factors
# say. The curves do reach 0 (snapper are not found at 200 m), and that is meant; but
# the logarithm needs a floor, and this one is far below any class boundary.
FLOOR = 1e-6

# Suitabilities and the index run from 0 to 1 and are stored in 200 steps: stored 1 is
# 0, stored 201 is 1, and stored 0 is "not rated" as in every seabed layer. The index is
# always worked out from factors that have been stored and read back, so the bars the
# site shows are exactly the numbers the index was made from.
STEPS = 200


def stored(value: float | None) -> int:
    return 0 if value is None else 1 + round(max(0.0, min(1.0, value)) * STEPS)


def unstored(code: int) -> float | None:
    return None if code == 0 else (code - 1) / STEPS


@dataclass(frozen=True)
class Factor:
    key: str
    label: str
    input: str  # the seabed layer it reads
    weight: float
    spec: dict = field(repr=False)  # the factor's whole table from the species file

    @property
    def seasonal(self) -> bool:
        return "curve" in self.spec

    @property
    def hourly(self) -> bool:
        """Worked out for each hour of the forecast, not once for a season."""
        return bool(self.spec.get("hourly"))

    def points(self, season: str) -> list[list[float]] | None:
        """The curve as [value, suitability] pairs, or None for a factor scored by class."""
        if "curve" in self.spec:
            return self.spec["curve"][season]["points"]
        return self.spec.get("points")

    def suitability(self, value, season: str) -> float | None:
        """Suitability of one cell's value; None if the factor has nothing to go on.

        value is a number for a curve, or a class key (such as "rock") for a table.
        """
        if value is None:
            return None
        points = self.points(season)
        if points is not None:
            return interpolate(points, value)
        return self.spec["scores"].get(value)


@dataclass(frozen=True)
class Species:
    key: str
    name: str
    scientific_name: str
    factors: tuple[Factor, ...]  # the season's index is made of these
    seasons: dict[str, list[int]]
    spec: dict = field(repr=False)
    hourly: tuple[Factor, ...] = ()  # and these are laid over it hour by hour

    def factor(self, key: str) -> Factor:
        for factor in self.factors + self.hourly:
            if factor.key == key:
                return factor
        raise KeyError(key)

    def season_of(self, month: int) -> str:
        for season, months in self.seasons.items():
            if month in months:
                return season
        raise ValueError(f"no season holds month {month}")


def load_species(key: str, directory: Path = SPECIES_DIR) -> Species:
    spec = tomllib.loads((directory / f"{key}.toml").read_text())
    every = tuple(
        Factor(f["key"], f["label"], f["input"], float(f["weight"]), f) for f in spec["factor"]
    )
    factors = tuple(f for f in every if not f.hourly)
    hourly = tuple(f for f in every if f.hourly)
    check(spec, factors)
    check_hourly(spec, factors, hourly)
    return Species(
        spec["key"], spec["name"], spec["scientific_name"], factors, spec["seasons"], spec, hourly
    )


def check(spec: dict, factors: tuple[Factor, ...]) -> None:
    """Refuse a species file that would give a wrong index without anyone noticing."""
    months = sorted(m for months in spec["seasons"].values() for m in months)
    if months != list(range(1, 13)):
        raise ValueError("the seasons must hold each month of the year exactly once")
    for factor in factors:
        if factor.weight <= 0:
            raise ValueError(f"{factor.key}: weight must be above zero")
        curves = (
            [factor.points(season) for season in spec["seasons"]]
            if factor.seasonal
            else [factor.points("")]
        )
        for points in curves:
            if points is None:
                scores = factor.spec.get("scores")
                if not scores or not all(0 <= s <= 1 for s in scores.values()):
                    raise ValueError(f"{factor.key}: needs points, or scores from 0 to 1")
                continue
            check_curve(factor.key, points)
        check_evidence(spec, factor)


def check_curve(key: str, points) -> None:
    values = [p[0] for p in points or []]
    if len(values) < 2 or values != sorted(set(values)):
        raise ValueError(f"{key}: curve values must increase")
    if not all(0 <= p[1] <= 1 for p in points):
        raise ValueError(f"{key}: suitability must be from 0 to 1")


def check_evidence(spec: dict, factor: Factor) -> None:
    for item in factor.spec.get("evidence", []):
        if item["ref"] not in spec["reference"]:
            raise ValueError(f"{factor.key}: evidence cites unknown reference {item['ref']}")


def check_hourly(spec: dict, factors: tuple[Factor, ...], hourly: tuple[Factor, ...]) -> None:
    """The same for the hourly factors. There are three kinds: a curve of its own, counted
    where a second curve says (the tide); a mix of two seasons' curves of one of the
    season's factors (the water temperature); and three curves multiplied together,
    counted where another hourly factor is (the wind against the tide)."""
    for factor in hourly:
        if factor.weight <= 0:
            raise ValueError(f"{factor.key}: weight must be above zero")
        check_evidence(spec, factor)
        if "against" in factor.spec:
            for table in ("wind", "against", "running"):
                check_curve(f"{factor.key}.{table}", factor.spec.get(table, {}).get("points"))
            if not 0 <= factor.spec.get("lowest", -1) < 1:
                raise ValueError(f"{factor.key}: needs a lowest value from 0 to under 1")
            where = [f for f in hourly if f.key == factor.spec.get("counts_with")]
            if not where or "counts" not in where[0].spec:
                raise ValueError(f"{factor.key}: must count with a factor that says where")
        elif "cold" in factor.spec:
            check_curve(factor.key, factor.spec["cold"].get("points"))
            of = [f for f in factors if f.key == factor.spec.get("of") and f.seasonal]
            if not of or factor.spec.get("towards") not in spec["seasons"]:
                raise ValueError(f"{factor.key}: needs a seasonal factor and a season to mix")
            # Only then is the hourly index the season's with that factor's score mixed.
            if factor.weight != of[0].weight:
                raise ValueError(f"{factor.key}: must weigh the same as {of[0].key}")
        else:
            check_curve(factor.key, factor.spec.get("points"))
            counts = factor.spec.get("counts", {})
            check_curve(factor.key, counts.get("points"))
            if not counts.get("within_m", 0) > 0:
                raise ValueError(f"{factor.key}: needs a distance to count within")


def interpolate(points: list[list[float]], value: float) -> float:
    """Straight lines between the points; the end values hold beyond the ends."""
    if value <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):
        if value <= x1:
            return y0 + (y1 - y0) * (value - x0) / (x1 - x0)
    return points[-1][1]


def combine(parts: dict[str, float | None], weights: dict[str, float]) -> float | None:
    """The weighted geometric mean of the suitabilities that exist.

    parts maps a factor's key to its suitability, or None where it has no data; those
    are left out and the rest carry the mean. None if no factor has anything.
    """
    total = weight = 0.0
    for key, value in parts.items():
        if value is None:
            continue
        total += weights[key] * log(max(value, FLOOR))
        weight += weights[key]
    if weight == 0:
        return None
    return exp(total / weight)


# --- By the hour ---------------------------------------------------------------------------


def hourly_index(
    season_index: float, season_weight: float, parts: list[tuple[float, float]]
) -> float:
    """The season's index with the hour's factors laid over it.

    parts holds (suitability, weight) for each hourly factor that applies to the cell;
    season_weight is the weight of the season's factors that had data for it. Each
    hourly factor's weighted logarithm is added to the season's sum, and the sum is
    still divided by the season's weight alone. So with every hourly factor at 1 this is
    the season's index exactly, a factor can only lower it, and an hourly factor counts
    for as much as a season's factor of the same weight.

    Dividing by all the weights instead would make it a mean of more things, and a
    factor at 1 would then pull a cell's index up, most where it counts most: water
    would climb the ranking for having a tide at all.
    """
    total = season_weight * log(max(season_index, FLOOR))
    for value, weight in parts:
        total += weight * log(max(value, FLOOR))
    return exp(total / season_weight)


def how_cold(factor: Factor, temperature: float) -> float:
    """From 1 (as cold as the season the factor mixes towards) to 0 (not cold)."""
    return interpolate(factor.spec["cold"]["points"], temperature)


def held_back(own: float, towards: float, cold: float) -> float:
    """What cold water leaves of a cell's score on a seasonal factor, as a factor.

    own is the score its season's curve gives it and towards the score the other
    season's curve gives it. Fully cold, the cell scores the lower of the two; not cold,
    its own; between, a straight mix. The answer times `own` is that score, so with the
    same weight as the seasonal factor the hourly index is the season's index with that
    score put in its place. Never above 1: cold water raises nothing.
    """
    if own <= 0 or towards >= own:
        return 1.0
    return 1.0 - cold * (1.0 - towards / own)


def off_against(wind_from: float, flowing_to: float) -> float:
    """How far a wind is from dead against a current, in degrees from 0 to 180.

    wind_from is where the wind blows from and flowing_to where the water is going, both
    clockwise from north. A wind from exactly where the water is going meets it head on:
    0. A wind going the same way as the water: 180.
    """
    return abs((wind_from - flowing_to + 180.0) % 360.0 - 180.0)


def wind_against(factor: Factor, wind_kn: float, off_deg: float, share: float) -> float:
    """The wind-against-tide factor for one hour at one place.

    wind_kn is the wind's speed, off_deg how far it is from dead against the current
    (off_against), and share the current as a share of its usual peak there. Each has
    a table in the species file that says how much it counts, from 0 to 1; the three
    are multiplied, so the factor is 1 unless all three hold at once: enough wind,
    against the tide, and the tide running. With all three in full it is the factor's
    lowest value. Never above 1: wind with the tide raises nothing.
    """
    spec = factor.spec
    strength = (
        interpolate(spec["wind"]["points"], wind_kn)
        * interpolate(spec["against"]["points"], off_deg)
        * interpolate(spec["running"]["points"], share)
    )
    return 1.0 - strength * (1.0 - spec["lowest"])


def fifths(values: list[float]) -> list[float]:
    """Four boundaries that split the values into five classes, as near to a fifth each
    as the values allow. A value at or above a boundary is in the class above it.

    Cells with the same value always share a class, and many do: where the curves are
    flat, a third of the bay can have one index. Such a block goes to the class its
    middle falls in, so a large block of average water is classed as the middle, not
    pushed up to the class its lower edge touches. A class nothing reaches leaves its
    boundary at the next one up, or at infinity if nothing is above it.
    """
    ranked = sorted(values)
    n = len(ranked)
    if not n:
        raise ValueError("no values to class")
    breaks = [inf] * 4
    start = 0
    while start < n:
        end = start + 1
        while end < n and ranked[end] == ranked[start]:
            end += 1
        fifth = min(4, int((start + end) / 2 / n * 5))  # 0 is the lowest class
        for boundary in range(fifth):
            breaks[boundary] = min(breaks[boundary], ranked[start])
        start = end
    return breaks


def class_of(value: float, breaks: list[float]) -> int:
    """1 (lowest) to len(breaks) + 1 (highest)."""
    return 1 + sum(value >= b for b in breaks)


# --- Checking the index against places snapper were recorded ------------------------------


def auc(present: list[float], background: list[float]) -> float:
    """The chance that the index at a place where the species was recorded is higher
    than at a place picked at random from the background (a tie counts half).

    0.5 is no better than chance; 1 means every record sits above all the background.
    """
    from bisect import bisect_left, bisect_right

    ranked = sorted(background)
    n = len(ranked)
    if not present or not n:
        raise ValueError("needs records and a background")
    below = sum((bisect_left(ranked, v) + bisect_right(ranked, v)) / 2 for v in present)
    return below / (n * len(present))
