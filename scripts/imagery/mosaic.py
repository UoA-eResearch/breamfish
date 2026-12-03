"""Join the pictures of one satellite pass into one, and level the steps between them.

A pass is delivered as several pictures that follow one another along the track and
overlap. Over land they agree. Over water they do not quite: each was taken from a
slightly different angle, and water shines differently from each. Two things are done
about that, both in reflectance, before any stretch:

- Where pictures overlap, each counts in proportion to how far the place is from that
  picture's own edge, so one fades into the next across the whole overlap.
- A picture can also carry a step of its own, near the line where the next one begins:
  the camera's frames are joined there too. Such a step is looked for near every line
  where one picture's edge lies inside another, measured on water a block of columns at
  a time, and faded out to nothing on either side.

Only numpy and scipy, and no files: the build script reads the pictures and hands them
over as arrays.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Columns of the picture a step is measured over at a time, and the least of its water
# that must be there for the measurement to count.
BLOCK_COLS = 250
MIN_WATER = 0.5
# Rows either side of a step that are compared, and the rows between them that are left
# out: the camera's own blend from one frame to the next is about that wide.
WINDOW_ROWS = 60
GAP_ROWS = 60
# How far from a picture's edge its step is looked for, how far the brightness is read
# to tell a step from a slope, and the spacing of the places tried.
SEARCH_ROWS = 200
BASELINE_ROWS = 300
TRY_EVERY_ROWS = 10
# A step counts where this many blocks side by side all show one, the same way up and
# each at least this big (in the picture's own units). One block alone is more often the
# edge of a slick than a step. Judgement, set on the pass of 11 January 2026.
RUN_BLOCKS = 4
MIN_STEP = 15.0
# A step is faded out over this many rows on either side of it.
FADE_ROWS = 600
# An edge is a line once this many columns of it lie inside another picture, and a
# column belongs to the line when its edge is within this many rows of it.
MIN_EDGE_COLS = 300
EDGE_FIT_ROWS = 20.0


@dataclass
class Scene:
    """One picture of the pass, on the pass's own pixel grid."""

    id: str
    row: int  # where its top left pixel sits in the joined picture
    col: int
    bands: np.ndarray  # (bands, rows, cols), 0 where there is no picture


@dataclass
class Edge:
    """The line where one picture begins or ends inside another: row = slope * col + at."""

    scene: str
    side: str  # "top" or "bottom"
    slope: float
    at: float

    def rows(self, cols: np.ndarray) -> np.ndarray:
        return self.slope * cols + self.at


def has_picture(bands: np.ndarray) -> np.ndarray:
    """Where a picture has anything: its files hold 0 in every band where it has not."""
    return (bands > 0).any(axis=0)


def edge_weight(valid: np.ndarray) -> np.ndarray:
    """How far each pixel of a picture is from the picture's edge, in pixels; 0 outside it."""
    from scipy import ndimage

    padded = np.pad(valid, 1)
    return ndimage.distance_transform_edt(padded)[1:-1, 1:-1].astype(np.float32)


def blend(scenes: list[Scene], shape: tuple[int, int]) -> tuple[np.ndarray, np.ndarray]:
    """The pictures as one: (bands as float32, where there is any picture).

    Where two overlap each counts by its distance from its own edge, so that neither
    ends at a line.
    """
    count = scenes[0].bands.shape[0]
    total = np.zeros((count, *shape), dtype=np.float32)
    weights = np.zeros(shape, dtype=np.float32)
    for scene in scenes:
        _, rows, cols = scene.bands.shape
        window = (slice(scene.row, scene.row + rows), slice(scene.col, scene.col + cols))
        weight = edge_weight(has_picture(scene.bands))
        weights[window] += weight
        for band in range(count):
            total[band][window] += weight * scene.bands[band]
    valid = weights > 0
    total /= np.where(valid, weights, 1.0)
    return total, valid


def edges(scenes: list[Scene], valid: np.ndarray) -> list[Edge]:
    """The lines across the track where a picture begins or ends inside another.

    The pictures of a pass follow one another along the track, so these are their top and
    bottom edges. An edge on the outside of the joined picture is not one: there is
    nothing beyond it to step to.
    """
    found = []
    all_rows, all_cols = valid.shape
    for scene in scenes:
        own = has_picture(scene.bands)
        cols = np.flatnonzero(own.any(axis=0))
        if cols.size == 0:
            continue
        first = scene.row + np.argmax(own[:, cols], axis=0)
        last = scene.row + own.shape[0] - 1 - np.argmax(own[::-1, cols], axis=0)
        across = scene.col + cols
        for side, at, beyond in (("top", first, first - 1), ("bottom", last, last + 1)):
            inside = (beyond >= 0) & (beyond < all_rows)
            inside[inside] = valid[beyond[inside], across[inside]]
            line = fit_line(across[inside], at[inside])
            if line is not None:
                found.append(Edge(scene.id, side, *line))
    return found


def fit_line(cols: np.ndarray, rows: np.ndarray) -> tuple[float, float] | None:
    """A straight line through an edge, leaving out the columns that are not on it (the
    picture's slanted ends). None if too little of the edge is straight."""
    keep = np.ones(cols.size, dtype=bool)
    line = None
    for _ in range(4):
        if keep.sum() < MIN_EDGE_COLS:
            return None
        slope, at = np.polyfit(cols[keep], rows[keep], 1)
        line = (float(slope), float(at))
        keep = np.abs(slope * cols + at - rows) < EDGE_FIT_ROWS
    return line


