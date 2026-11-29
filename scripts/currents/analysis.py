"""Harmonic analysis: from a series to constituents, by least squares."""

from __future__ import annotations

import math
from datetime import datetime

import numpy as np

from breamfish import harmonic


def design(times: list[datetime], names, corrected: bool = True) -> np.ndarray:
    """Columns: one, then cosine and sine for each constituent, so that a fit's pair of
    coefficients is (A cos G, A sin G).

    The nodal factor and angle move by days; V is taken at each time.
    """
    columns = [np.ones(len(times))]
    hours = np.array([(t - times[0]).total_seconds() / 3600 for t in times])
    middle = times[0] + (times[-1] - times[0]) / 2
    for name in names:
        f, start = harmonic.argument(name, times[0], False)
        if corrected:
            f, mid = harmonic.argument(name, middle, True)
            _, plain = harmonic.argument(name, middle, False)
            start += mid - plain
        angle = np.radians(start + harmonic.speed(name) * hours)
        columns += [f * np.cos(angle), f * np.sin(angle)]
    return np.column_stack(columns)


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
