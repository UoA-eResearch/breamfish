"""Fits of the model set against the gauge and against each other: what the rule for
taking up a change is decided on (docs/currents.md).

    uv run python scripts/currents/compare.py LABEL=CONSTANTS.npz ...

The gauge record is fitted with every wave harmonic.py knows. A file fitted before MU2
and L2 went by those names is read under its own: 2MS2, and 2MN2 turned half a cycle.
"""

from __future__ import annotations

import cmath
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from breamfish import harmonic  # noqa: E402
from currents import analysis, check  # noqa: E402
from currents.places import GAUGE_LONLAT, PLACES  # noqa: E402

# The waves of the first fit, of 29 November 2026. A change is not to make these worse.
SIXTEEN = ("Q1", "O1", "P1", "K1", "2N2", "N2", "M2", "S2", "K2")
SIXTEEN += ("MN4", "M4", "MS4", "2MN6", "M6", "2MS6", "M8")
# A wave under its older name: (that name, how far to turn it, in degrees).
OLDER = {"MU2": ("2MS2", 0.0), "L2": ("2MN2", 180.0)}
SHOWN = ("2N2", "MU2", "N2", "NU2", "M2", "L2", "T2", "S2", "K2", "Mm", "MSf", "M4")
MIN_WET = 0.999


def wave(fit: np.ndarray, names: list[str], name: str) -> complex:
    """A wave of a fit as A cos G + i A sin G; nothing where the fit has no such wave."""
    if name in names:
        return check.pair(fit, names, name)
    older, turn = OLDER.get(name, ("", 0.0))
    if older in names:
        return check.pair(fit, names, older) * cmath.rect(1, math.radians(turn))
    return 0j


def show(z: complex) -> str:
    return f"{100 * abs(z):5.2f} cm {math.degrees(cmath.phase(z)) % 360:5.1f}"


def nodes(constants) -> dict[str, int]:
    """The model's point for the gauge and for each named place: the nearest that has
    water at every tide."""
    wet = constants["wet_fraction"] >= MIN_WET
    out = {"gauge": analysis.gauge_node(constants, GAUGE_LONLAT)}
    for place in PLACES:
        px, py = place["nztm"]
        away = np.hypot(constants["x"] - px, constants["y"] - py)
        out[place["id"]] = int(np.where(wet, away, 1e9).argmin())
    return out


def report(label: str, path: str, measured: dict) -> None:
    c = np.load(path)
    names = [str(n) for n in c["names"]]
    at = nodes(c)
    level = c["e_fit"][:, at["gauge"]]
    print(f"\n{label}: {len(names)} waves fitted; nodes {at}")
    apart = {}
    for name in harmonic.NAMES:
        a, g = measured[name]
        truth = cmath.rect(a, math.radians(g))
        model = wave(level, names, name)
        apart[name] = abs(model - truth)
        if name in SHOWN:
            gap = f"{100 * apart[name]:5.2f} cm"
            print(f"  {name:4s} model {show(model)}   gauge {show(truth)}   apart {gap}")
    # Waves of different speed do not go together, so their squares add.
    over = {
        "the sixteen": math.sqrt(sum(apart[n] ** 2 for n in SIXTEEN) / 2),
        f"the {len(apart)}": math.sqrt(sum(d**2 for d in apart.values()) / 2),
    }
    print(
        "  level against the gauge, rms:",
        ", ".join(f"{100 * v:.2f} cm over {k}" for k, v in over.items()),
    )
    m4 = wave(level, names, "M4")
    late = (math.degrees(cmath.phase(m4)) - measured["M4"][1] + 180) % 360 - 180
    print(
        f"  M4 {100 * abs(m4):.2f} cm, {late / harmonic.speed('M4') * 60:+.0f} min from the gauge's"
    )
    held = 100 * c["e_check_rms"][at["gauge"]]
    print(f"  the last 15 days, held out: level at the gauge {held:.2f} cm")
    # A year with the nodal factors at 1, as the site's usual peak is taken.
    year = analysis.turning(names, corrected=False)
    for place in PLACES:
        i = at[place["id"]]
        speed = np.hypot(year @ c["u_fit"][:, i], year @ c["v_fit"][:, i])
        held = math.hypot(c["u_check_rms"][i], c["v_check_rms"][i])
        print(
            f"  {place['id']:14s} usual peak {analysis.usual_peak(speed):.3f} m/s, "
            f"held-out current {held:.4f} m/s"
        )


def main(arguments: list[str]) -> None:
    measured = check.gauge()
    print(f"gauge fitted with {len(harmonic.NAMES)} waves")
    for argument in arguments:
        label, _, path = argument.partition("=")
        report(label, path, measured)


if __name__ == "__main__":
    main(sys.argv[1:])
