"""How the model compares with what has been measured, written as the part of
src/breamfish/tide_currents.json that the methods page prints.

    uv run python scripts/currents/check.py CONSTANTS.npz ABOUT.json

The gauge record is the open one for Marsden Point, September 1984 to December 1985
(PANGAEA 439371 and 439372, CC BY 3.0), kept in data/currents/marsden/.
"""

from __future__ import annotations

import json
import math
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from breamfish import harmonic  # noqa: E402
from currents import analysis  # noqa: E402
from currents.places import GAUGE_LONLAT, PLACES  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
GAUGE = ROOT / "data" / "currents" / "marsden"
# Places whose fastest tidal current is quoted, in NZTM.
SPOTS = {place["name"]: place["nztm"] for place in PLACES if place["checked"]}
LISTED = ("M2", "S2", "N2", "K1", "O1", "M4")
# A wave the model all but lacks: the gauge has this much of it, in metres, and the model
# less than half as much.
LACKING_M = 0.01


HOW = (
    "A tide model (SCHISM 5.13) was run for a year over the whole of Whangarei Harbour "
    "and the bay, on a mesh of about 53,000 points: 45 m apart at the entrance, 70 m "
    "in the harbour, up to 1.5 km out to sea. It is driven along its open edge by the tide "
    "of a global atlas (EOT20), and by three small waves the atlas does not carry, worked "
    "out from its larger ones. The currents it made were reduced, at each place, to the "
    "regular waves the tide is made of, and the current at any hour is the sum of those "
    "waves. No size or timing was adjusted to fit: seabed friction is one ordinary value "
    "everywhere (Manning 0.025), and the seabed is the one this site draws. The gauge at "
    "Marsden Point was used once. It showed that four small waves were missing along the "
    "open edge, and they were added from the atlas and the pull of the sun and moon, not "
    "from the gauge."
)
LIMITS = [
    "It is the tide alone. Wind, waves, rain in the rivers and ocean currents are not in it, "
    "and in the open bay, where the tide is weak, they are often the larger part.",
    "It is the average from the surface to the bottom. The surface usually runs faster and "
    "the bottom slower.",
    "One measured current has been set against it: a day and a night in 2016 on a shallow "
    "bank inside the harbour. There it had the flood's speed, was a fifth to a quarter slow "
    "at the ebb's fastest, and turned a quarter of an hour late on average. Nothing measured "
    "at the entrance is published as data. The level of the tide was checked, and levels can "
    "be right where currents are not.",
    "Seabed friction is not known. Run for a year with a fifth less of it and with a fifth "
    "more, the current at the entrance was about 6% faster and 6% slower.",
    "It sees nothing smaller than its mesh: eddies behind rocks, wharves and moorings are "
    "missing or smoothed.",
    "Places that dry at low tide are left blank.",
    "The seabed at the entrance moves and is dredged; the depths are from surveys of 1999 to 2025.",
    "Do not navigate by it.",
]
SOURCES = [
    {
        "label": "EOT20 ocean tide model, Hart-Davis and others (2021)",
        "url": "https://doi.org/10.17882/79489",
        "licence": "CC BY 4.0",
    },
    {
        "label": "SCHISM, the tide model",
        "url": "https://github.com/schism-dev/schism",
        "licence": "Apache 2.0",
    },
    {
        "label": "Marsden Point sea level 1984 and 1985, University of Hawaii Sea Level Center",
        "url": "https://doi.org/10.1594/PANGAEA.439372",
        "licence": "CC BY 3.0",
    },
    {
        "label": "Depths: LINZ coastal LiDAR, multibeam and nautical charts",
        "url": "https://data.linz.govt.nz/",
        "licence": "CC BY 4.0, Toitū Te Whenua Land Information New Zealand",
    },
]


def gauge() -> dict:
    times, values = [], []
    for name in ("439371.tab", "439372.tab"):
        for line in (GAUGE / name).read_text().splitlines():
            stamp, _, value = line.partition("\t")
            if stamp[:2] == "19" and value:
                times.append(datetime.fromisoformat(stamp).replace(tzinfo=UTC))
                values.append(float(value))
    return analysis.fit(times, np.array(values), harmonic.NAMES)


def pair(fit: np.ndarray, names, name: str) -> complex:
    i = list(names).index(name)
    return complex(fit[1 + 2 * i], fit[2 + 2 * i])


def main(constants_path: str, out_path: str) -> None:
    c = np.load(constants_path)
    names = [str(n) for n in c["names"]]
    x, y = c["x"], c["y"]
    at = analysis.gauge_node(c, GAUGE_LONLAT)
    measured = gauge()
    rows, error, lacking = [], 0.0, {}
    for name in names:
        model = pair(c["e_fit"][:, at], names, name)
        a, g = measured[name]
        truth = complex(a * math.cos(math.radians(g)), a * math.sin(math.radians(g)))
        # Waves of different speed do not go together, so their squares add.
        error += abs(model - truth) ** 2 / 2
        if a >= LACKING_M and abs(model) < a / 2:
            lacking[name] = abs(model - truth) ** 2 / 2
        if name in LISTED:
            lag = math.degrees(math.atan2(model.imag, model.real)) % 360
            rows.append(
                {
                    "name": name,
                    "model_m": round(abs(model), 3),
                    "model_deg": round(lag, 1),
                    "gauge_m": round(a, 3),
                    "gauge_deg": round(g, 1),
                }
            )
    spots = []
    # A year, rebuilt from the constants every quarter of an hour, with 2026's nodal factors.
    year = analysis.turning(names)
    for label, (px, py) in SPOTS.items():
        i = int(np.hypot(x - px, y - py).argmin())
        speed = np.hypot(year @ c["u_fit"][:, i], year @ c["v_fit"][:, i])
        spots.append(
            {
                "where": label,
                "peak_m_s": round(float(speed.max()), 2),
                "usual_peak_m_s": round(float(analysis.usual_peak(speed)), 2),
                "held_out_rms_m_s": round(
                    float(math.hypot(c["u_check_rms"][i], c["v_check_rms"][i])), 3
                ),
            }
        )
    note = ""
    if sum(lacking.values()) > error / 2:
        worst = sorted(lacking, key=lacking.get, reverse=True)
        rest = math.sqrt(error - sum(lacking.values()))
        note = (
            "Most of that is small waves that the gauge has and the model all but lacks: "
            f"{', '.join(worst[:-1])} and {worst[-1]}. Over the other waves the two differ by "
            f"{100 * rest:.1f} cm."
        )
    about = {
        "how": HOW,
        "limits": LIMITS,
        "sources": SOURCES,
        "check": {
            "level_rms_m": round(math.sqrt(error), 3),
            # Empty unless such waves are more than half of the difference.
            "level_note": note,
            "levels": rows,
            "gauge": "Marsden Point, September 1984 to December 1985, hourly",
            "gauge_source": "University of Hawaii Sea Level Center, WOCE, through PANGAEA "
            "(doi:10.1594/PANGAEA.439371 and 439372), CC BY 3.0",
            "speeds": spots,
            "level_held_out_rms_m": round(float(c["e_check_rms"][at]), 3),
        },
    }
    Path(out_path).write_text(json.dumps(about, indent=1) + "\n")
    print(json.dumps(about, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:3])
