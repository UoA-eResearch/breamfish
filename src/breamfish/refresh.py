"""The hourly run: fetch the sources, build the documents, publish them."""

import sys
from datetime import UTC, datetime
from pathlib import Path

from breamfish import aerial, currents, habitat_hours, publish, tiderun
from breamfish.sources import cluster_boats, cluster_wind, linz_tides, openmeteo


def log(text: str) -> None:
    print(text, file=sys.stderr)


def summary(source_id: str, result: dict) -> str:
    """The one log line for a source."""
    if result["data"] is None:
        return f"{source_id}: FAILED, {result['message']}"
    state = "STALE" if result["stale"] else "ok"
    line = f"{source_id}: {state}, fetched {publish.iso_minute(result['fetched_at'])}"
    return f"{line}, {result['message']}" if result["message"] else line


def has_wind(forecast: list, hours: list) -> bool:
    """Does the forecast hold at least one wind value inside the window?"""
    return any(point["wind_speed_10m"].get(t) is not None for point in forecast for t in hours)


def field_has_wind(field: dict, hours: list) -> bool:
    """Does the wind field hold at least one wind value inside the window?"""
    return has_wind(field["points"], hours)


def run(data_dir: Path, get, now=None) -> int:
    """Refresh the published files and return the process exit code.

    get(url, params) fetches a URL and returns the body as bytes; tests pass a fake.
    Exit code 1 means there was no usable forecast, so conditions.json was left as it
    was. A missing marine or tide source only leaves nulls and still exits 0. So does a
    missing wind field: wind.json is left as it was and the map goes without it.
    """
    now = now or datetime.now(UTC)
    hours = publish.window(now)
    cache_dir = data_dir / "cache"
    published_dir = data_dir / "published"
    cache_dir.mkdir(parents=True, exist_ok=True)
    published_dir.mkdir(parents=True, exist_ok=True)

    forecast = openmeteo.fetch_forecast(get, cache_dir, now)
    marine = openmeteo.fetch_marine(get, cache_dir, now)
    tide = linz_tides.fetch_events(get, cache_dir, hours[0], hours[-1], now)
    field = openmeteo.fetch_wind_field(get, cache_dir, now)
    fine = cluster_wind.fetch(get, cache_dir, now)  # None unless an address is configured
    boats = cluster_boats.fetch(get, cache_dir, now)  # the same

    if forecast["data"] is not None and not has_wind(forecast["data"], hours):
        message = "no wind values for the next seven days"
        forecast = {"data": None, "fetched_at": None, "stale": False, "message": message}
    if field["data"] is not None and not field_has_wind(field["data"], hours):
        message = "no wind values for the next seven days"
        field = {"data": None, "fetched_at": None, "stale": False, "message": message}

    sources = [
        ("openmeteo_forecast", "Open-Meteo forecast", forecast),
        ("openmeteo_marine", "Open-Meteo marine", marine),
        ("linz_tides", "LINZ tide predictions", tide),
        ("openmeteo_wind_field", "Open-Meteo wind field", field),
    ]
    if fine is not None:
        if fine["data"] is not None and not any(t in fine["data"]["hours"] for t in hours):
            message = "the newest run holds no hour of the next seven days"
            fine = {"data": None, "fetched_at": None, "stale": False, "message": message}
        sources.append(("cluster_wind", "Our own 1 km wind forecast", fine))
    if boats is not None:
        sources.append(("cluster_boats", "Boats in 3 m pictures", boats))
    # The aerial photo's archive has its own command and timer (aerial.py). Here it is
    # only reported, from what that command left, so status.json says how it stands.
    photo = aerial.status(data_dir)  # None unless an address is configured
    if photo is not None:
        sources.append(("cluster_aerial", "Aerial photo archive", photo))
    for source_id, _, result in sources:
        log(summary(source_id, result))

    # The tidal currents need no source: they are predicted from constants in the package.
    # If those cannot be read, the forecast goes without the run of the tide and the map
    # without the currents; the rest of the run goes on.
    constants, places = None, []
    try:
        constants = currents.Constants()
        places = tiderun.build(constants, hours)
    except (OSError, ValueError, KeyError) as error:
        log(f"the run of the tide left out: {error}")

    # Never replace a good conditions.json with an empty one.
    if forecast["data"] is not None:
        document = publish.build_conditions(
            now, forecast["data"], marine["data"], tide["data"], places
        )
        publish.write_json(published_dir / "conditions.json", document)
    else:
        log("conditions.json left as it was: no usable forecast")
    # The same for the wind on the map. The site checks status.json before it draws it.
    if field["data"] is not None:
        document = publish.build_wind(now, field["data"], field["fetched_at"])
        publish.write_json(published_dir / "wind.json", document)
    else:
        log("wind.json left as it was: no usable wind field")
    # And for the fine wind, when there is one. It is optional: the map draws the
    # public forecast without it, so its trouble is reported but is not the site's.
    if fine is not None:
        if fine["data"] is not None:
            document = publish.build_fine_wind(now, fine["data"], fine["fetched_at"])
            publish.write_json(published_dir / "wind_fine.json", document)
        else:
            log("wind_fine.json left as it was: no usable run from the cluster")
    # The same for the boats counted in 3 m pictures: the last good count stays.
    if boats is not None:
        if boats["data"] is not None:
            document = publish.build_planet_boats(now, boats["data"], boats["fetched_at"])
            publish.write_json(published_dir / "boats_planet.json", document)
        else:
            log("boats_planet.json left as it was: no usable count from the cluster")
    if constants is None:
        log("currents.json left as it was: the constants could not be read")
    else:
        try:
            currents.publish_into(published_dir, constants, hours, now)
        except (OSError, ValueError, KeyError) as error:
            log(f"currents.json left as it was: {error}")
    # The catch forecast, on trial: the season's habitat index with the tide, the wind
    # against it and the water temperature laid over it. It fetches nothing of its own:
    # the wind is the public forecast's field, never the cluster's. If any of it fails,
    # its files are left as they were and the map shows the season's index.
    try:
        if constants is None:
            raise ValueError("the tide's constants could not be read")
        habitat_hours.publish_into(
            published_dir,
            habitat_hours.Inputs.load(),
            constants,
            marine["data"],
            hours,
            now,
            field["data"],
        )
    except (OSError, ValueError, KeyError) as error:
        log(f"habitat_hours.json left as it was: {error}")
    status = publish.build_status(
        now, sources, optional=("cluster_wind", "cluster_boats", "cluster_aerial")
    )
    publish.write_json(published_dir / "status.json", status)
    return 0 if forecast["data"] is not None else 1
