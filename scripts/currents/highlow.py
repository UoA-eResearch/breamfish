"""The model's high and low waters at Marsden Point set against LINZ's predicted ones.

    uv run python scripts/currents/highlow.py TABLE.csv LABEL=CONSTANTS.npz ...

TABLE.csv is LINZ's tide table of the port for one year, as `breamfish refresh` keeps it in
data/cache/. LINZ makes it from its own constants for the port, which are newer than the
1984 to 1985 gauge record the model is otherwise checked with (check.py): the table's
heading gives their reference date. Times are to the minute and heights to 0.1 m.

For each set of constants the tide is predicted for the table's year, minute by minute,
and each of LINZ's high and low waters is matched to the nearest of its kind. If highs
and lows are late by different amounts, the tide's rise and fall are lopsided in a
different way from LINZ's, which is what the quarter-day waves (M4 and its neighbours)
decide. The gauge record's constants are put through the same sum.
"""

from __future__ import annotations

import cmath
import math
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from breamfish import harmonic, tides  # noqa: E402
from breamfish.sources import linz_tides  # noqa: E402
from currents import analysis, check  # noqa: E402
from currents.places import GAUGE_LONLAT  # noqa: E402
from seabed import depth as seabed_depth  # noqa: E402

# A match further off than this is a tide one of the two does not have.
MATCH_MIN = 120.0


def table(path: str):
    """LINZ's events: (minutes from the year's start, height in m, is it a high), the start."""
    events = tides.label_high_low(linz_tides.parse_csv(Path(path).read_bytes()))
    start = datetime(events[len(events) // 2]["t"].year, 1, 1, tzinfo=UTC)
    minutes = np.array([(e["t"] - start).total_seconds() / 60 for e in events])
    heights = np.array([e["h"] for e in events])
    return (minutes, heights, np.array([e["type"] == "high" for e in events])), start


def predicted(constants: dict, start: datetime, days: int = 365, corrected: bool = True):
    """The highs and lows of a tide summed minute by minute from {wave: (m, degrees)}:
    (minutes from start, height in m, is it a high). corrected=False leaves the moon's
    18.6 year cycle at its middle, as the model's own runs have it."""
    names = [name for name in harmonic.NAMES if name in constants]
    rows = analysis.turning(names, corrected, start, np.arange(days * 1440) / 60)
    parts = [seabed_depth.MSL_M]
    for name in names:
        size, lag = constants[name]
        parts += [size * math.cos(math.radians(lag)), size * math.sin(math.radians(lag))]
    level = rows @ np.array(parts)
    step = np.diff(level)
    turn = np.nonzero(step[:-1] * step[1:] < 0)[0] + 1
    # The top of the parabola through the three minutes round each turn.
    before, at, after = level[turn - 1], level[turn], level[turn + 1]
    shift = 0.5 * (before - after) / (before - 2 * at + after)
    return turn + shift, at - 0.25 * (before - after) * shift, step[turn - 1] > 0


def matched(ours, theirs, high: bool):
    """Each of their highs (or lows) with our nearest: minutes we are later, metres we
    are higher."""
    mine, mine_h = ours[0][ours[2] == high], ours[1][ours[2] == high]
    other, other_h = theirs[0][theirs[2] == high], theirs[1][theirs[2] == high]
    i = np.clip(np.searchsorted(mine, other), 1, len(mine) - 1)
    i = np.where(np.abs(mine[i - 1] - other) < np.abs(mine[i] - other), i - 1, i)
    ok = np.abs(mine[i] - other) < MATCH_MIN
    return (mine[i] - other)[ok], (mine_h[i] - other_h)[ok]


def report(label: str, ours, theirs, whose: str = "LINZ's") -> None:
    minutes, _, high = ours
    gap = np.diff(minutes)
    rise, fall = gap[high[1:] & ~high[:-1]].mean(), gap[~high[1:] & high[:-1]].mean()
    print(f"{label}: rises for {rise:.1f} min, falls for {fall:.1f}")
    if theirs is None:
        return
    late = {}
    for kind, name in ((True, "high"), (False, "low")):
        apart, taller = matched(ours, theirs, kind)
        late[name] = apart.mean()
        print(
            f"  {name:4s} waters: {late[name]:+.2f} min from {whose} (spread {apart.std():.2f}),"
            f" {100 * taller.mean():+.2f} cm (spread {100 * taller.std():.2f}),"
            f" {len(apart)} matched"
        )
    print(f"  highs later than lows by {late['high'] - late['low']:+.2f} min")


def main(table_path: str, *runs: str) -> None:
    theirs, start = table(table_path)
    print(Path(table_path).read_text(encoding="utf-8-sig").splitlines()[1].strip(", "))
    report("LINZ's table", theirs, None)
    measured = {name: pair for name, pair in check.gauge().items() if name != "Z0"}
    report("the 1984-85 gauge's constants", predicted(measured, start), theirs)
    for run in runs:
        label, _, path = run.partition("=")
        c = np.load(path)
        names = [str(n) for n in c["names"]]
        fit = c["e_fit"][:, analysis.gauge_node(c, GAUGE_LONLAT)]
        waves = {}
        for name in names:
            z = check.pair(fit, names, name)
            waves[name] = (abs(z), math.degrees(cmath.phase(z)) % 360)
        report(label, predicted(waves, start), theirs)
        # The same model with the gauge record's quarter-day waves in place of its own.
        swapped = waves | {name: measured[name] for name in ("MN4", "M4", "MS4")}
        report(f"{label}, with the gauge's MN4, M4 and MS4", predicted(swapped, start), theirs)


if __name__ == "__main__":
    main(*sys.argv[1:])
