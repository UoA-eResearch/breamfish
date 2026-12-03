"""The run of the tide at named places, hour by hour.

A place is one point of the currents lattice, named in tide_currents.json with its usual
peak: the ordinary fastest current of a tide there. An hour's current is given as a
share of that, so that "running" means the same in a channel and on a bank beside it.

It is the tide's share of the current alone, from our own model (currents.py), and it
is on trial. Where the tide is weak the wind moves the water more than the tide does,
so a place whose usual peak is under config.TIDE_RUN["min_peak_kn"] is not rated.
"""

import math
from datetime import timedelta

from breamfish import config, publish


def towards(east: float, north: float) -> int:
    """The bearing the water is going to, in degrees clockwise from north."""
    return round(math.degrees(math.atan2(east, north))) % 360


def along(east: float, north: float, bearing: float) -> float:
    """The part of a current that runs along a bearing; against it is negative."""
    angle = math.radians(bearing)
    return east * math.sin(angle) + north * math.cos(angle)


def run_class(share: float) -> int:
    """1 slack, 2 moving, 3 running, from the share of the usual peak."""
    rule = config.TIDE_RUN
    if share < rule["slack_share"]:
        return 1
    return 3 if share >= rule["running_share"] else 2


def hour_of(flow: list[tuple[float, float]]) -> tuple[float, float, float]:
    """One hour, from the current at a few moments in it: (speed, east, north).

    The speed is the average of the speeds. East and north are the average of the
    current itself, which is where the water went on the whole: in an hour that holds
    the turn of the tide the two differ, and that is the point.
    """
    speed = sum(math.hypot(east, north) for east, north in flow) / len(flow)
    east = sum(east for east, _ in flow) / len(flow)
    north = sum(north for _, north in flow) / len(flow)
    return speed, east, north


def build(constants, hours: list) -> list[dict]:
    """The "places" of conditions.json's tide: one entry for each named place.

    [] when the constants name no places or hold no usual peak. For each hour:

        speed_kn      the average speed over the hour
        towards_deg   where the water went on the whole
        along_kn      that, along the way the flood runs: the ebb is negative
        share         speed_kn over the usual peak
        state         "flood", "ebb" or "slack"
        run           1 slack, 2 moving, 3 running; 0 where the place is not rated

    share, state and run are None, None and 0 at a place that is not rated.
    """
    places = constants.meta.get("places") or []
    if not places or constants.usual_peak is None:
        return []
    near = [timedelta(minutes=minutes) for minutes in config.TIDE_RUN["near_minutes"]]
    times = [t + offset for t in hours for offset in near]
    flows = constants.series([place["point"] for place in places], times)
    out = []
    for place, flow in zip(places, flows, strict=True):
        peak = publish.rounded(constants.usual_peak[place["point"]], 2)
        rated = peak >= config.TIDE_RUN["min_peak_kn"]
        entry = {
            "id": place["id"],
            "name": place["name"],
            "lat": place["lat"],
            "lon": place["lon"],
            "usual_peak_kn": peak,
            "flood_deg": place["flood_deg"],
            "rated": rated,
            "speed_kn": [],
            "towards_deg": [],
            "along_kn": [],
            "share": [],
            "state": [],
            "run": [],
        }
        for n in range(len(hours)):
            speed, east, north = hour_of(flow[n * len(near) : (n + 1) * len(near)])
            with_flood = along(east, north, place["flood_deg"])
            entry["speed_kn"].append(publish.rounded(speed, 2))
            entry["towards_deg"].append(towards(east, north))
            entry["along_kn"].append(publish.rounded(with_flood, 2))
            if not rated:
                entry["share"].append(None)
                entry["state"].append(None)
                entry["run"].append(0)
                continue
            # Classed on the rounded share, so the class agrees with the figure shown.
            share = publish.rounded(speed / peak, 2)
            level = run_class(share)
            entry["share"].append(share)
            entry["state"].append("slack" if level == 1 else "flood" if with_flood >= 0 else "ebb")
            entry["run"].append(level)
        out.append(entry)
    return out
