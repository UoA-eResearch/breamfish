"""The comfort rating: 3 good, 2 fair, 1 poor, 0 no data."""

from breamfish import config


def in_sector(direction, sector) -> bool:
    """Is a wind direction (degrees it blows FROM) inside sector (start, end)?

    A sector runs clockwise from start to end, both ends included, and may wrap
    through north: 350 is inside (300, 60).
    """
    if direction is None or sector is None:
        return False
    start, end = sector
    return (direction - start) % 360 <= (end - start) % 360


def grade(value, good_limit, fair_limit) -> int:
    if value <= good_limit:
        return 3
    if value <= fair_limit:
        return 2
    return 1


def rate(style: str, zone: dict, hour: dict) -> tuple[int, str]:
    """Rate one hour for one style in one zone. Returns (class, limit).

    hour holds wind_kn, gust_kn, wave_m, rain_mm, wind_dir and tide_rate, any of which
    may be None. It may also hold tide_state and tide_share, the run of the tide at the
    zone's place (tiderun.py). limit names what held the class down, or "ok".
    """
    wind, gust, wave = hour["wind_kn"], hour["gust_kn"], hour["wave_m"]
    if wind is None or gust is None:
        return 0, "no_data"

    good = config.THRESHOLDS[style]["good"]
    fair = config.THRESHOLDS[style]["fair"]
    # Listed in tie-break order: when two are equally bad, the first one is named.
    grades = [
        ("gust", grade(gust, good["gust_kn"], fair["gust_kn"])),
        ("wind", grade(wind, good["wind_kn"], fair["wind_kn"])),
    ]
    if wave is not None:  # no wave data: rate on wind and gust alone
        grades.append(("swell", grade(wave, good["wave_m"], fair["wave_m"])))
    limit, level = min(grades, key=lambda item: item[1])
    if level == 3:
        limit = "ok"

    mod = config.MODIFIERS
    rain, tide_rate = hour["rain_mm"], hour["tide_rate"]
    offshore = in_sector(hour["wind_dir"], zone["offshore_from"])
    onshore = in_sector(hour["wind_dir"], zone["onshore_from"])
    # The tide is going out hard when the level is falling fast or when the modelled ebb
    # is running. Either is enough: the model is on trial, so it may add this warning
    # but never take it away.
    falling = tide_rate is not None and tide_rate <= mod["ebb_rate_m_per_h"]
    running_out = (
        hour.get("tide_state") == "ebb" and (hour.get("tide_share") or 0) >= mod["ebb_share"]
    )
    ebbing = falling or running_out
    rough = wind >= mod["ebb_wind_kn"] or (wave is not None and wave >= mod["ebb_wave_m"])

    # Each modifier that applies lowers the class by one (never below 1) and takes over
    # as the limit. They are applied in this order, so the last one to apply is named.
    modifiers = [
        ("rain", rain is not None and rain >= mod["rain_mm"]),
        ("offshore_wind", style == "kayak" and offshore and wind >= mod["offshore_wind_kn"]),
        ("onshore_wind", style == "shore" and onshore and wind >= mod["onshore_wind_kn"]),
        (
            "wind_against_tide",
            style in ("boat", "kayak") and zone["ebb_hazard"] and ebbing and onshore and rough,
        ),
    ]
    for name, applies in modifiers:
        if applies:
            level = max(level - 1, 1)
            limit = name
    return level, limit


def longest_run(wanted: list[bool]) -> tuple[int, int] | None:
    """The first and last index of the longest unbroken run of True; the earliest of equals."""
    best = run = None
    for i, yes in enumerate(wanted):
        if not yes:
            run = None
            continue
        run = (run[0], i) if run else (i, i)
        if best is None or run[1] - run[0] > best[1] - best[0]:
            best = run
    return best


def best_window(levels: list, moving: list, daylight: list, ahead: list) -> dict:
    """The best run of daylight hours still to come, among the hours of one day.

    levels is the comfort class of each hour. moving is True where the tide is running
    at the zone's place, False where it is slack, and None where the place is not rated.
    daylight and ahead say which hours are in daylight and which are not yet gone.

    A run of good hours with the tide moving is looked for first, then of fair or
    better. Only when the tide is slack through every such hour is comfort taken alone,
    and the answer says so: "tide" is True, False, or None where the tide is not rated.
    "first" and "last" index the lists.
    """
    usable = [light and still for light, still in zip(daylight, ahead, strict=True)]
    if not any(usable):
        return {"kind": "daylight_over"}
    rated = any(state is not None for state in moving)
    for with_tide in (True, False) if rated else (False,):
        for target, kind in ((3, "good"), (2, "fair")):
            run = longest_run(
                [
                    ok and level >= target and (state is True or not with_tide)
                    for ok, level, state in zip(usable, levels, moving, strict=True)
                ]
            )
            if run:
                tide = with_tide if rated else None
                return {"kind": kind, "first": run[0], "last": run[1], "tide": tide}
    forecast = any(level > 0 for level, still in zip(levels, ahead, strict=True) if still)
    return {"kind": "poor" if forecast else "no_forecast"}
