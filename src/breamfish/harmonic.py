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
MU2, NU2, L2 and T2 and the nodal correction of L2 are as in pyTMD
(https://github.com/pyTMD/pyTMD, constituents.py and data/doodson.json, read at commit
67db6bcb47 of 2 December 2026).
"""

import math
from datetime import UTC, datetime

# For each constituent: multiples of (T, s, h, p, p1), where T is 15 degrees an hour from
# 00:00 UTC, s the moon's mean longitude, h the sun's, p the lunar perigee's and p1 the
# sun's perigee's; a constant in degrees; and which nodal correction it takes.
PRIMARY = {
    "Q1": ((1, -3, 1, 1, 0), 270.0, "O1"),
    "O1": ((1, -2, 1, 0, 0), 270.0, "O1"),
    "P1": ((1, 0, -1, 0, 0), 270.0, None),
    "K1": ((1, 0, 1, 0, 0), 90.0, "K1"),
    "2N2": ((2, -4, 2, 2, 0), 0.0, "M2"),
    "MU2": ((2, -4, 4, 0, 0), 0.0, "M2"),
    "N2": ((2, -3, 2, 1, 0), 0.0, "M2"),
    "NU2": ((2, -3, 4, -1, 0), 0.0, "M2"),
    "M2": ((2, -2, 2, 0, 0), 0.0, "M2"),
    "L2": ((2, -1, 2, -1, 0), 180.0, "L2"),
    "T2": ((2, 0, -1, 0, 1), 0.0, None),
    "S2": ((2, 0, 0, 0, 0), 0.0, None),
    "K2": ((2, 0, 2, 0, 0), 0.0, "K2"),
}
# Waves made in shallow water, where the ones above work on each other: each is a sum of
# them, or one taken from another (2MS2 is twice M2 less S2). Mm is the beat of M2 and N2,
# once in 27.55 days, as MSf is the beat of S2 and M2. The moon raises a small wave of
# its own at Mm's speed; here it is taken as the shallow-water one, which is what the
# tide model makes, and its nodal factor follows from its parts.
COMPOUND = {
    "Mm": {"M2": 1, "N2": -1},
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
# 2MS2 has the speed of MU2 and 2MN2 the speed of L2, and no fit can tell two waves of
# one speed apart. The fit is given the sun and moon's, which are the larger at the
# harbour entrance once the model's boundary carries them; what shallow water adds at
# those speeds is counted with them. The two stay known, for constants fitted before.
NOT_FITTED = ("2MS2", "2MN2")
NAMES = tuple(name for name in (*PRIMARY, *COMPOUND) if name not in NOT_FITTED)

# Degrees an hour. T is the hour angle; the rest are the mean motions of s, h, p and p1
# (the sun's perigee moves 1.7192 degrees a century).
RATES = (15.0, 0.5490165, 0.0410686, 0.0046418, 1.7192 / 36525 / 24)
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


def astronomy(t: datetime) -> tuple[float, float, float, float, float, float]:
    """(T, s, h, p, p1, N) in degrees at t: see PRIMARY; N is the moon's ascending node."""
    days = (t - EPOCH).total_seconds() / 86400
    midnight = t.replace(hour=0, minute=0, second=0, microsecond=0)
    hours = (t - midnight).total_seconds() / 3600
    return (
        15.0 * hours,
        218.3164477 + 13.17639648 * days,
        280.4664567 + 0.98564736 * days,
        83.3532465 + 0.11140353 * days,
        282.94 + 1.7192 * days / 36525,
        125.0445479 - 0.05295377 * days,
    )


def nodal(kind: str | None, node: float, perigee: float = 0.0) -> tuple[float, float]:
    """(f, u) for a class of constituent, u in degrees.

    L2's follows the lunar perigee as well as the node, and goes round in 4.4 years: it
    stands for two waves so close in speed that they are counted as one.
    """
    c, s = math.cos(math.radians(node)), math.sin(math.radians(node))
    if kind == "M2":
        return 1.0 - 0.037 * c, -2.1 * s
    if kind == "K2":
        return 1.024 + 0.286 * c, -17.7 * s
    if kind == "K1":
        return 1.006 + 0.115 * c, -8.9 * s
    if kind == "O1":
        return 1.009 + 0.187 * c, 10.8 * s
    if kind == "L2":
        twice, less = math.radians(2 * perigee), math.radians(2 * perigee - node)
        across = -0.25 * math.sin(twice) - 0.11 * math.sin(less) - 0.037 * s
        along = 1.0 - 0.25 * math.cos(twice) - 0.11 * math.cos(less) - 0.037 * c
        return math.hypot(across, along), math.degrees(math.atan2(across, along))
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
    f, u = nodal(kind, node, angles[3]) if corrected else (1.0, 0.0)
    return f, (angle + u) % 360.0
