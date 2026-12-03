"""Small waves of the ocean tide that the atlas does not carry, from the large ones it does.

The ocean answers the pull of the sun and moon smoothly from one speed to the next: a
wave's constant, divided by the size of the pull that raises it, changes little between
waves that are close in speed. So a small wave's constant can be had from its neighbours'
(Munk and Cartwright 1966). This is the usual straight-line form of that, as in pyTMD
(https://github.com/pyTMD/pyTMD, predict/ocean_load.py, read at commit 67db6bcb47 of
2 December 2026): the complex constant over the potential's amplitude, taken in a straight
line by speed between the wave on either side.

One thing was chosen here. pyTMD works from N2, M2 and S2 alone, and reaches MU2, which
is slower than N2, by carrying the line from M2 through N2 onward. EOT20 has 2N2, slower
again, so MU2 is taken between 2N2 and N2.

How far the straight line can be trusted is tested on the atlas itself, by leaving out a
wave it has and making it from the others (check_against_atlas). Off Bream Bay it does
well on the slow side of M2 and poorly near S2: docs/currents.md has the figures.
"""

from __future__ import annotations

import numpy as np

from breamfish import harmonic

# Amplitudes of the tide-raising potential (Cartwright and Edden 1973), as listed in
# pyTMD's _admittance_semi_diurnal.
POTENTIAL = {
    "2N2": 0.016011,
    "MU2": 0.019316,
    "N2": 0.121006,
    "NU2": 0.022983,
    "M2": 0.631931,
    "L2": 0.017862,
    "T2": 0.017180,
    "S2": 0.294019,
    "K2": 0.079924,
}
# The atlas's waves the line is drawn between, slowest first.
PIVOTS = ("2N2", "N2", "M2", "S2")


def infer(known: dict[str, np.ndarray], name: str, pivots=PIVOTS) -> np.ndarray:
    """The complex constant (A cos G + i A sin G) of a wave, from the pivots' constants.

    Between the pivot on either side of it by speed; beyond the last pivot, on the line
    through the last two.
    """
    speeds = [harmonic.speed(p) for p in pivots]
    want = harmonic.speed(name)
    upper = min(max(int(np.searchsorted(speeds, want)), 1), len(pivots) - 1)
    a, b = pivots[upper - 1], pivots[upper]
    share = (want - speeds[upper - 1]) / (speeds[upper] - speeds[upper - 1])
    za, zb = known[a] / POTENTIAL[a], known[b] / POTENTIAL[b]
    return POTENTIAL[name] * (za + share * (zb - za))


# Waves the atlas has, each with the pivots it is made from when it is left out: N2
# between its neighbours, 2N2 beyond the slow end, T2 between M2 and S2, K2 beyond S2.
LEFT_OUT = {
    "N2": ("2N2", "M2", "S2"),
    "2N2": ("N2", "M2", "S2"),
    "T2": PIVOTS,
    "K2": PIVOTS,
}


def check_against_atlas(known: dict[str, np.ndarray]) -> dict[str, tuple[complex, complex]]:
    """{wave: (the atlas's constant, the constant made from the other waves)}, each the
    mean over the points given."""
    return {
        name: (complex(np.mean(known[name])), complex(np.mean(infer(known, name, pivots))))
        for name, pivots in LEFT_OUT.items()
    }
