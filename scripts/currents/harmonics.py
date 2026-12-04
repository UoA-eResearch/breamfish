"""From the model's hourly output to tidal constants at every node of the mesh.

Run on the cluster, where the output is (about 5 GB):

    python harmonics.py RUN_DIR OUT.npz [WAVES]

with this directory's parent and src/ on PYTHONPATH. Days before SKIP_DAYS are the model
filling up and settling and are not used. The last CHECK_DAYS are held back: the
constants are fitted without them and then used to predict them, which is the test of
whether the list of constituents is long enough. WAVES is a list to fit in place of all
that harmonic.py knows, with commas between, for trying a shorter list on the same days.

T2 is 0.041 degrees an hour from S2, the closest pair: one turn in a year, so the fit
needs a year of output. A shorter run has to be given a list without T2.
"""

from __future__ import annotations

import glob
import sys
from datetime import UTC, datetime, timedelta

import numpy as np

from breamfish import harmonic
from currents import analysis

START = datetime(2026, 1, 1, tzinfo=UTC)
SKIP_DAYS = 3
CHECK_DAYS = 15
FIELDS = {"elevation": "e", "depthAverageVelX": "u", "depthAverageVelY": "v"}


def main(run: str, out: str, waves: str = "") -> None:
    import netCDF4

    files = sorted(glob.glob(f"{run}/outputs/out2d_*.nc"), key=lambda p: int(p.split("_")[-1][:-3]))
    seconds, parts = [], {k: [] for k in FIELDS.values()}
    wet = None
    for path in files:
        with netCDF4.Dataset(path) as nc:
            t = nc["time"][:].data
            keep = t >= SKIP_DAYS * 86400
            seconds.append(t[keep])
            for name, key in FIELDS.items():
                parts[key].append(np.ma.filled(nc[name][:][keep], np.nan).astype(np.float32))
            dry = np.asarray(nc["dryFlagNode"][:][keep] > 0.5)
            wet = (~dry).sum(0) if wet is None else wet + (~dry).sum(0)
            x, y, depth = (
                nc[k][:].data for k in ("SCHISM_hgrid_node_x", "SCHISM_hgrid_node_y", "depth")
            )
    seconds = np.concatenate(seconds)
    times = [START + timedelta(seconds=float(s)) for s in seconds]
    fitted = seconds < seconds[-1] - CHECK_DAYS * 86400
    names = tuple(waves.split(",")) if waves else harmonic.NAMES
    assert set(names) <= set(harmonic.NAMES), "a wave harmonic.py does not know"
    train = analysis.design([t for t, k in zip(times, fitted, strict=True) if k], names, False)
    # The test days' columns continue the same angles.
    full = analysis.design(times, names, False)
    assert np.allclose(full[: fitted.sum()], train)
    print(len(times), "hours,", int(fitted.sum()), "fitted; condition", np.linalg.cond(train))
    result = {
        "x": x,
        "y": y,
        "depth_msl": depth,
        "wet_fraction": wet / len(times),
        "names": np.array(names),
    }
    solve = np.linalg.pinv(train)
    everything = np.linalg.pinv(full)
    for key, blocks in parts.items():
        values = np.concatenate(blocks)
        values = np.where(np.isfinite(values), values, 0.0)
        check = full[~fitted] @ (solve @ values[fitted]) - values[~fitted]
        result[f"{key}_check_rms"] = np.sqrt((check**2).mean(0)).astype(np.float32)
        result[f"{key}_max"] = np.abs(values).max(0)
        # Columns: one, then A cos G and A sin G of each constituent.
        result[f"{key}_fit"] = (everything @ values).astype(np.float32)
    np.savez_compressed(out, **result)


if __name__ == "__main__":
    main(*sys.argv[1:4])
