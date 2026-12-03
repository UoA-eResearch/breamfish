"""Build the published documents and write files so readers never see half of one."""

import json
import math
import os
from datetime import UTC, timedelta
from pathlib import Path

from breamfish import conditions, config, sun, tides


def iso_minute(t) -> str:
    return t.strftime("%Y-%m-%dT%H:%MZ")


def iso_second(t) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def rounded(value, places: int):
    if value is None:
        return None
    if places == 0:
        return round(value)
    return round(value, places) + 0.0  # the + 0.0 turns -0.0 into 0.0


def window(now) -> list:
    """The hours conditions.json covers, in UTC, starting at local midnight today.

    New Zealand's offset from UTC is always a whole number of hours, so local midnight
    falls exactly on a UTC hour.
    """
    local_midnight = now.astimezone(config.NZ).replace(hour=0, minute=0, second=0, microsecond=0)
    start = local_midnight.astimezone(UTC)
    return [start + timedelta(hours=n) for n in range(config.HOURS)]


def write_atomic(path: Path, data: bytes) -> None:
    """Replace path with data in one step: a reader sees the old file or the new one.

    The temporary file is opened the ordinary way, not with tempfile, so that it gets
    the usual permissions (0644 under the default umask) and the web server can read
    the result. tempfile would make it 0600.
    """
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write_json(path: Path, document: dict) -> None:
    # allow_nan=False: NaN is not valid JSON and a browser would reject the whole file.
    # It raises before anything is written, so the published file stays as it was.
    text = json.dumps(document, separators=(",", ":"), allow_nan=False)
    write_atomic(path, (text + "\n").encode())


def build_zone(
    zone: dict,
    weather: dict,
    marine: dict | None,
    hours: list,
    tide_rate: list,
    place: dict | None = None,
    days: list | None = None,
):
    """One entry of "zones". weather and marine are this zone's parsed Open-Meteo points.

    place is the zone's entry of the tide's "places", or None when there is none, and
    days is local_days' answer; without days no best window is worked out.

    Values are matched to hours by timestamp, so a missing hour becomes null and never
    shifts the ones after it.
    """
    out = {
        "id": zone["id"],
        "name": zone["name"],
        "lat": zone["lat"],
        "lon": zone["lon"],
        "weather_cell": weather["cell"],
        "marine_cell": marine["cell"] if marine else None,
        "tide_place": zone["tide_place"],
    }
    for key, variable, places in config.WEATHER_FIELDS:
        out[key] = [rounded(weather[variable].get(t), places) for t in hours]
    for key, variable, places in config.MARINE_FIELDS:
        series = marine[variable] if marine else {}
        out[key] = [rounded(series.get(t), places) for t in hours]

    # Rated on the rounded values, so the class always agrees with the numbers shown.
    rated = ("wind_kn", "gust_kn", "wave_m", "rain_mm", "wind_dir")
    per_hour = [
        {
            "tide_rate": tide_rate[n],
            "tide_state": place["state"][n] if place else None,
            "tide_share": place["share"][n] if place else None,
            **{key: out[key][n] for key in rated},
        }
        for n in range(len(hours))
    ]
    out["comfort"] = {}
    out["limit"] = {}
    for style in config.STYLES:
        ratings = [conditions.rate(style, zone, hour) for hour in per_hour]
        out["comfort"][style] = [level for level, _ in ratings]
        out["limit"][style] = [limit for _, limit in ratings]
    if days is not None:
        # True where the tide is running, False where slack, None where it is not rated.
        moving = [
            place["run"][n] >= 2 if place and place["rated"] else None for n in range(len(hours))
        ]
        out["window"] = {
            style: [best_window(day, hours, out["comfort"][style], moving) for day in days]
            for style in config.STYLES
        }
    return out


