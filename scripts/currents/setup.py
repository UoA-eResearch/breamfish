"""Write the SCHISM input files for the tide run: grid, boundary tides, friction, partition.

    uv run --with gmsh python scripts/currents/setup.py RANKS [DAYS] [MANNING] [ten]
        [level=M] [dt=S]

With `ten`, the boundary has the ten waves of the first runs and no more. `level=M` stands
the sea M metres above mean sea level over the same seabed (below it, if negative), and
`dt=S` steps the model S seconds at a time: the trial runs of docs/currents.md.

Writes data/currents/run/, to be copied to the cluster. Depths are below mean sea level:
the depth grid is below chart datum, and MSL is 1.63 m above it.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from breamfish import harmonic  # noqa: E402
from currents.bathymetry import EAST_E, ROOT, SOUTH_N  # noqa: E402
from currents.mesh import CHART_MSL, HARBOUR_EAST_E, OPEN_NORTH_N  # noqa: E402

OUT = ROOT / "data" / "currents"
RUN = OUT / "run"
START = datetime(2026, 1, 1, tzinfo=UTC)
# Waves the boundary is driven with. The first runs had the ten of TEN, all from EOT20.
# T2 is in EOT20 too. INFERRED are not: they are made from the atlas's larger waves
# (infer.py). docs/currents.md says why these and no others.
TEN = ("M2", "S2", "N2", "K2", "2N2", "K1", "O1", "P1", "Q1", "M4")
ATLAS = (*TEN, "T2")
INFERRED = ("MU2", "NU2", "L2")
DT = 60
CORIOLIS = 2 * 7.292115e-5 * np.sin(np.radians(-35.9))


def boundary_loops(tri: np.ndarray) -> list[np.ndarray]:
    """The outline as ordered node loops."""
    edges = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
    key = np.sort(edges, axis=1)
    _, index, count = np.unique(key, axis=0, return_index=True, return_counts=True)
    outline = edges[index[count == 1]]
    follow = {int(a): int(b) for a, b in outline}
    loops = []
    while follow:
        start = next(iter(follow))
        loop, node = [start], follow.pop(start)
        while node != start:
            loop.append(node)
            node = follow.pop(node)
        loops.append(np.array(loop))
    return sorted(loops, key=len, reverse=True)


def partition(xy: np.ndarray, tri: np.ndarray, ranks: int) -> np.ndarray:
    """Equal parts by cutting the longer way in half, over and over."""
    centre = xy[tri].mean(axis=1)
    part = np.zeros(len(tri), dtype=int)

    def cut(index, first, n):
        if n == 1:
            part[index] = first
            return
        axis = np.ptp(centre[index], axis=0).argmax()
        order = index[np.argsort(centre[index, axis], kind="stable")]
        half = n // 2
        k = round(len(order) * half / n)
        cut(order[:k], first, half)
        cut(order[k:], first + half, n - half)

    cut(np.arange(len(tri)), 0, ranks)
    return part


def turned(constants) -> np.ndarray:
    """(amplitude, phase lag in degrees) pairs as complex numbers, A cos G + i A sin G."""
    a, g = np.array(constants).T
    return a * np.exp(1j * np.radians(g))


def boundary_tide(lon, lat, ten: bool = False) -> dict[str, list]:
    """{wave: [(amplitude in m, phase lag in degrees) at each point]} along the open edge."""
    from currents import eot20, infer

    tide = eot20.at(lon, lat, TEN if ten else ATLAS)
    if ten:
        return tide
    known = {name: turned(tide[name]) for name in infer.PIVOTS}
    for name in INFERRED:
        made = infer.infer(known, name)
        tide[name] = [(abs(c), float(np.degrees(np.angle(c)) % 360)) for c in made]
    return tide


def report(tide: dict[str, list]) -> None:
    """Print the boundary's waves, and how the inference does on waves the atlas has."""
    from currents import infer

    for name, constants in tide.items():
        a, g = np.array(constants).T
        mean = turned(constants).mean()
        print(
            f"  {name:4s} {a.min():.3f}-{a.max():.3f} m, {g.min():.1f}-{g.max():.1f} deg,"
            f" mean {abs(mean) * 100:.2f} cm {np.degrees(np.angle(mean)) % 360:.1f} deg"
        )
    if not set(INFERRED) <= set(tide):
        return
    known = {name: turned(tide[name]) for name in tide if name in infer.POTENTIAL}
    print("made from the other waves, against the atlas's own (means along the edge):")
    for name, (atlas, made) in infer.check_against_atlas(known).items():
        print(
            f"  {name:4s} atlas {abs(atlas) * 100:.2f} cm {np.degrees(np.angle(atlas)) % 360:.1f},"
            f" made {abs(made) * 100:.2f} cm {np.degrees(np.angle(made)) % 360:.1f},"
            f" apart {abs(made - atlas) * 100:.2f} cm"
        )


