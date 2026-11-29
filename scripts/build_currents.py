#!/usr/bin/env python3
"""Build the tidal current constants the server predicts from.

Run by hand from the repo root when the tide model has been run again on the cluster:

    uv run python scripts/build_currents.py CONSTANTS.npz

CONSTANTS.npz is what scripts/currents/harmonics.py makes from the model's output, and
the model's mesh is in data/currents/mesh.npz. It writes

    src/breamfish/tide_currents.json     the lattice, the constituents, how it was checked
    src/breamfish/tide_currents.bin.gz   the constants, one for each point and constituent

Review the diff and commit those. The method is in docs/currents.md.
"""

from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from breamfish import harmonic  # noqa: E402

OUT = ROOT / "src" / "breamfish"
# Where the lattice is fine: the lower harbour and the entrance, at about 110 m.
# Elsewhere it widens. A row of the lattice is one latitude, a column one longitude.
LATS = [(-35.765, -35.800, 0.0020), (-35.800, -35.890, 0.0010), (-35.890, -36.100, 0.0050)]
LONS = [(174.330, 174.440, 0.0025), (174.440, 174.560, 0.0012), (174.560, 174.800, 0.0060)]
# A place that dries, even for an hour of the run, is left out: the current of an hour
# with no water there is not a current, and harmonics cannot say when there is none.
MIN_WET = 0.999
# A constituent that nowhere on the lattice reaches this is left out, in m/s.
KEEP_M_S = 0.01
UNIT_M_S = 0.0001  # what one stored step is


def axis(pieces) -> np.ndarray:
    values = []
    for start, stop, step in pieces:
        n = max(1, round(abs(stop - start) / step))
        values += list(np.linspace(start, stop, n + 1)[:-1])
    values.append(pieces[-1][1])
    return np.round(values, 5)


def on_lattice(xy, tri, values, e, n) -> np.ndarray:
    """Values at nodes, read at points by straight lines within each triangle. NaN outside."""
    out = np.full((len(e), values.shape[1]), np.nan)
    order = np.argsort(e)
    es = e[order]
    for t in tri:
        p = xy[t]
        lo, hi = np.searchsorted(es, [p[:, 0].min(), p[:, 0].max()])
        if lo == hi:
            continue
        index = order[lo:hi]
        index = index[(n[index] >= p[:, 1].min()) & (n[index] <= p[:, 1].max())]
        if not len(index):
            continue
        (x0, y0), (x1, y1), (x2, y2) = p
        det = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        a = ((y1 - y2) * (e[index] - x2) + (x2 - x1) * (n[index] - y2)) / det
        b = ((y2 - y0) * (e[index] - x2) + (x0 - x2) * (n[index] - y2)) / det
        c = 1 - a - b
        hit = (a >= -1e-9) & (b >= -1e-9) & (c >= -1e-9)
        w = np.stack([a[hit], b[hit], c[hit]], axis=1)
        out[index[hit]] = w @ values[t]
    return out


def convergence(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """Angle from true north to grid north at a place, radians, positive clockwise."""
    from rasterio.warp import transform

    d = 1e-3
    e0, n0 = (np.array(v) for v in transform("EPSG:4326", "EPSG:2193", lon, lat))
    e1, n1 = (np.array(v) for v in transform("EPSG:4326", "EPSG:2193", lon, lat + d))
    return -np.arctan2(e1 - e0, n1 - n0)


def build(constants, mesh, built: str, about: dict) -> tuple[bytes, dict]:
    from rasterio.warp import transform

    names = [str(n) for n in constants["names"]]
    lats, lons = axis(LATS), axis(LONS)
    lon, lat = (v.ravel() for v in np.meshgrid(lons, lats))
    e, n = (np.array(v) for v in transform("EPSG:4326", "EPSG:2193", lon, lat))
    u, v = constants["u_fit"].T, constants["v_fit"].T
    columns = u.shape[1]
    wet = constants["wet_fraction"][:, None]
    values = np.hstack([u, v, wet])
    read = on_lattice(mesh["xy"], mesh["tri"], values, e, n)
    good = np.isfinite(read[:, -1]) & (read[:, -1] >= MIN_WET)
    u, v = read[good, :columns], read[good, columns : 2 * columns]
    turn = convergence(lon[good], lat[good])[:, None]
    # From the grid's east and north to true east and north.
    u, v = u * np.cos(turn) + v * np.sin(turn), v * np.cos(turn) - u * np.sin(turn)

    def pair_columns(i: int) -> list[int]:
        return [1 + 2 * i, 2 + 2 * i]

    kept = []
    for i, name in enumerate(names):
        parts = np.hstack([u[:, pair_columns(i)], v[:, pair_columns(i)]])
        if float(np.hypot.reduce(parts, axis=1).max()) >= KEEP_M_S:
            kept.append(name)
    cols = [0] + [c for name in kept for c in pair_columns(names.index(name))]
    stored = np.concatenate([u[:, cols].T, v[:, cols].T])
    stored = np.round(stored / UNIT_M_S)
    if np.abs(stored).max() > 32000:
        raise SystemExit("a constant is too large to store")
    stored = stored.astype("<i2")
    mask = np.packbits(good.astype(np.uint8)).tobytes()
    body = mask + stored.tobytes()
    meta = {
        "schema": 1,
        "built": built,
        "version": hashlib.sha256(body).hexdigest()[:8],
        "lats": lats.tolist(),
        "lons": lons.tolist(),
        "points": int(good.sum()),
        "constituents": kept,
        "unit_m_s": UNIT_M_S,
        "layout": "wet mask, one bit a lattice point, row by row from the north-west, first "
        "point in the top bit; then int16 little-endian: for u, then v, the mean, then for "
        "each constituent the A cos G and A sin G of every wet point",
        **about,
    }
    return body, meta


def main(path: str, about_path: str | None = None) -> int:
    constants = np.load(path)
    mesh = np.load(ROOT / "data" / "currents" / "mesh.npz")
    about = json.loads(Path(about_path).read_text()) if about_path else {}
    body, meta = build(constants, mesh, dt.date.today().isoformat(), about)
    packed = gzip.compress(body, 9, mtime=0)
    (OUT / "tide_currents.bin.gz").write_bytes(packed)
    (OUT / "tide_currents.json").write_text(json.dumps(meta, indent=1) + "\n")
    size = len(packed) / 1e6
    print(f"{meta['points']} points, {meta['constituents']}, {size:.2f} MB, {meta['version']}")
    assert set(meta["constituents"]) <= set(harmonic.NAMES)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