def local_days(hours: list, now, sun_days: list[dict]) -> list[dict]:
    """The local dates of the window, each with which hours are its own, which of those
    are in daylight, and which are not yet gone.

    sun_days is build_sun's answer. An hour is in daylight from sunrise up to sunset,
    by the times as they are published, so that the site, which shades the night from
    the same times, never disagrees. An hour is gone when the next one has begun.
    """
    current = max((n for n, t in enumerate(hours) if t <= now), default=0)
    days = []
    for entry in sun_days:
        own = [
            n
            for n, t in enumerate(hours)
            if t.astimezone(config.NZ).date().isoformat() == entry["date"]
        ]
        days.append(
            {
                "date": entry["date"],
                "hours": own,
                "daylight": [
                    entry["sunrise"] <= iso_minute(hours[n]) < entry["sunset"] for n in own
                ],
                "ahead": [n >= current for n in own],
            }
        )
    return days


def best_window(day: dict, hours: list, levels: list, moving: list) -> dict:
    """One day's entry of a zone's "window": conditions.best_window, with its times."""
    own = day["hours"]
    found = conditions.best_window(
        [levels[n] for n in own], [moving[n] for n in own], day["daylight"], day["ahead"]
    )
    entry = {"date": day["date"], "kind": found["kind"]}
    if "first" in found:
        entry["from"] = iso_minute(hours[own[found["first"]]])
        entry["to"] = iso_minute(hours[own[found["last"]]] + timedelta(hours=1))
        entry["tide"] = found["tide"]
    return entry


def tide_range(events: list[dict], t) -> float | None:
    """From high to low, or low to high, of the tide that t is part of, in metres."""
    pair = tides.bracket(events, t)
    return None if pair is None else abs(pair[1]["h"] - pair[0]["h"])


def range_label(metres: float | None) -> str | None:
    """ "springs", "neaps" or "between", by config.TIDE_RANGE."""
    if metres is None:
        return None
    if metres >= config.TIDE_RANGE["springs_m"]:
        return "springs"
    return "neaps" if metres <= config.TIDE_RANGE["neaps_m"] else "between"


def build_sun(hours: list) -> list[dict]:
    """The "sun" list: one entry per local date, times to the nearest minute."""
    days = []
    for day in sun.sun_times(hours[0], hours[-1]):
        entry = {"date": day["date"]}
        for name in ("dawn", "sunrise", "sunset", "dusk"):
            entry[name] = iso_minute(day[name] + timedelta(seconds=30))
        days.append(entry)
    return days


def build_conditions(
    now,
    forecast: list,
    marine: list | None,
    tide_events: list | None,
    tide_places: list | None = None,
) -> dict:
    """The conditions.json document.

    forecast and marine hold one parsed point per zone, in config.ZONES order. marine
    and tide_events may be None when that source is down; those parts come out as nulls.
    tide_places is tiderun.build's answer: the run of the tide at the named places. With
    none, the zones are rated and their best hours chosen without it.
    """
    hours = window(now)
    tide_events = tides.events_around(tide_events or [], hours[0], hours[-1])
    tide_rate = [rounded(tides.rate_at(tide_events, t), 2) for t in hours]
    # Rounded first, so the name always agrees with the figure shown.
    ranges = [rounded(tide_range(tide_events, t), 1) for t in hours]
    places = {place["id"]: place for place in tide_places or []}
    sun_days = build_sun(hours)
    days = local_days(hours, now, sun_days)

    return {
        "schema": 1,
        "generated_at": iso_second(now),
        "timezone": config.TIMEZONE,
        "hours": [iso_minute(t) for t in hours],
        "tide": {
            "port": config.TIDE_PORT,
            "datum": config.TIDE_DATUM,
            "events": [
                {"t": iso_minute(e["t"]), "type": e["type"], "h": e["h"]} for e in tide_events
            ],
            "height": [rounded(tides.height_at(tide_events, t), 2) for t in hours],
            "rate": tide_rate,
            "range_m": ranges,
            "range_label": [range_label(metres) for metres in ranges],
            "places": tide_places or [],
        },
        "sun": sun_days,
        "zones": [
            build_zone(
                zone,
                forecast[i],
                marine[i] if marine else None,
                hours,
                tide_rate,
                places.get(zone["tide_place"]),
                days,
            )
            for i, zone in enumerate(config.ZONES)
        ],
        "thresholds": {
            "styles": config.THRESHOLDS,
            "modifiers": config.MODIFIERS,
            "tide_run": config.TIDE_RUN,
            "tide_range": config.TIDE_RANGE,
            "zones": {
                zone["id"]: {
                    "offshore_from": zone["offshore_from"],
                    "onshore_from": zone["onshore_from"],
                    "ebb_hazard": zone["ebb_hazard"],
                }
                for zone in config.ZONES
            },
        },
    }