def main(
    ranks: int, days: float, manning: float, ten: bool = False, level: float = 0.0, dt: int = DT
) -> None:
    from rasterio.warp import transform

    mesh = np.load(OUT / "mesh.npz")
    xy, tri, depth = mesh["xy"], mesh["tri"], mesh["depth_cd"] + CHART_MSL + level
    lon, lat = (np.array(v) for v in transform("EPSG:2193", "EPSG:4326", xy[:, 0], xy[:, 1]))
    RUN.mkdir(parents=True, exist_ok=True)

    loops = boundary_loops(tri)
    outer = loops[0]
    east, south = EAST_E - 60, SOUTH_N + 60
    x, y = xy[outer, 0], xy[outer, 1]
    # West of the southern edge's open part is an arm of Mangawhai's estuary: a wall.
    at_east = x > east - 1
    at_south = (y < south + 1) & (x > 1_745_000)
    at_north = (np.abs(y - OPEN_NORTH_N) < 1) & (x > HARBOUR_EAST_E)
    if not (at_east.any() and at_south.any() and at_north.any()):
        raise SystemExit("an edge of the open boundary has no nodes")
    open_node = at_east | at_south | at_north
    # One unbroken open stretch: rotate the loop to start just after its first land node.
    starts = np.nonzero(open_node & ~np.roll(open_node, 1))[0]
    outer = np.roll(outer, -starts[0])
    open_node = np.roll(open_node, -starts[0])
    if len(starts) != 1:
        raise SystemExit(f"the open boundary is in {len(starts)} pieces")
    n_open = int(open_node.sum())
    open_nodes = outer[:n_open]
    land = np.concatenate([outer[n_open - 1 :], outer[:1]])
    for end in (open_nodes[0], open_nodes[-1]):
        print(f"open boundary ends at {xy[end].round()}")
    print(f"open boundary: {n_open} nodes, land {len(land)}, islands {len(loops) - 1}")

    with open(RUN / "hgrid.gr3", "w") as f:
        f.write(f"bream bay\n{len(tri)} {len(xy)}\n")
        for i, (p, d) in enumerate(zip(xy, depth, strict=True), 1):
            f.write(f"{i} {p[0]:.3f} {p[1]:.3f} {d:.4f}\n")
        for i, t in enumerate(tri + 1, 1):
            f.write(f"{i} 3 {t[0]} {t[1]} {t[2]}\n")
        f.write(f"1 = number of open boundaries\n{n_open} = total open nodes\n{n_open} = nodes\n")
        f.writelines(f"{k + 1}\n" for k in open_nodes)
        total = len(land) + sum(len(r) for r in loops[1:])
        f.write(f"{len(loops)} = number of land boundaries\n{total} = total land nodes\n")
        f.write(f"{len(land)} 0 = land\n")
        f.writelines(f"{k + 1}\n" for k in land)
        for ring in loops[1:]:
            f.write(f"{len(ring)} 1 = island\n")
            f.writelines(f"{k + 1}\n" for k in ring)

    def gr3(name: str, values) -> None:
        with open(RUN / name, "w") as f:
            f.write(f"{name}\n{len(tri)} {len(xy)}\n")
            for i, (p, v) in enumerate(zip(xy, values, strict=True), 1):
                f.write(f"{i} {p[0]:.3f} {p[1]:.3f} {v:.5f}\n")
            for i, t in enumerate(tri + 1, 1):
                f.write(f"{i} 3 {t[0]} {t[1]} {t[2]}\n")

    gr3("manning.gr3", np.full(len(xy), manning))
    for name, value in (("temp.ic", 15.0), ("salt.ic", 35.0)):
        gr3(name, np.full(len(xy), value))
    (RUN / "tvd.prop").write_text("".join(f"{i} 0\n" for i in range(1, len(tri) + 1)))

    (RUN / "vgrid.in").write_text(
        "2 !ivcor\n2 1 1.e6 !nvrt, kz, h_s\nZ levels\n1 -1.e6\n"
        "S levels\n40. 1. 1.e-4\n1 -1.\n2 0.\n"
    )
    part = partition(xy, tri, ranks)
    (RUN / "partition.prop").write_text("".join(f"{i} {p}\n" for i, p in enumerate(part, 1)))

    # The boundary tide at each open node. Constituent angles at START without nodal
    # corrections: what comes out is then the place's own constants, and the prediction
    # applies the corrections for its own date.
    tide = boundary_tide(lon[open_nodes], lat[open_nodes], ten)
    with open(RUN / "bctides.in", "w") as f:
        f.write(f"{START:%m/%d/%Y %H:%M:%S} UTC\n0 40. !ntip\n{len(tide)} !nbfr\n")
        for name in tide:
            _, angle = harmonic.argument(name, START, corrected=False)
            rad_s = np.radians(harmonic.speed(name)) / 3600
            f.write(f"{name}\n{rad_s:.9e} 1.0 {angle:.5f}\n")
        f.write(f"1 !nope\n{n_open} 3 0 0 0\n")
        for name, constants in tide.items():
            f.write(f"{name}\n")
            f.writelines(f"{a:.6f} {g:.4f}\n" for a, g in constants)

    (RUN / "param.nml").write_text(param(days, dt))
    print(
        f"depth {depth.min():.1f} to {depth.max():.1f} m below the sea's mean level, "
        f"{ranks} ranks, {days} days, {dt} s steps"
    )
    report(tide)


