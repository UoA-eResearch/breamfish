"""Harmonic analysis: from a series to constituents, by least squares, and back to a
year of the series for the figures quoted of it."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import numpy as np

from breamfish import harmonic

# The year the quoted figures are taken over, every quarter of an hour.
YEAR_START = datetime(2026, 1, 1, tzinfo=UTC)
YEAR_HOURS = np.arange(0, 24 * 365, 0.25)
# One tide, flood or ebb, is 12.4 hours: 50 quarter hours.
TIDE_STEPS = 50


def nodal_days(name: str, start: datetime, hours: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(f, u in degrees) of a wave at each of the hours after start.

    Worked once a day, at noon: the slowest of them (L2's, which follows the lunar
    perigee) moves a fifth of a degree a day.
    """
    days, which = np.unique(np.floor(np.asarray(hours) / 24).astype(int), return_inverse=True)
    f, u = np.empty(len(days)), np.empty(len(days))
    for i, day in enumerate(days):
        noon = start + timedelta(days=int(day), hours=12)
        f[i], full = harmonic.argument(name, noon, True)
        _, plain = harmonic.argument(name, noon, False)
        u[i] = (full - plain + 180) % 360 - 180
    return f[which], u[which]


def design(times: list[datetime], names, corrected: bool = True) -> np.ndarray:
    """Columns: one, then cosine and sine for each constituent, so that a fit's pair of
    coefficients is (A cos G, A sin G).

    V is taken at each time; the nodal factor and angle at each day.
    """
    hours = np.array([(t - times[0]).total_seconds() / 3600 for t in times])
    return turning(names, corrected, times[0], hours)


def fit(times, values, names, corrected: bool = True) -> dict:
    """{name: (amplitude, phase lag in degrees)}, with "Z0" the mean."""
    ok = np.isfinite(values)
    matrix = design(times, names, corrected)[ok]
    coefficients, *_ = np.linalg.lstsq(matrix, np.asarray(values)[ok], rcond=None)
    out = {"Z0": (float(coefficients[0]), 0.0)}
    for i, name in enumerate(names):
        c, s = coefficients[1 + 2 * i], coefficients[2 + 2 * i]
        out[name] = (float(math.hypot(c, s)), math.degrees(math.atan2(s, c)) % 360)
    return out


def turning(names, corrected: bool = True, start=YEAR_START, hours=YEAR_HOURS) -> np.ndarray:
    """A row for each of the hours after start: one, then for each constituent the cosine
    and sine of its angle, times its nodal factor on that day.

    A place's series is these rows times its constants (the mean, then A cos G and
    A sin G of each constituent). corrected=False leaves the nodal factor at 1, for a
    figure that belongs to no one year.
    """
    hours = np.asarray(hours, dtype=float)
    columns = [np.ones(len(hours))]
    for name in names:
        _, angle = harmonic.argument(name, start, False)
        f, u = nodal_days(name, start, hours) if corrected else (1.0, 0.0)
        turn = np.radians(angle + harmonic.speed(name) * hours + u)
        columns += [f * np.cos(turn), f * np.sin(turn)]
    return np.column_stack(columns)


def usual_peak(speed: np.ndarray) -> np.ndarray:
    """The ordinary fastest current of a tide: the median of the fastest in each tide.

    speed is a year at quarter hours, one row a time; a second axis is places.
    """
    whole = len(speed) // TIDE_STEPS * TIDE_STEPS
    tides = speed[:whole].reshape(-1, TIDE_STEPS, *speed.shape[1:]).max(axis=1)
    return np.median(tides, axis=0)


def gauge_node(constants, lonlat) -> int:
    """The model's point nearest a position, among those with water at every tide."""
    from rasterio.warp import transform

    (e,), (n,) = transform("EPSG:4326", "EPSG:2193", [lonlat[0]], [lonlat[1]])
    wet = constants["wet_fraction"] >= 0.999
    return int(np.where(wet, np.hypot(constants["x"] - e, constants["y"] - n), 1e9).argmin())