def blowing_to(speed, direction) -> tuple:
    """The east and north parts of a wind, as where the air is going.

    direction is where the wind blows from, in degrees clockwise from north, which is
    how forecasts give it. So a northerly of 10 knots is (0, -10): the air moves south.
    """
    if speed is None or direction is None:
        return None, None
    bearing = math.radians(direction)
    return rounded(-speed * math.sin(bearing), 1), rounded(-speed * math.cos(bearing), 1)


def wind_frames(field: dict, hours: list) -> tuple[list, list]:
    """The east and north parts at every lattice point, for each hour.

    An hour with no value at any point is None, not a row of nulls.
    """
    east, north = [], []
    for t in hours:
        parts = [
            blowing_to(point["wind_speed_10m"].get(t), point["wind_direction_10m"].get(t))
            for point in field["points"]
        ]
        empty = all(u is None for u, _ in parts)
        east.append(None if empty else [u for u, _ in parts])
        north.append(None if empty else [v for _, v in parts])
    return east, north


def cell_km(lats: list, lons: list) -> list:
    """About how far apart the lattice's points are, [north-south, east-west], in km."""
    degree_km = 111.2
    middle = math.radians(sum(lats) / len(lats))
    down = (lats[0] - lats[-1]) / (len(lats) - 1)
    across = sum((row[-1] - row[0]) / (len(row) - 1) for row in lons) / len(lons)
    return [rounded(down * degree_km, 1), rounded(across * degree_km * math.cos(middle), 1)]


def build_wind(now, field: dict, fetched_at) -> dict:
    """The wind.json document: the forecast wind over the whole map, hour by hour.

    field is openmeteo.parse_wind_field's result. u and v are knots, and say where the
    air is going, so the site can draw it moving without averaging compass bearings.
    The hours are conditions.json's hours.
    """
    hours = window(now)
    east, north = wind_frames(field, hours)
    return {
        "schema": 1,
        "generated_at": iso_second(now),
        "fetched_at": iso_minute(fetched_at),
        "hours": [iso_minute(t) for t in hours],
        "unit": "kn",
        "source": {
            "id": "openmeteo_wind_field",
            "name": "Open-Meteo forecast",
            "cell_km": cell_km(field["lats"], field["lons"]),
        },
        "grid": {
            "nrows": len(field["lats"]),
            "ncols": len(field["lons"][0]),
            "lats": field["lats"],
            "lons": field["lons"],
        },
        "u": east,
        "v": north,
    }


def build_fine_wind(now, run: dict, fetched_at) -> dict:
    """The wind_fine.json document: the cluster's 1 km forecast, in wind.json's shape.

    run is cluster_wind.parse's result. Its hours are laid onto the hours of
    conditions.json, so the site can use either file for an hour without caring
    which; an hour the run does not reach is null.
    """
    hours = window(now)
    at = {t: n for n, t in enumerate(run["hours"])}
    return {
        "schema": 1,
        "generated_at": iso_second(now),
        "fetched_at": iso_minute(fetched_at),
        "hours": [iso_minute(t) for t in hours],
        "unit": "kn",
        "source": {
            "id": "cluster_wind",
            "name": "Our own 1 km forecast",
            "cell_km": run["cell_km"],
            "model_km": run["model_km"],
            "model": run["model"],
            "cycle": run["cycle"],
            "run_at": iso_minute(run["generated_at"]),
        },
        "grid": run["grid"],
        "u": [run["u"][at[t]] if t in at else None for t in hours],
        "v": [run["v"][at[t]] if t in at else None for t in hours],
    }


