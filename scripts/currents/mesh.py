"""The triangle mesh the tide model runs on, from the depth grid.

Fine where the water is narrow or shallow and the currents are strong (the entrance and
the harbour channels), coarse out to sea. Written as SCHISM's hgrid.gr3, depths below
mean sea level.

    uv run --with gmsh python scripts/currents/mesh.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from currents.bathymetry import CELL_M, EAST_E, NORTH_N, ROOT, SOUTH_N, WEST_E  # noqa: E402
from seabed import depth as seabed_depth  # noqa: E402

OUT = ROOT / "data" / "currents"

# Mesh sizes in metres. Judgement: several elements across the dredged channel at the
# entrance (about 300 to 400 m wide) and a few across the harbour's side channels.
SIZE_ENTRANCE, SIZE_HARBOUR, SIZE_COAST, SIZE_OFFSHORE = 45.0, 70.0, 160.0, 1200.0
ENTRANCE = (1_735_600, 6_031_300)  # the middle of the entrance reach, NZTM
ENTRANCE_R = 4200.0
HARBOUR_EAST_E = 1_739_500  # west of here and north of HARBOUR_SOUTH_N is the harbour
HARBOUR_SOUTH_N = 6_029_000
COAST_GROWTH = 0.16  # metres of element size gained for each metre from the coast
# The outline is drawn at the mean high water line, and simplified to this.
SIMPLIFY_M = 18.0
MIN_ISLAND_M2 = 30_000.0  # a smaller island is left as dry ground the water can cross
OPEN_NORTH_N = 6_044_000.0  # the open boundary, east of the harbour
CHART_MSL = seabed_depth.MSL_M
MIN_OPENING_M = 60.0  # water narrower than this is closed before the outline is drawn


def water_mask(z: np.ndarray) -> np.ndarray:
    from scipy import ndimage

    water = ~np.isnan(z)
    r = int(MIN_OPENING_M / CELL_M / 2)
    disc = np.hypot(*np.mgrid[-r : r + 1, -r : r + 1]) <= r
    water = ndimage.binary_opening(water, disc)
    # Small islands become water; the depth grid gives them no depth, so they get one.
    land, n = ndimage.label(~water)
    sizes = np.bincount(land.ravel()) * CELL_M**2
    small = (sizes < MIN_ISLAND_M2) & (np.arange(n + 1) > 0)
    water |= small[land]
    label, _ = ndimage.label(water)
    main = np.bincount(label.ravel())[1:].argmax() + 1
    return label == main


def rings(mask: np.ndarray) -> list[np.ndarray]:
    """The outline of the water as closed rings in NZTM, simplified; longest first."""
    from contourpy import contour_generator

    padded = np.pad(mask.astype(float), 1)
    x = WEST_E + (np.arange(mask.shape[1] + 2) - 0.5) * CELL_M
    y = NORTH_N - (np.arange(mask.shape[0] + 2) - 0.5) * CELL_M
    from scipy.ndimage import gaussian_filter

    padded = gaussian_filter(padded, 0.8)
    # The frame's own edge stays straight.
    lines = contour_generator(x, y, padded, name="serial").lines(0.5)
    from shapely.geometry import Polygon

    polygons = [Polygon(line) for line in lines if len(line) > 3]
    polygons = [p if p.is_valid else p.buffer(0) for p in polygons]
    polygons.sort(key=lambda p: -p.area)
    return polygons


def main() -> None:
    import gmsh
    from scipy.ndimage import distance_transform_edt, map_coordinates
    from shapely.geometry import Polygon, box
    from shapely.ops import unary_union

    data = np.load(OUT / "depth.npz")
    z = data["depth"].astype(np.float64)
    mask = water_mask(z)
    filled = z.copy()
    gaps = np.isnan(filled)
    nearest = distance_transform_edt(gaps, return_distances=False, return_indices=True)
    filled = filled[tuple(nearest)]
    # Ground with no depth inside the mask is just above mean high water.
    filled[gaps] = -seabed_depth.MHWS_M

    polygons = rings(mask)
    outer = polygons[0]
    holes = [p for p in polygons[1:] if p.area >= MIN_ISLAND_M2 and outer.contains(p)]
    frame = box(WEST_E + 60, SOUTH_N + 60, EAST_E - 60, NORTH_N - 60)
    domain = outer.difference(unary_union(holes)).intersection(frame)
    # The northern open boundary is drawn south of the frame's edge, clear of a cove there.
    domain = domain.difference(box(HARBOUR_EAST_E, OPEN_NORTH_N, EAST_E, NORTH_N))
    domain = domain.simplify(SIMPLIFY_M).buffer(0)
    if domain.geom_type != "Polygon":
        domain = max(domain.geoms, key=lambda g: g.area)
    domain = Polygon(
        domain.exterior, [r for r in domain.interiors if Polygon(r).area >= MIN_ISLAND_M2]
    )
    print(
        f"domain {domain.area / 1e6:.0f} km2, {len(domain.interiors)} islands, "
        f"{len(domain.exterior.coords)} outline points"
    )

    # Element size on the 20 m grid.
    distance = distance_transform_edt(mask) * CELL_M
    rows, cols = np.mgrid[0 : z.shape[0], 0 : z.shape[1]]
    e = WEST_E + (cols + 0.5) * CELL_M
    n = NORTH_N - (rows + 0.5) * CELL_M
    size = np.minimum(SIZE_COAST + COAST_GROWTH * distance, SIZE_OFFSHORE)
    harbour = (e < HARBOUR_EAST_E) & (n > HARBOUR_SOUTH_N)
    to_harbour = distance_transform_edt(~(harbour & mask)) * CELL_M
    size = np.minimum(size, SIZE_HARBOUR + COAST_GROWTH * to_harbour)
    to_entrance = np.maximum(np.hypot(e - ENTRANCE[0], n - ENTRANCE[1]) - ENTRANCE_R, 0)
    size = np.minimum(size, SIZE_ENTRANCE + COAST_GROWTH * to_entrance)

    def size_at(x, y):
        c = (np.asarray(x) - WEST_E) / CELL_M - 0.5
        r = (NORTH_N - np.asarray(y)) / CELL_M - 0.5
        return map_coordinates(size, [np.atleast_1d(r), np.atleast_1d(c)], order=1, mode="nearest")

    def one_size(x, y) -> float:
        row = min(max(int((NORTH_N - y) / CELL_M), 0), size.shape[0] - 1)
        col = min(max(int((x - WEST_E) / CELL_M), 0), size.shape[1] - 1)
        return float(size[row, col])

    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    geo = gmsh.model.geo

    # Every ring resampled at the local element size. Thinning can make a narrow neck of
    # water cross itself, so the result is mended as a polygon before it is meshed.
    def resample(ring) -> np.ndarray:
        line, coords = [], np.array(ring.coords)[:-1]
        for a, b in zip(coords, np.roll(coords, -1, axis=0), strict=True):
            k = max(1, round(np.hypot(*(b - a)) / one_size(*((a + b) / 2))))
            line += [a + (b - a) * i / k for i in range(k)]
        keep = [line[0]]
        for point in line[1:]:
            if np.hypot(*(point - keep[-1])) > 0.5 * one_size(*point):
                keep.append(point)
        if len(keep) > 4 and np.hypot(*(keep[-1] - keep[0])) < 0.5 * one_size(*keep[0]):
            keep.pop()
        return np.array(keep)

    shell = Polygon(resample(domain.exterior)).buffer(0)
    islands = [Polygon(resample(r)).buffer(0) for r in domain.interiors if len(resample(r)) > 3]
    shape = shell.difference(unary_union(islands))
    if shape.geom_type != "Polygon":
        shape = max(shape.geoms, key=lambda g: g.area)
    loops = []
    for ring in [shape.exterior, *shape.interiors]:
        line = np.array(ring.coords)[:-1]
        pts = [geo.addPoint(px, py, 0, one_size(px, py)) for px, py in line]
        edges = [geo.addLine(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
        for edge in edges:
            geo.mesh.setTransfiniteCurve(edge, 2)
        loops.append(geo.addCurveLoop(edges))
    geo.addPlaneSurface(loops)
    geo.synchronize()
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
    gmsh.option.setNumber("Mesh.Algorithm", 6)
    gmsh.model.mesh.setSizeCallback(lambda dim, tag, x, y, zz, lc: one_size(x, y))
    gmsh.model.mesh.generate(2)
    gmsh.model.mesh.optimize("Laplace2D", niter=3)
    tags, xyz, _ = gmsh.model.mesh.getNodes()
    _, _, conn = gmsh.model.mesh.getElements(2)
    gmsh.finalize()
    order = {t: i for i, t in enumerate(tags)}
    xy = xyz.reshape(-1, 3)[:, :2]
    tri = np.array([order[t] for t in conn[0]]).reshape(-1, 3)
    used = np.unique(tri)
    renumber = np.full(len(xy), -1)
    renumber[used] = np.arange(len(used))
    xy, tri = xy[used], renumber[tri]
    d = xy[tri]
    area = 0.5 * (
        (d[:, 1, 0] - d[:, 0, 0]) * (d[:, 2, 1] - d[:, 0, 1])
        - (d[:, 2, 0] - d[:, 0, 0]) * (d[:, 1, 1] - d[:, 0, 1])
    )
    tri[area < 0] = tri[area < 0][:, ::-1]

    # Depth at a node: mean of the grid over about its element size, so a channel keeps its
    # section rather than one sounding.
    c = (xy[:, 0] - WEST_E) / CELL_M - 0.5
    r = (NORTH_N - xy[:, 1]) / CELL_M - 0.5
    depth = np.empty(len(xy))
    s = size_at(xy[:, 0], xy[:, 1])
    from scipy.ndimage import uniform_filter

    known = mask.astype(float)
    for lo, hi in ((0, 60), (60, 120), (120, 300), (300, 700), (700, 2000)):
        pick = (s >= lo) & (s < hi)
        width = max(1, int(round(min(hi, 1200) / CELL_M / 2)) | 1)
        weight = uniform_filter(known, width)
        mean = uniform_filter(np.where(mask, filled, 0.0), width) / np.maximum(weight, 1e-6)
        mean = np.where(weight > 1e-3, mean, filled)
        depth[pick] = map_coordinates(mean, [r[pick], c[pick]], order=1, mode="nearest")
    np.savez_compressed(OUT / "mesh.npz", xy=xy, tri=tri, depth_cd=depth, domain=0)
    edge = np.concatenate([np.hypot(*(d[:, i] - d[:, (i + 1) % 3]).T) for i in range(3)])
    q = (
        4
        * np.sqrt(3)
        * np.abs(area)
        / sum(((d[:, i] - d[:, (i + 1) % 3]) ** 2).sum(1) for i in range(3))
    )
    print(
        f"{len(xy)} nodes, {len(tri)} elements, edges {edge.min():.0f} to {edge.max():.0f} m, "
        f"quality min {q.min():.2f} 1% {np.quantile(q, 0.01):.2f}, below 0.3: {(q < 0.3).sum()}"
    )


if __name__ == "__main__":
    main()
