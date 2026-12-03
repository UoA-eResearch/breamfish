"""Turn reflectance into a picture: one curve for brightness, colours kept in proportion.

Land reflects ten times what deep water does, and the point of the picture on a fishing
site is the water: sandbanks and channels showing through it. A straight stretch that
keeps the beaches from burning out leaves the water nearly black. So brightness (the
mean of red, green and blue) goes through a curve that is steep at the dark end and flat
at the bright end, and each colour is then scaled by what the curve did to brightness.
A bank a little brighter than the channel beside it comes out clearly brighter, and
stays the colour it was.
"""

from __future__ import annotations

import numpy as np

# Judgement, set by eye on the picture of 11 January 2026. Reflectance is in the files'
# units, ten-thousandths.
BEND = 250.0  # brightness at which the curve turns from steep to flat: shallow water
WHITE = 3000.0  # brightness drawn as white: dry sand and roofs
COLOUR = 0.85  # 1 keeps colours exactly in proportion; less draws them a little greyer

# In the picture as stored, 0 in every colour means no picture; real pixels start at 1.
NO_PICTURE = 0


def curve(brightness: np.ndarray) -> np.ndarray:
    """0 to 1 for a brightness in reflectance units."""
    return np.clip(np.arcsinh(brightness / BEND) / np.arcsinh(WHITE / BEND), 0.0, 1.0)


def stretch(rgb: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """(3, rows, cols) reflectance to uint8, 1 to 255 where there is a picture, 0 elsewhere."""
    rgb = np.maximum(rgb, 0.0)
    brightness = np.maximum(rgb.mean(axis=0), 1.0)
    drawn = curve(brightness)
    out = np.zeros(rgb.shape, dtype=np.uint8)
    for band in range(3):
        share = np.maximum(rgb[band] / brightness, 1e-3) ** COLOUR
        out[band] = np.where(valid, np.rint(1 + 254 * np.clip(drawn * share, 0, 1)), NO_PICTURE)
    return out