def boats_band(boats: int, seen: int) -> int | None:
    """The band a square is drawn in: None when it was clear on too few passes to say,
    0 when it was seen and held no boat, then one more for each break the boats seen
    for each clear pass go past (config.PLANET_BOATS_BREAKS)."""
    if seen < config.PLANET_BOATS_MIN_PASSES:
        return None
    if not boats:
        return 0
    return 1 + sum(1 for edge in config.PLANET_BOATS_BREAKS if boats / seen > edge)


def boats_band_labels() -> list[str]:
    def plain(value: float) -> str:
        return f"{value:g}"

    breaks = config.PLANET_BOATS_BREAKS
    middle = [
        f"{plain(low)} to {plain(high)}" for low, high in zip(breaks, breaks[1:], strict=False)
    ]
    return [
        "Seen, no boat",
        f"Up to {plain(breaks[0])} a pass",
        *middle,
        f"Over {plain(breaks[-1])} a pass",
    ]


def years_said(years: list[int]) -> str:
    """2026, or 2025–2026: the years of the pictures, for Planet's credit line."""
    return str(years[0]) if years[0] == years[-1] else f"{years[0]}–{years[-1]}"


def build_planet_boats(now, count: dict, fetched_at) -> dict:
    """The boats_planet.json document: the cluster's count of boats in 3 m pictures.

    count is cluster_boats.parse's result. Everything the site says about the layer
    is put together here: the totals, the band each square is drawn in, the words
    and Planet's credit. The site only shows it. It is where boats were, never where
    fish are, and it is on trial.
    """
    stages = count["stages"]
    passes = count["passes"]
    local = [p["t"].astimezone(config.NZ) for p in passes]
    years = sorted({t.year for t in local})
    clocks = sorted(t.strftime("%H:%M") for t in local)
    at_stage = {stage: sum(1 for p in passes if p["stage"] == stage) for stage in stages}
    groups = [("rest", "At rest"), ("under_way", "Under way")]
    squares = []
    for square in count["squares"]:
        seen = sum(square["seen"])
        entry = {"ring": square["ring"], "fixed": square["fixed"], "seen": seen}
        for group, _ in groups:
            boats = sum(square[group])
            entry[group] = boats
            entry[f"{group}_band"] = boats_band(boats, seen)
        entry["by_stage"] = {key: square[key] for key in ("seen", "rest", "under_way")}
        squares.append(entry)
    weekend = sum(1 for p in passes if p["weekend"])
    return {
        "schema": 1,
        "generated_at": iso_second(now),
        "fetched_at": iso_minute(fetched_at),
        "made": iso_minute(count["made"]),
        # After this the cluster's job has plainly stopped, and the site stops showing it.
        "show_until": iso_minute(count["made"] + config.PLANET_BOATS_MAX_AGE),
        "on_trial": True,
        "label": "Boats in 3 m pictures",
        "square_m": 1000,
        "first_pass": passes[0]["day"].isoformat(),
        "last_pass": passes[-1]["day"].isoformat(),
        "weekend_passes": weekend,
        "stages": [
            {"id": stage, "label": config.PLANET_BOATS_STAGES[stage], "passes": at_stage[stage]}
            for stage in stages
        ],
        "turn_hours": count["turn_hours"],
        "groups": [
            {
                "id": group,
                "label": label,
                "boats": sum(p[group] for p in passes),
                "boats_per_pass": rounded(sum(p[group] for p in passes) / len(passes), 1),
            }
            for group, label in groups
        ],
        "passes": [
            {
                "t": iso_minute(p["t"]),
                "day": p["day"].isoformat(),
                "weekend": p["weekend"],
                "stage": p["stage"],
                "height_m": p["height_m"],
                "clear": rounded(p["clear"], 0),
                "squares_seen": p["squares_seen"],
                "rest": p["rest"],
                "under_way": p["under_way"],
            }
            for p in passes
        ],
        "min_passes": config.PLANET_BOATS_MIN_PASSES,
        "bands": {
            "breaks_per_pass": list(config.PLANET_BOATS_BREAKS),
            "labels": boats_band_labels(),
            "too_few": (
                f"Clear on fewer than {config.PLANET_BOATS_MIN_PASSES} passes: too few to say"
            ),
        },
        "squares": squares,
        "fixed_squares": sum(1 for s in squares if s["fixed"]),
        "check": {
            "kept": 604,
            "boats": 577,
            "not_boats": 12,
            "cannot_tell": 15,
            "days": 6,
            "judged_by": (
                "Claude, the AI assistant that wrote the count's rules, by eye, in December 2026. "
                "No person has checked it."
            ),
            "note": (
                "From the trial the monthly count grew out of: everything "
                "the rules kept on six days of pictures, and one day of the islands. A day "
                "the rules had not seen gave 79 boats of 85 kept."
            ),
        },
        "source": {
            "name": "PlanetScope surface reflectance, 3 m, eight bands",
            "licence": (
                "Planet Education and Research Program, non-commercial. The pictures "
                "themselves are not published here, and no boat's position is."
            ),
        },
        # The line Planet's terms ask for beside anything made from its pictures, and
        # how they ask to be cited among sources (docs/imagery.md).
        "credit": f"Boat counts made from imagery © {years_said(years)} Planet Labs",
        "credit_url": "https://www.planet.com",
        "citation": (
            f"Planet Team ({years[-1]}). Planet Application Program Interface: In Space for "
            "Life on Earth. San Francisco, CA. https://api.planet.com."
        ),
        "note": "Where boats were when a satellite passed, not where fish are.",
        "how": (
            "Each month a few clear days of PlanetScope pictures, about 3 m to a pixel, are "
            "searched for small spots brighter than the water around them, more than 30 m "
            "from land. A spot is counted as a boat unless it is too small, has the colour "
            "of rock, sand or sunlight on the water, looks like surf, lies in water too "
            "ruffled to tell, or sits where other days show a rock. A boat with a wake, or "
            "one that has moved between the colours of one picture, is counted as under "
            "way; the others as at rest. Each 1 km square shows the boats seen in it for "
            "each pass on which it was clear. The stage of the tide is the water level's "
            f"at Marsden Point: within {count['turn_hours']:g} h of high or low water, or "
            "rising or falling between."
        ),
        "limits": [
            (
                f"The pictures here were taken between {clocks[0]} and {clocks[-1]} New "
                "Zealand time. Where boats are at dawn, at dusk or at night is not in it."
            ),
            (
                f"There are {len(passes)} passes, {weekend} of them on weekends or holidays, "
                "because clear weekends are chosen first. It is where boats were on fine "
                "days off, not on an ordinary day."
            ),
            (
                "A boat at rest may be fishing, at anchor for lunch or on a mooring. A boat "
                "under way is going somewhere. Neither says where fish are."
            ),
            (
                "A boat with a dark or red top can be taken for rock and left out, and a "
                "wave breaking well off a beach has been counted as a boat."
            ),
            (
                "Days with sun glint or cloud are avoided, and water too ruffled to tell is "
                "left out of the day, so a square is not seen on every pass."
            ),
            (
                "With so few passes a difference of a boat or two between neighbouring "
                "squares means nothing."
            ),
            (
                "The stage of the tide is the level's. The current in the harbour turns "
                "later than the level does."
            ),
        ],
    }


def build_status(now, sources: list, optional: tuple = ()) -> dict:
    """The status.json document. sources is a list of (id, name, fetch result).

    A source whose id is in optional is reported like any other and marked so, and
    does not count towards "ok": the site is whole without it.
    """
    entries = [
        {
            "id": source_id,
            "name": name,
            "ok": result["data"] is not None,
            "stale": result["stale"],
            "fetched_at": iso_minute(result["fetched_at"]) if result["fetched_at"] else None,
            "message": result["message"],
        }
        | ({"optional": True} if source_id in optional else {})
        for source_id, name, result in sources
    ]
    return {
        "generated_at": iso_second(now),
        "ok": all(entry["ok"] for entry in entries if not entry.get("optional")),
        "sources": entries,
    }
