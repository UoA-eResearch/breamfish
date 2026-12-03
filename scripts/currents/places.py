"""The named places whose tidal current is quoted.

The check of the model gives the fastest current at the first four (check.py). The
forecast gives the run of the tide at each of them hour by hour: scripts/build_currents.py
stores which point of the lattice each one reads, and config.ZONES says which place
stands for a zone of the forecast.
"""

from __future__ import annotations

# Positions in NZTM (EPSG:2193). A place reads the nearest point of the lattice that has
# water at every tide.
PLACES = [
    {
        "id": "home_point",
        "name": "Off Home Point, in the channel",
        "nztm": (1_737_470, 6_030_875),
        "checked": True,
    },
    {
        "id": "marsden_point",
        "name": "The channel off Marsden Point",
        "nztm": (1_736_045, 6_032_939),
        "checked": True,
    },
    {
        "id": "northport",
        "name": "Off Northport",
        "nztm": (1_734_700, 6_033_500),
        "checked": True,
    },
    {
        "id": "bream_bay",
        "name": "The middle of Bream Bay",
        "nztm": (1_740_000, 6_020_000),
        "checked": True,
    },
    # The marker of the forecast's outer zone, 35.93 S 174.70 E.
    {
        "id": "outer_bay",
        "name": "The outer bay, north of the Hen",
        "nztm": (1_753_359, 6_022_480),
        "checked": False,
    },
]

# The record of the Marsden Point gauge gives 35.8333 S, 174.5 E, which is in the channel
# off Marsden Point to within its rounding. The nearest place in the model with water at
# every tide is used.
GAUGE_LONLAT = (174.5, -35.8365)
