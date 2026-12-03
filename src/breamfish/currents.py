"""Tidal currents, predicted from constants our own tide model left.

The model ran once, on the cluster. What is left of it is, for each point of a lattice,
the amplitude and timing of a handful of regular tidal waves; a current at any hour is
their sum (breamfish.harmonic). So nothing is fetched, nothing can be late, and the
prediction for a date never changes until the constants do.

They are the tide's share of the current alone: no wind, no river, no waves.
docs/currents.md says how they were made and what they were checked against.
"""

import base64
import gzip
import json
import re
from array import array
from datetime import timedelta
from pathlib import Path

from breamfish import config, harmonic, publish

HERE = Path(__file__).parent
META = HERE / "tide_currents.json"
DATA = HERE / "tide_currents.bin.gz"
KN_PER_M_S = 3600 / 1852
# One stored step of a published current, in knots. A component fits in a signed byte
# up to 3.175 knots; anything faster is held there.
STEP_KN = 0.025


class Constants:
    def __init__(self, meta_path: Path = META, data_path: Path = DATA):
        self.meta = json.loads(meta_path.read_text())
        body = gzip.decompress(data_path.read_bytes())
        nrows, ncols = len(self.meta["lats"]), len(self.meta["lons"])
        mask_bytes = (nrows * ncols + 7) // 8
        self.mask = body[:mask_bytes]
        values = array("h")
        values.frombytes(body[mask_bytes:])
        if array("H", [1]).tobytes() != b"\x01\x00":
            values.byteswap()
        points = self.meta["points"]
        columns = 1 + 2 * len(self.meta["constituents"])
        # Since schema 2 one more row follows the constants: each point's usual peak.
        extra = 1 if self.meta.get("schema", 1) >= 2 else 0
        if len(values) != (2 * columns + extra) * points:
            raise ValueError("tide_currents.bin.gz does not match tide_currents.json")
        if sum(byte.bit_count() for byte in self.mask) != points:
            raise ValueError("the wet mask does not match the number of points")
        step = self.meta["unit_m_s"] * KN_PER_M_S
        rows = [values[i * points : (i + 1) * points] for i in range(2 * columns + extra)]
        self.u = [[v * step for v in row] for row in rows[:columns]]
        self.v = [[v * step for v in row] for row in rows[columns : 2 * columns]]
        # In knots: the ordinary fastest current of a tide at each wet point. None in a
        # file made before it was stored.
        self.usual_peak = [v * step for v in rows[2 * columns]] if extra else None

    def weights(self, t) -> list[float]:
        """What each stored row counts for at t: one for the mean, then each wave's pair."""
        weights = [1.0]
        for name in self.meta["constituents"]:
            f, angle = harmonic.argument(name, t)
            weights += [f * harmonic.cosd(angle), f * harmonic.sind(angle)]
        return weights

    def at(self, t) -> tuple[list[float], list[float]]:
        """The east and north parts of the current at every wet point, in knots."""
        weights = self.weights(t)
        return combine(weights, self.u), combine(weights, self.v)

    def series(self, points: list[int], times: list) -> list[list[tuple[float, float]]]:
        """For each of a few wet points, its (east, north) current in knots at each time."""
        out: list[list[tuple[float, float]]] = [[] for _ in points]
        for t in times:
            weights = self.weights(t)
            for flow, point in zip(out, points, strict=True):
                east = sum(w * row[point] for w, row in zip(weights, self.u, strict=True))
                north = sum(w * row[point] for w, row in zip(weights, self.v, strict=True))
                flow.append((east, north))
        return out


def combine(weights: list[float], rows: list[list[float]]) -> list[float]:
    """The sum of each row times its weight."""
    total = [weights[0] * value for value in rows[0]]
    for w, row in zip(weights[1:], rows[1:], strict=True):
        total = [a + w * b for a, b in zip(total, row, strict=True)]
    return total


def packed(frames: list[list[float]]) -> str:
    """Frames of knots as base64 of signed bytes, frame after frame."""
    out = array("b")
    for frame in frames:
        out.extend(max(-127, min(127, round(value / STEP_KN))) for value in frame)
    return base64.b64encode(out.tobytes()).decode()


def local_days(hours: list) -> dict:
    """{local date: its hours}, for the hours of conditions.json."""
    days: dict = {}
    for t in hours:
        days.setdefault(t.astimezone(config.NZ).date().isoformat(), []).append(t)
    return days


def day_name(date: str, version: str) -> str:
    return f"currents_{date}_{version}.json"


def publish_into(published: Path, constants: Constants, hours: list, now) -> dict:
    """Write what is missing of the days, then the index, and drop days that have gone.

    A day's file is named for its date and the constants it came from, so one that is
    there is right, and the index is written last: it never names a file that is not.
    """
    version = constants.meta["version"]
    listed = []
    for date, day in local_days(hours).items():
        name = day_name(date, version)
        entry = {"date": date, "file": name, "hours": [publish.iso_minute(t) for t in day]}
        path = published / name
        if not (path.exists() and json.loads(path.read_text()).get("hours") == entry["hours"]):
            frames = [constants.at(t) for t in day]
            publish.write_json(
                path,
                {
                    "schema": 1,
                    "date": date,
                    "hours": entry["hours"],
                    "u": packed([u for u, _ in frames]),
                    "v": packed([v for _, v in frames]),
                },
            )
        listed.append(entry)
    meta = constants.meta
    index = {
        "schema": 1,
        "generated_at": publish.iso_second(now),
        "unit": "kn",
        "step_kn": STEP_KN,
        "version": version,
        "made": meta["built"],
        "lats": meta["lats"],
        "lons": meta["lons"],
        "wet": base64.b64encode(constants.mask).decode(),
        "points": meta["points"],
        "days": listed,
        "source": {"id": "tide_model", "name": "Our own tide model"},
    }
    # What the methods page prints about them, and about the run of the tide in the forecast.
    printed = ("how", "limits", "sources", "check", "places", "usual_peak")
    index |= {key: meta[key] for key in printed if key in meta}
    if "places" in meta:
        index["tide_run"] = config.TIDE_RUN
    publish.write_json(published / "currents.json", index)
    # A page that loaded the index an hour ago may still ask for the day before.
    keep = {entry["file"] for entry in listed}
    yesterday = (hours[0].astimezone(config.NZ).date() - timedelta(days=1)).isoformat()
    for path in published.glob("currents_*.json"):
        match = re.fullmatch(r"currents_(\d{4}-\d\d-\d\d)_[0-9a-f]{8}\.json", path.name)
        if match and path.name not in keep and match.group(1) < yesterday:
            path.unlink()
    return index
