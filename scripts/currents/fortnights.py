"""Each 15 days of a run held out in turn, to see whether the fit's waves are enough all
year round.

harmonics.py holds out the last 15 days of a run and rebuilds them from the rest. That is
one fortnight. What a fit leaves out comes and goes over months, so one fortnight can
flatter a run or wrong it. This does the same for every 15 days of the run, at a few
points of the mesh.

On the cluster, where the model's output is, with the mesh points compare.py prints:

    python fortnights.py series RUN_DIR SERIES.npz NODE[,NODE...]

Then anywhere, with a label for each run and the points' names in the same order:

    uv run python scripts/currents/fortnights.py gauge,home_point LABEL=SERIES.npz ...
"""

from __future__ import annotations

import glob
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DAYS = 15
FIELDS = {"elevation": "e", "depthAverageVelX": "u", "depthAverageVelY": "v"}


def series(run: str, out: str, nodes: str) -> None:
    """The hourly level and current at a few mesh points, from a run's output."""
    import netCDF4

    wanted = np.array([int(n) for n in nodes.split(",")])
    low, high = int(wanted.min()), int(wanted.max()) + 1
    files = sorted(glob.glob(f"{run}/outputs/out2d_*.nc"), key=lambda p: int(p.split("_")[-1][:-3]))
    seconds, parts = [], {key: [] for key in FIELDS.values()}
    for path in files:
        with netCDF4.Dataset(path) as nc:
            seconds.append(nc["time"][:].data)
            for name, key in FIELDS.items():
                block = np.ma.filled(nc[name][:, low:high], np.nan)
                parts[key].append(block[:, wanted - low].astype(np.float32))
    joined = {key: np.concatenate(blocks) for key, blocks in parts.items()}
    np.savez_compressed(out, seconds=np.concatenate(seconds), nodes=wanted, **joined)


def held_out(path: str) -> np.ndarray:
    """For each 15 days, counted back from the end of the run, and each point: how far
    the rest of the run's fit is from the level (m) and from the current (m/s), rms."""
    from breamfish import harmonic
    from currents import analysis
    from currents.harmonics import SKIP_DAYS, START

    data = np.load(path)
    keep = data["seconds"] >= SKIP_DAYS * 86400
    seconds = data["seconds"][keep]
    times = [START + timedelta(seconds=float(s)) for s in seconds]
    design = analysis.design(times, harmonic.NAMES, False)
    back = (seconds[-1] - seconds) // (DAYS * 86400)
    # The first hour of the last 15 days belongs to them, as in harmonics.py.
    back[seconds >= seconds[-1] - DAYS * 86400] = 0
    out = []
    for block in range(int((seconds[-1] - seconds[0]) // (DAYS * 86400))):
        held = back == block
        solve = np.linalg.pinv(design[~held])
        error = {}
        for key in FIELDS.values():
            values = np.nan_to_num(data[key][keep].astype(float))
            miss = design[held] @ (solve @ values[~held]) - values[held]
            error[key] = np.sqrt((miss**2).mean(0))
        out.append(np.stack([error["e"], np.hypot(error["u"], error["v"])]))
    return np.array(out)


def main(names: str, *runs: str) -> None:
    labels = [run.partition("=")[0] for run in runs]
    errors = [held_out(run.partition("=")[2]) for run in runs]
    for j, name in enumerate(names.split(",")):
        print(f"\n{name}: level in cm, then current in m/s, for {', '.join(labels)}")
        for block in range(len(errors[0])):
            level = "  ".join(f"{100 * e[block, 0, j]:.2f}" for e in errors)
            current = "  ".join(f"{e[block, 1, j]:.4f}" for e in errors)
            last = "  the last 15 days" if block == 0 else ""
            print(f"  {block:2d}   {level}     {current}{last}")
        level = "  ".join(f"{100 * np.sqrt((e[:, 0, j] ** 2).mean()):.2f}" for e in errors)
        current = "  ".join(f"{np.sqrt((e[:, 1, j] ** 2).mean()):.4f}" for e in errors)
        print(f"  all  {level}     {current}  rms over the {len(errors[0])}")


if __name__ == "__main__":
    if sys.argv[1] == "series":
        series(*sys.argv[2:5])
    else:
        main(*sys.argv[1:])