def param(days: float, dt: int = DT) -> str:
    """param.nml: what differs from the model's defaults, for a depth-averaged tide."""
    return f"""&CORE
  ipre = 0
  ibc = 1 ! no density differences
  ibtp = 0
  rnday = {days}
  dt = {dt}.
  msc2 = 24
  mdc2 = 30
  ntracer_gen = 2
  ntracer_age = 4
  sed_class = 5
  eco_class = 27
  nbins_veg_vert = 2
  nspool = {3600 // dt} ! hourly
  ihfskip = {86400 // dt * 30} ! thirty days to a file
/
&OPT
  start_year = {START.year}
  start_month = {START.month}
  start_day = {START.day}
  ncor = 0
  coricoef = {CORIOLIS:.5e}
  dramp = 2.
  nchi = -1 ! Manning friction
  hmin_man = 0.5
  itur = 0
  indvel = 0
  ishapiro = 1
  ihhat = 1
  h0 = 0.02
  nadv = 1
  dtb_max = 30.
  dtb_min = 10.
/
&SCHOUT
  nc_out = 1
  iof_hydro(1) = 1
  iof_hydro(16) = 1
  iof_hydro(26) = 0
/
"""


if __name__ == "__main__":
    args = sys.argv[1:]
    trial = dict(arg.split("=") for arg in args if "=" in arg)
    args = [arg for arg in args if "=" not in arg]
    ten = args[-1:] == ["ten"]
    args = args[: len(args) - ten]
    defaults = ["62", "10", "0.025"]
    ranks, days, manning = args + defaults[len(args) :]
    level, dt = float(trial.pop("level", 0.0)), int(trial.pop("dt", DT))
    if trial:
        raise SystemExit(f"not a trial this knows: {sorted(trial)}")
    main(int(ranks), float(days), float(manning), ten, level, dt)
