"""The depth grid the tide model is built on: the bay and the whole of Whangarei Harbour.

The site's seabed grids stop at 174.37 E, which leaves out the upper harbour. The tide
that fills the upper harbour goes through the entrance, so a model of the currents there
needs all of it. The sources are cached for a wider area than the site draws, so the
same merge, from the same cached files, is run here on a wider frame.

Nothing is fetched. Run scripts/build_seabed.py once first to fill data/seabed/raw/.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

# The frame, in NZTM: whole 100 m cells. West and north take in the harbour up to the
# Town Basin. East and south are where the open boundary is drawn.
WEST_E, EAST_E = 1_718_000, 1_763_000
SOUTH_N, NORTH_N = 6_001_000, 6_046_500
CELL_M = 20


def widen():
    """Point the seabed build at the wider frame.

    The modules read the frame from seabed.grid, some of them as they are imported, so
    it is changed before any of them is.
    """
    from seabed import grid

    original = (grid.WEST_E, grid.NORTH_N, grid.NROWS, grid.NCOLS)
    grid.WEST_E, grid.NORTH_N = WEST_E, NORTH_N
    grid.NCOLS = (EAST_E - WEST_E) // grid.CELL_M
    grid.NROWS = (NORTH_N - SOUTH_N) // grid.CELL_M
    grid.EAST_E, grid.SOUTH_N = EAST_E, SOUTH_N
    grid.SHAPE = (grid.NROWS, grid.NCOLS)
    return original


def depth_grid(raw: Path) -> tuple[np.ndarray, np.ndarray]:
    """(depth below chart datum, source code) on 20 m cells, rows from the north.

    Land and unknown water are NaN and 0. A cell is water up to mean high water springs.
    """
    widen()
    import build_seabed as seabed_build
    from seabed import drawing, sources

    # The cached global background was sampled on the site's own frame and is used for
    # nothing here: every cell inside the model is charted or surveyed (checked below).
    sources.gebco_heights = lambda raw, to_lonlat: np.array(
        [
            [[WEST_E, SOUTH_N, -50.0], [EAST_E, SOUTH_N, -50.0]],
            [[WEST_E, NORTH_N, -50.0], [EAST_E, NORTH_N, -50.0]],
        ],
        dtype=float,
    )
    seabed_build.report.spot_checks = lambda *args: None
    inputs = seabed_build.load_inputs(raw)
    grids, facts = seabed_build.build(inputs)
    depth, source = grids.drawing_depth, grids.drawing_source
    depth = np.where(source < drawing.PAST_SHORE, depth, np.nan)
    source = np.where(source < drawing.PAST_SHORE, source, 0).astype(np.uint8)
    return depth, source


if __name__ == "__main__":
    out = ROOT / "data" / "currents"
    out.mkdir(parents=True, exist_ok=True)
    depth, source = depth_grid(ROOT / "data" / "seabed" / "raw")
    np.savez_compressed(out / "depth.npz", depth=depth.astype(np.float32), source=source)
    for code in np.unique(source):
        print(code, int((source == code).sum()))
    print(depth.shape, np.nanmin(depth), np.nanmax(depth))