def along(band: np.ndarray, line_rows: np.ndarray, half: int) -> np.ndarray:
    """A band straightened along a line: (2 * half, cols), row `half` being the line.

    NaN where the picture does not reach, or the band is NaN.
    """
    rows, cols = band.shape
    at = np.rint(line_rows).astype(int)[None, :] + np.arange(-half, half)[:, None]
    inside = (at >= 0) & (at < rows)
    across = np.broadcast_to(np.arange(cols), at.shape)
    out = np.full(at.shape, np.nan, dtype=np.float32)
    out[inside] = band[at[inside], across[inside]]
    return out


def _median(values: np.ndarray) -> float:
    """The median of what is not NaN, or NaN when too little is water."""
    good = values[~np.isnan(values)]
    return float(np.median(good)) if good.size >= MIN_WATER * values.size else np.nan


def measure(strip: np.ndarray) -> tuple[int, np.ndarray]:
    """Find the step in a straightened band: (rows from the line, step in each block).

    For every place tried, the median of the rows just after it less the median of the
    rows just before, block by block. On a slope that difference is the same wherever it
    is taken, so the slope's share is the difference's median over all the places, and
    is taken off. The step is where what is left is biggest over the blocks together.
    A block's step is 0 unless it is one of a run of blocks that all have one, and NaN
    where there was too little water to say.
    """
    half = strip.shape[0] // 2
    blocks = range(0, strip.shape[1], BLOCK_COLS)
    tries = np.arange(-BASELINE_ROWS, BASELINE_ROWS + 1, TRY_EVERY_ROWS)
    gap = GAP_ROWS // 2
    differences = np.full((tries.size, len(blocks)), np.nan, dtype=np.float32)
    for i, offset in enumerate(tries):
        middle = half + offset
        before = strip[middle - gap - WINDOW_ROWS : middle - gap]
        after = strip[middle + gap : middle + gap + WINDOW_ROWS]
        for j, col in enumerate(blocks):
            differences[i, j] = _median(after[:, col : col + BLOCK_COLS]) - _median(
                before[:, col : col + BLOCK_COLS]
            )
    steps = np.full(len(blocks), np.nan, dtype=np.float32)
    enough = (~np.isnan(differences)).sum(axis=0) >= tries.size // 2
    if not enough.any():
        return 0, steps
    slope = np.nanmedian(differences[:, enough], axis=0)
    left = np.nan_to_num(differences[:, enough] - slope)
    near = np.abs(tries) <= SEARCH_ROWS
    score = np.where(near, np.abs(left).sum(axis=1), -1.0)
    # A sharp step scores the same wherever the gap straddles it: take the middle of those.
    best = first = last = int(np.argmax(score))
    while first > 0 and score[first - 1] >= 0.98 * score[best]:
        first -= 1
    while last < score.size - 1 and score[last + 1] >= 0.98 * score[best]:
        last += 1
    best = (first + last) // 2
    steps[enough] = runs_only(left[best])
    return int(tries[best]), steps


def runs_only(steps: np.ndarray) -> np.ndarray:
    """Steps kept where RUN_BLOCKS or more in a row are all one way up and big enough."""
    way = np.where(np.abs(steps) >= MIN_STEP, np.sign(steps), 0)
    kept = np.zeros_like(steps)
    start = 0
    for end in range(1, way.size + 1):
        if end == way.size or way[end] != way[start]:
            if way[start] != 0 and end - start >= RUN_BLOCKS:
                kept[start:end] = steps[start:end]
            start = end
    return kept


def fade(rows_from_step: np.ndarray) -> np.ndarray:
    """The share of a step added at each distance from it: a half just before, less a
    half just after, sliding from one to the other across the gap, nothing far away."""
    gap = GAP_ROWS / 2
    distance = np.abs(rows_from_step)
    ease = np.cos(np.clip((distance - gap) / FADE_ROWS, 0, 1) * np.pi / 2) ** 2
    return np.where(
        distance <= gap, -0.5 * rows_from_step / gap, -0.5 * np.sign(rows_from_step) * ease
    ).astype(np.float32)


def level(bands: np.ndarray, water: np.ndarray, lines: list[Edge]) -> list[dict]:
    """Take the steps near these lines out of the water of these bands, in place.

    Returns what was found, for the build to write down: for each line and band with a
    step, where it was and how big.
    """
    rows, cols = water.shape
    across = np.arange(cols)
    centres = np.arange(0, cols, BLOCK_COLS) + BLOCK_COLS / 2
    half = BASELINE_ROWS + GAP_ROWS // 2 + WINDOW_ROWS
    reach = GAP_ROWS // 2 + FADE_ROWS
    found = []
    for line in lines:
        line_rows = line.rows(across)
        for index in range(bands.shape[0]):
            strip = along(np.where(water, bands[index], np.nan), line_rows, half)
            offset, steps = measure(strip)
            measured = ~np.isnan(steps)
            if not np.nan_to_num(steps).any():
                continue
            # Between block centres the step slides from one block's to the next; a block
            # with too little water to measure takes its neighbours'.
            step = np.interp(across, centres[measured], steps[measured]).astype(np.float32)
            top = max(0, int(np.floor(line_rows.min())) + offset - reach)
            bottom = min(rows, int(np.ceil(line_rows.max())) + offset + reach + 1)
            from_step = np.arange(top, bottom)[:, None] - (line_rows + offset)[None, :]
            change = step[None, :] * fade(from_step)
            bands[index, top:bottom] += np.where(water[top:bottom], change, 0.0)
            found.append(
                {
                    "scene": line.scene,
                    "edge": line.side,
                    "band": index,
                    "rows_from_edge": offset,
                    "largest_step": round(float(np.nanmax(np.abs(steps))), 1),
                    "blocks_with_a_step": int((np.nan_to_num(steps) != 0).sum()),
                    "blocks": int(steps.size),
                }
            )
    return found
