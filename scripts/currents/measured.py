"""The model's current set against one that was measured: MacDonald Bank, inside the
harbour, on 1 and 2 June 2016 (docs/currents.md, "A measured current").

Parsons, MacDonald, Buckthought and Middleton (2018), "Do nursery habitats provide shelter
from flow for juvenile fish?", PLoS ONE 13(1): e0186889, CC BY, kept a current meter on the
bank for 28 hours. Its depth, speed and direction every ten minutes open the paper's
supporting file S1, https://doi.org/10.1371/journal.pone.0186889.s001 (a text file). Save
it under data/currents/, which is not committed, then:

    uv run python scripts/currents/measured.py CONSTANTS.npz S1.txt

The file counts time in "year days" and does not say from when or in which zone. Each
reading of it is tried against the model's level, which is known to keep time with LINZ's
tide table to a few minutes, and the one that fits is used.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from breamfish import nztm  # noqa: E402
from currents import analysis  # noqa: E402
from currents.places import GAUGE_LONLAT  # noqa: E402

# The paper's position, to three places of a degree: about 100 m.
SITE = (174.491, -35.810)
# (the number 1 January has, hours ahead of UTC): the readings of "year day" tried.
READINGS = ((1, 12), (0, 12), (1, 0), (0, 0))
NZST = timezone(timedelta(hours=12))
# Single readings jump about: speeds are compared as means over five of them, 50 minutes.
SMOOTH = np.ones(5) / 5


def table(path: str) -> np.ndarray:
    """Year day, depth (m), speed (m/s) and the bearing the water goes towards."""
    rows = []
    for line in Path(path).read_text(encoding="ascii", errors="replace").splitlines()[3:]:
        cells = line.split("\t")
        if not cells[0].strip():
            break
        rows.append([float(cell) for cell in cells[:4]])
    return np.array(rows)


def when(year_days: np.ndarray, first: int, ahead: int) -> list[datetime]:
    start = datetime(2016, 1, 1, tzinfo=UTC) - timedelta(hours=ahead)
    return [start + timedelta(days=float(day) - first) for day in year_days]


def line(east: np.ndarray, north: np.ndarray, rising: np.ndarray) -> tuple[np.ndarray, float]:
    """The line the water mostly runs along, pointing the way of the flood, and its bearing."""
    _, vectors = np.linalg.eigh(np.cov(np.vstack([east, north])))
    way = vectors[:, -1]
    if (np.where(rising, 1, -1) * (east * way[0] + north * way[1])).sum() < 0:
        way = -way
    return way, float(np.degrees(np.arctan2(way[0], way[1])) % 360)


def turns(times: list[datetime], along: np.ndarray) -> list[datetime]:
    """When a current along a line changes sign, between two readings."""
    out = []
    for i in range(len(along) - 1):
        if along[i] * along[i + 1] < 0:
            part = along[i] / (along[i] - along[i + 1])
            out.append(times[i] + (times[i + 1] - times[i]) * part)
    return out


def clock(moments: list[datetime]) -> str:
    return ", ".join(f"{m.astimezone(NZST):%d %H:%M}" for m in moments)


def main(constants_path: str, table_path: str) -> None:
    c = np.load(constants_path)
    names = [str(n) for n in c["names"]]
    measured = table(table_path)
    depth, speed, bearing = measured[:, 1], measured[:, 2], np.radians(measured[:, 3])
    gauge = analysis.gauge_node(c, GAUGE_LONLAT)

    print(f"{len(measured)} readings, year day {measured[0, 0]} to {measured[-1, 0]}")
    print("the reading of the year day, by how the depth follows the model's level at the gauge:")
    fits = {}
    for first, ahead in READINGS:
        level = analysis.design(when(measured[:, 0], first, ahead), names) @ c["e_fit"][:, gauge]
        slope, base = np.polyfit(level, depth, 1)
        fits[first, ahead] = float(np.sqrt(((slope * level + base - depth) ** 2).mean()))
        print(
            f"  1 January is day {first}, UTC+{ahead:<2d}: depth = {slope:.2f} x level + "
            f"{base:.2f} m, {100 * fits[first, ahead]:.1f} cm apart (rms)"
        )
    first, ahead = min(fits, key=fits.get)
    times = when(measured[:, 0], first, ahead)
    print(f"used: day {first}, UTC+{ahead}; from {clock(times[:1])} to {clock(times[-1:])} NZST")

    x, y = nztm.project(*SITE)
    away = np.hypot(c["x"] - x, c["y"] - y)
    node = int(np.where(c["wet_fraction"] >= 0.999, away, 1e9).argmin())
    print(
        f"the model's point: {away[node]:.0f} m away, {c['depth_msl'][node]:.2f} m below mean sea "
        f"level; measured depth {depth.min():.2f} to {depth.max():.2f} m"
    )

    design = analysis.design(times, names)
    u, v = design @ c["u_fit"][:, node], design @ c["v_fit"][:, node]
    east = np.convolve(speed * np.sin(bearing), SMOOTH, "same")
    north = np.convolve(speed * np.cos(bearing), SMOOTH, "same")
    rising = np.gradient(np.convolve(depth, np.ones(3) / 3, "same")) > 0
    rising[0], rising[-1] = rising[1], rising[-2]
    (way_m, bearing_m), (way_o, bearing_o) = line(east, north, rising), line(u, v, rising)
    along_m, along_o = east * way_m[0] + north * way_m[1], u * way_o[0] + v * way_o[1]
    print(f"the flood runs towards {bearing_m:.0f} as measured, {bearing_o:.0f} in the model")
    ratio = float(along_o @ along_m / (along_o @ along_o))
    apart = float(np.sqrt(((along_m - along_o) ** 2).mean()))
    print(
        f"each along its own line: measured = {ratio:.2f} x model, "
        f"r {np.corrcoef(along_m, along_o)[0, 1]:.2f}, {apart:.3f} m/s apart (rms)"
    )

    print("each flood and ebb, fastest and mean in m/s (measured: 50-minute means):")
    edges = [i for i in range(1, len(rising)) if rising[i] != rising[i - 1]]
    for a, b in zip([0, *edges], [*edges, len(rising)], strict=True):
        if b - a < 6:
            continue
        ours, theirs = np.hypot(u, v)[a:b], np.hypot(east, north)[a:b]
        print(
            f"  {'flood' if rising[a] else 'ebb  '} from {clock(times[a : a + 1])}, "
            f"{(b - a) / 6:.1f} h: measured {theirs.max():.2f} (one reading "
            f"{speed[a:b].max():.2f}), mean {theirs.mean():.2f}; "
            f"model {ours.max():.2f}, mean {ours.mean():.2f}"
        )
    print("the current turns, measured:", clock(turns(times, along_m)))
    print("the current turns, model:   ", clock(turns(times, along_o)))


if __name__ == "__main__":
    main(*sys.argv[1:3])
