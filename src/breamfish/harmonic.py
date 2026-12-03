"""The tide as a sum of constituents: speeds, phases and nodal corrections.

A tidal level or current is the sum, over a few dozen regular waves, of

    f * A * cos(V + u - G)

A and G (amplitude and phase lag on Greenwich) belong to the place and do not change. V
is the wave's own angle at the moment, from the positions of the sun and moon; f and u
are its slow adjustment over the moon's 18.6 year cycle. Standard library only: the
server predicts with this.

The angles are the usual ones (Doodson and Schureman; as tabulated in Pugh, "Tides,
Surges and Mean Sea-Level", 1987, table 4:1 and 4:3). tests/test_harmonic.py checks them
against tabulated speeds; they were also checked by fitting the Marsden Point gauge of
1985 and LINZ's predictions for 2026 and finding the same constants (docs/currents.md).
"""

import math
from datetime import UTC, datetime

# For each constituent: multiples of (T, s, h, p), where T is 15 degrees an hour from
# 00:00 UTC, s the moon's mean longitude, h the sun's and p the lunar perigee's; a
# constant in degrees; and which nodal correction it takes.
PRIMARY = {
    "Q1": ((1, -3, 1, 1), 270.0, "O1"),
    "O1": ((1, -2, 1, 0), 270.0, "O1"),
    "P1": ((1, 0, -1, 0), 270.0, None),
    "K1": ((1, 0, 1, 0), 90.0, "K1"),
    "2N2": ((2, -4, 2, 2), 0.0, "M2"),
    "N2": ((2, -3, 2, 1), 0.0, "M2"),
    "M2": ((2, -2, 2, 0), 0.0, "M2"),
    "S2": ((2, 0, 0, 0), 0.0, None),
    "K2": ((2, 0, 2, 0), 0.0, "K2"),
}
# Waves made in shallow water, where the ones above work on each other: each is a sum of
# them, or one taken from another (2MS2 is twice M2 less S2). The sun and moon also make
# waves at the speeds of 2MS2 and 2MN2, called mu2 and L2. The tide model is not driven
# with those, so what it has at these speeds was made in shallow water.
COMPOUND = {
    "MSf": {"S2": 1, "M2": -1},
    "2MS2": {"M2": 2, "S2": -1},
    "2MN2": {"M2": 2, "N2": -1},
    "MO3": {"M2": 1, "O1": 1},
    "MK3": {"M2": 1, "K1": 1},
    "MN4": {"M2": 1, "N2": 1},
    "M4": {"M2": 2},
    "MS4": {"M2": 1, "S2": 1},
    "S4": {"S2": 2},
    "2MN6": {"M2": 2, "N2": 1},
    "M6": {"M2": 3},
    "2MS6": {"M2": 2, "S2": 1},
    "M8": {"M2": 4},
}
NAMES = (*PRIMARY, *COMPOUND)

# Degrees an hour. T is the hour angle; the rest are the mean motions of s, h and p.
RATES = (15.0, 0.5490165, 0.0410686, 0.0046418)
EPOCH = datetime(2000, 1, 1, 12, tzinfo=UTC)


def cosd(degrees: float) -> float:
    return math.cos(math.radians(degrees))


def sind(degrees: float) -> float:
    return math.sin(math.radians(degrees))


def speed(name: str) -> float:
    """Degrees an hour."""
    if name in COMPOUND:
        return sum(n * speed(part) for part, n in COMPOUND[name].items())
    return sum(n * rate for n, rate in zip(PRIMARY[name][0], RATES, strict=True))


def astronomy(t: datetime) -> tuple[float, float, float, float, float]:
    """(T, s, h, p, N) in degrees at t: see PRIMARY; N is the moon's ascending node."""
    days = (t - EPOCH).total_seconds() / 86400
    midnight = t.replace(hour=0, minute=0, second=0, microsecond=0)
    hours = (t - midnight).total_seconds() / 3600
    return (
        15.0 * hours,
        218.3164477 + 13.17639648 * days,
        280.4664567 + 0.98564736 * days,
        83.3532465 + 0.11140353 * days,
        125.0445479 - 0.05295377 * days,
    )


def nodal(kind: str | None, node: float) -> tuple[float, float]:
    """(f, u) for a class of constituent, u in degrees."""
    c, s = math.cos(math.radians(node)), math.sin(math.radians(node))
    if kind == "M2":
        return 1.0 - 0.037 * c, -2.1 * s
    if kind == "K2":
        return 1.024 + 0.286 * c, -17.7 * s
    if kind == "K1":
        return 1.006 + 0.115 * c, -8.9 * s
    if kind == "O1":
        return 1.009 + 0.187 * c, 10.8 * s
    return 1.0, 0.0


def argument(name: str, t: datetime, corrected: bool = True) -> tuple[float, float]:
    """(f, V + u) at t, the angle in degrees. corrected=False leaves out the nodal part."""
    if name in COMPOUND:
        f, angle = 1.0, 0.0
        for part, n in COMPOUND[name].items():
            pf, pa = argument(part, t, corrected)
            # A wave taken away still adds its share of the moon's slow change in size;
            # only its angle is taken off.
            f *= pf ** abs(n)
            angle += n * pa
        return f, angle % 360.0
    multiples, constant, kind = PRIMARY[name]
    *angles, node = astronomy(t)
    angle = constant + sum(n * a for n, a in zip(multiples, angles, strict=True))
    f, u = nodal(kind, node) if corrected else (1.0, 0.0)
    return f, (angle + u) % 360.0
