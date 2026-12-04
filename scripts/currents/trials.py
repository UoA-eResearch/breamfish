"""A short trial run of the model set against the same days of another run.

    uv run python scripts/currents/trials.py DAYS BASE=SERIES.npz TRIAL=SERIES.npz ...

Each SERIES.npz is the hourly level and current at a few mesh points, as
`fortnights.py series` writes it, with the gauge's point first and Home Point's second
(compare.py prints the points). The first run named is the one the others are set
against. Every run is cut to its first DAYS days and fitted the same way: the hours after
the first three days, with the waves that 30 days can tell apart.

For each run: the shallow-water waves at the gauge and how far its M4 is from the first
run's and from the gauge record's; when its high and low waters come against the first
run's; and the ordinary peak of the current at the second point.
"""

from __future__ import annotations

import cmath
import math
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from currents import analysis, check, highlow  # noqa: E402
from currents.harmonics import SKIP_DAYS, START  # noqa: E402

WAVES = ("O1", "K1", "N2", "M2", "S2", "Mm", "MSf", "MN4", "M4", "MS4", "2MN6", "M6", "2MS6")
SHOWN = ("M2", "MN4", "M4", "MS4", "M6")
BEGIN = START + timedelta(days=SKIP_DAYS)


def fitted(path: str, days: float) -> dict[str, np.ndarray]:
    """The fit of each of e, u and v: a column for each point of the series."""
    data = np.load(path)
    keep = (data["seconds"] >= SKIP_DAYS * 86400) & (data["seconds"] < days * 86400)
    times = [START + timedelta(seconds=float(s)) for s in data["seconds"][keep]]
    design = analysis.design(times, WAVES, False)
    return {
        key: np.linalg.lstsq(design, np.nan_to_num(data[key][keep].astype(float)), rcond=None)[0]
        for key in "euv"
    }


def waves(fit: np.ndarray) -> dict[str, complex]:
    return {name: check.pair(fit, WAVES, name) for name in WAVES}


def show(z: complex) -> str:
    return f"{100 * abs(z):5.2f} cm {math.degrees(cmath.phase(z)) % 360:5.1f}"


def main(days: str, *runs: str) -> None:
    span = float(days) - SKIP_DAYS
    record = check.gauge()
    record_m4 = cmath.rect(record["M4"][0], math.radians(record["M4"][1]))
    quarters = np.arange(0, span * 24, 0.25)
    rows = analysis.turning(WAVES, False, BEGIN, quarters)
    first = None
    for run in runs:
        label, _, path = run.partition("=")
        fit = fitted(path, float(days))
        level = waves(fit["e"][:, 0])
        print(f"\n{label}: " + "   ".join(f"{name} {show(level[name])}" for name in SHOWN))
        speed = np.hypot(rows @ fit["u"][:, 1], rows @ fit["v"][:, 1])
        peak = float(analysis.usual_peak(speed))
        constants = {n: (abs(z), math.degrees(cmath.phase(z)) % 360) for n, z in level.items()}
        tide = highlow.predicted(constants, BEGIN, int(span), corrected=False)
        m4 = level["M4"]
        print(f"  M4 is {100 * abs(m4 - record_m4):.2f} cm from the gauge record's")
        if first is None:
            first = (m4, peak, tide)
            print(f"  ordinary peak at the second point {peak:.3f} m/s")
            highlow.report("  its tide", tide, None)
            continue
        print(f"  M4 is {100 * abs(m4 - first[0]):.2f} cm from the first run's")
        print(
            f"  ordinary peak at the second point {peak:.3f} m/s,"
            f" {100 * (peak / first[1] - 1):+.2f}% on the first run's"
        )
        highlow.report("  its tide", tide, first[2], "the first run's")


if __name__ == "__main__":
    main(*sys.argv[1:])
