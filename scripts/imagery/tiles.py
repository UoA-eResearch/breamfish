"""A colour picture as map tiles: Web Mercator, 256 pixels square, WebP.

The tile arithmetic and the archive are the relief's (scripts/seabed/tiles.py). What
differs is the picture: three colours instead of one shade, on the satellite's own grid
instead of the seabed's, and stored as WebP, which keeps a photograph in a tenth of
the bytes a PNG takes. A tile is (3, 256, 256) uint8, with 0 in every colour where
there is no picture.
"""

from __future__ import annotations

import warnings

import numpy as np

from imagery import tone
from seabed.tiles import CHUNK_TILES, HALF_WORLD_M, TILE_PX, WEB_MERCATOR, tile_range, tile_size_m


def pixel_m(zoom: int, latitude: float) -> float:
    """The side of a tile's pixel on the ground at a latitude, in metres."""
    return tile_size_m(zoom) / TILE_PX * float(np.cos(np.radians(latitude)))


def finest_zoom(source_m: float, latitude: float) -> int:
    """The first zoom whose pixels are no coarser than the picture's own.

    One zoom short of it throws away some of what the satellite saw; one zoom past it
    adds nothing but bytes.
    """
    zoom = 0
    while pixel_m(zoom, latitude) > source_m:
        zoom += 1
    return zoom


def has_picture(tile: np.ndarray) -> np.ndarray:
    return (tile != tone.NO_PICTURE).any(axis=0)


def finest(picture: np.ndarray, transform, crs, zoom: int, within=None) -> dict:
    """A stretched picture on its own grid, as tiles at one zoom: {(x, y): tile}.

    Resampled with a cubic kernel, a few tiles at a time, each from the part of the
    picture under it. within, (x0, y0, x1, y1) with the last two exclusive, keeps to
    those tiles: for a picture too large to hold at once, done a part at a time.
    """
    from rasterio.transform import array_bounds, from_origin
    from rasterio.warp import Resampling, reproject, transform_bounds
    from rasterio.windows import Window
    from rasterio.windows import transform as window_transform

    _, rows, cols = picture.shape
    box = transform_bounds(crs, WEB_MERCATOR, *array_bounds(rows, cols, transform), densify_pts=101)
    x0, y0, x1, y1 = tile_range(zoom, *box)
    if within is not None:
        x0, y0 = max(x0, within[0]), max(y0, within[1])
        x1, y1 = min(x1, within[2]), min(y1, within[3])
    size = tile_size_m(zoom)
    margin = 4  # source pixels kept around the part of the picture a chunk needs
    tiles = {}
    for cy in range(y0, y1, CHUNK_TILES):
        for cx in range(x0, x1, CHUNK_TILES):
            nx, ny = min(CHUNK_TILES, x1 - cx), min(CHUNK_TILES, y1 - cy)
            west, north = cx * size - HALF_WORLD_M, HALF_WORLD_M - cy * size
            east, south = west + nx * size, north - ny * size
            w, s, e, n = transform_bounds(WEB_MERCATOR, crs, west, south, east, north, 21)
            # The picture's grid is square to its projection: columns east, rows south.
            c_lo, c_hi = int((w - transform.c) / transform.a), int((e - transform.c) / transform.a)
            r_lo, r_hi = int((n - transform.f) / transform.e), int((s - transform.f) / transform.e)
            c_lo, c_hi = max(0, c_lo - margin), min(cols, c_hi + margin + 1)
            r_lo, r_hi = max(0, r_lo - margin), min(rows, r_hi + margin + 1)
            if c_lo >= c_hi or r_lo >= r_hi:
                continue
            source = picture[:, r_lo:r_hi, c_lo:c_hi]
            if not source.any():
                continue
            out = np.zeros((3, ny * TILE_PX, nx * TILE_PX), dtype=np.uint8)
            reproject(
                source=np.ascontiguousarray(source),
                destination=out,
                src_transform=window_transform(
                    Window(c_lo, r_lo, c_hi - c_lo, r_hi - r_lo), transform
                ),
                src_crs=crs,
                src_nodata=tone.NO_PICTURE,
                dst_transform=from_origin(west, north, size / TILE_PX, size / TILE_PX),
                dst_crs=WEB_MERCATOR,
                dst_nodata=tone.NO_PICTURE,
                resampling=Resampling.cubic,
            )
            # A pixel is either all there or not there: one colour alone cannot be 0.
            there = has_picture(out)
            out = np.where(there, np.maximum(out, 1), tone.NO_PICTURE).astype(np.uint8)
            for ty in range(ny):
                for tx in range(nx):
                    tile = out[
                        :, ty * TILE_PX : (ty + 1) * TILE_PX, tx * TILE_PX : (tx + 1) * TILE_PX
                    ]
                    if tile.any():
                        tiles[(cx + tx, cy + ty)] = tile.copy()
    return tiles


def coarser(tiles: dict) -> dict:
    """The next zoom out: each pixel the mean of those of the four under it that have
    any picture, and a picture itself when at least two of them have."""
    parents = {}
    for x, y in sorted({(x // 2, y // 2) for x, y in tiles}):
        four = np.zeros((3, 2 * TILE_PX, 2 * TILE_PX), dtype=np.uint8)
        for dy in (0, 1):
            for dx in (0, 1):
                child = tiles.get((2 * x + dx, 2 * y + dy))
                if child is not None:
                    four[
                        :, dy * TILE_PX : (dy + 1) * TILE_PX, dx * TILE_PX : (dx + 1) * TILE_PX
                    ] = child
        blocks = (
            four.reshape(3, TILE_PX, 2, TILE_PX, 2)
            .transpose(0, 1, 3, 2, 4)
            .reshape(3, TILE_PX, -1, 4)
        )
        there = (blocks != tone.NO_PICTURE).any(axis=0)
        count = there.sum(axis=2)
        total = blocks.sum(axis=3, dtype=np.int32)
        mean = np.clip(np.rint(total / np.maximum(count, 1)), 1, 255)
        parent = np.where(count >= 2, mean, tone.NO_PICTURE).astype(np.uint8)
        if parent.any():
            parents[(x, y)] = parent
    return parents


def pyramid(picture: np.ndarray, transform, crs, min_zoom: int, max_zoom: int) -> dict:
    """{zoom: {(x, y): tile}} from max_zoom out to min_zoom."""
    levels = {max_zoom: finest(picture, transform, crs, max_zoom)}
    for zoom in range(max_zoom - 1, min_zoom - 1, -1):
        levels[zoom] = coarser(levels[zoom + 1])
    return levels


def webp(tile: np.ndarray, quality: int) -> bytes | None:
    """One tile as a WebP file, see-through where there is no picture; None if it is empty."""
    import rasterio
    from rasterio.io import MemoryFile

    there = has_picture(tile)
    if not there.any():
        return None
    bands = [*tile] if there.all() else [*tile, np.where(there, 255, 0).astype(np.uint8)]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", rasterio.errors.NotGeoreferencedWarning)
        with MemoryFile() as memory:
            with memory.open(
                driver="WEBP",
                width=TILE_PX,
                height=TILE_PX,
                count=len(bands),
                dtype="uint8",
                quality=quality,
            ) as out:
                out.write(np.stack(bands))
            return memory.read()


def encode(levels: dict, quality: int) -> dict:
    """{(zoom, x, y): WebP bytes} for every tile with any picture in it."""
    encoded = {}
    for zoom, tiles in levels.items():
        for (x, y), tile in tiles.items():
            data = webp(tile, quality)
            if data is not None:
                encoded[(zoom, x, y)] = data
    return encoded
