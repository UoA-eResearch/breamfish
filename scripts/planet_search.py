#!/usr/bin/env python3
"""Ask Planet what pictures it holds of the bay, and which of them this key may download.

    uv run --env-file .env python scripts/planet_search.py

It only searches. Searching uses no quota, downloads nothing and orders nothing, so it
is safe to run as often as you like. It prints a report and writes no file:

- the plan behind the key: its dates, its download quota and how much is used;
- the kinds of picture the key can see;
- for each kind, how many pictures touch the study box in each year, on how many days,
  how many of them are clear, how many the key may download, and how new those are;
- from the newest clear pictures: the time of day they were taken, how fine they are,
  and which files (assets) of each the key may download.

The key comes from the environment (PL_API_KEY) and is sent only to api.planet.com.
Keep it in a file named .env at the top of the repo, which git ignores, as one line:

    PL_API_KEY=...

Request shapes are from Planet's Data API pages (docs.planet.com/develop/apis/data),
read on 3 December 2026. Standard library only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from zoneinfo import ZoneInfo

API = "https://api.planet.com/"
DATA = API + "data/v1/"
PLANS = API + "account/v1/my/subscriptions"
KEY_ENV = "PL_API_KEY"
# Generic on purpose: the key already says whose request it is.
USER_AGENT = "planet-search-script/0.1"

# The study box (docs/data-sources.md): west, south, east, north.
BOX = (174.38, -36.12, 174.80, -35.78)

# PlanetScope is the near-daily 3 m imagery. The SkySat kinds are 0.5 m but taken only
# on request, so there may be few or none; they are asked about to find out.
ITEM_TYPES = ("PSScene", "SkySatScene", "SkySatCollect")

# Judgement: PlanetScope's daily coverage began about 2017; a year earlier costs nothing.
SINCE = "2016-01-01"
# Judgement: a picture counts as clear when a fifth or less of it is cloud. This is
# Planet's figure for the whole picture, not for the part over the bay.
CLOUD = 0.2
# The most pictures one search page returns (Planet's limit).
PAGE = 250

DISPLAY_ZONE = ZoneInfo("Pacific/Auckland")


class Refused(Exception):
    """Planet answered with an error."""

    def __init__(self, code: int, detail: str):
        super().__init__(f"HTTP {code}: {detail}")
        self.code = code


class _StayAtPlanet(urllib.request.HTTPRedirectHandler):
    """The key travels in a header, so never follow a redirect to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith(API):
            raise urllib.error.HTTPError(newurl, code, "redirect away from Planet", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_StayAtPlanet)


def call(url: str, key: str, body: dict | None = None):
    """GET url, or POST body to it as JSON, and return the JSON answer."""
    if not url.startswith(API):
        raise ValueError(f"not a Planet address, so the key is not sent: {url}")
    headers = {"Authorization": f"api-key {key}", "User-Agent": USER_AGENT}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    for attempt in range(5):
        request = urllib.request.Request(url, data=data, headers=headers)
        try:
            with _OPENER.open(request, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 429 and attempt < 4:
                time.sleep(_wait_s(error.headers.get("Retry-After"), attempt))
                continue
            detail = error.read().decode("utf-8", "replace").strip()[:300]
            raise Refused(error.code, detail or error.reason) from None
    raise AssertionError("unreachable")


def _wait_s(retry_after: str | None, attempt: int) -> float:
    try:
        return min(float(retry_after), 60.0)
    except (TypeError, ValueError):
        return float(2**attempt)


def box_polygon(box: tuple[float, float, float, float]) -> dict:
    west, south, east, north = box
    ring = [[west, south], [east, south], [east, north], [west, north], [west, south]]
    return {"type": "Polygon", "coordinates": [ring]}


def box_area_km2(box: tuple[float, float, float, float]) -> float:
    """Rough area, good to a percent or so at this size: for comparing with a quota."""
    west, south, east, north = box
    km_per_degree = 111.2
    across = (east - west) * km_per_degree * math.cos(math.radians((south + north) / 2))
    return across * (north - south) * km_per_degree


def search_filter(
    box: tuple[float, float, float, float],
    since: str,
    cloud: float | None = None,
    downloadable: bool = False,
) -> dict:
    """Pictures that touch the box, taken since a date; optionally clear, optionally ours."""
    parts: list[dict] = [
        {"type": "GeometryFilter", "field_name": "geometry", "config": box_polygon(box)},
        {
            "type": "DateRangeFilter",
            "field_name": "acquired",
            "config": {"gte": f"{since}T00:00:00Z"},
        },
    ]
    if cloud is not None:
        # cloud_cover is a fraction from 0 to 1, not a percentage.
        parts.append({"type": "RangeFilter", "field_name": "cloud_cover", "config": {"lte": cloud}})
    if downloadable:
        parts.append({"type": "PermissionFilter", "config": ["assets:download"]})
    return {"type": "AndFilter", "config": parts}


def by_year(buckets: list[dict]) -> dict[int, tuple[int, int]]:
    """Daily counts -> {year: (pictures, days with at least one picture)}. Days are UTC:
    the morning passes over New Zealand all fall late in one UTC day."""
    years: dict[int, tuple[int, int]] = {}
    for bucket in buckets:
        count = int(bucket.get("count") or 0)
        if count <= 0:
            continue
        year = int(str(bucket["start_time"])[:4])
        pictures, days = years.get(year, (0, 0))
        years[year] = (pictures + count, days + 1)
    return years


def allowed_assets(permissions: list[str] | None) -> set[str]:
    """Asset names out of a search result's permissions, written
    "assets.<name>:download". Planet's pages do not show the form, so anything else is
    ignored and the caller asks for the picture's asset list instead."""
    names = set()
    for permission in permissions or []:
        if permission.startswith("assets.") and permission.endswith(":download"):
            names.add(permission[len("assets.") : -len(":download")])
    return names


def allowed_from_asset_list(assets: dict) -> set[str]:
    """Asset names out of a picture's asset list, where each asset says what is allowed."""
    return {
        name
        for name, asset in assets.items()
        if isinstance(asset, dict) and "download" in (asset.get("_permissions") or [])
    }


def local_hour(acquired: str) -> float:
    """Hour of the day in New Zealand, as a decimal, from a UTC time."""
    when = dt.datetime.fromisoformat(acquired.replace("Z", "+00:00")).astimezone(DISPLAY_ZONE)
    return when.hour + when.minute / 60 + when.second / 3600


def clock(hour: float) -> str:
    minutes = round(hour * 60)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def plan_lines(plan: dict) -> list[str]:
    """What one entry of the account's plans says, as lines to print. The organisation's
    name is left out: for a personal account it is an email address."""
    about = plan.get("plan") or {}
    meta = about.get("meta") or {}
    lines = [f"{about.get('name') or 'unnamed plan'} ({plan.get('state') or 'state not given'})"]
    if plan.get("active_from") and plan.get("active_to"):
        lines.append(f"runs from {plan['active_from'][:10]} to {plan['active_to'][:10]}")
    if not plan.get("quota_enabled"):
        lines.append("download quota: none set")
    elif plan.get("quota_sqkm") is not None:
        lines.append(
            f"download quota: {plan.get('quota_used', 0):,.0f} km2 used of "
            f"{plan['quota_sqkm']:,.0f} km2, {plan.get('quota_interval') or 'interval not given'}"
        )
    if meta.get("item_types"):
        lines.append("kinds of picture in the plan: " + ", ".join(meta["item_types"]))
    if isinstance(meta.get("union_aoi"), int | float):
        # In km2. The plan read on 3 December 2026 gave 511,207,893, which is the whole
        # Earth: its area of access was one polygon from pole to pole.
        area = meta["union_aoi"]
        where = "the whole world" if area > 5e8 else f"about {area:,.0f} km2"
        lines.append(f"area the plan covers: {where}")
    tiles = plan.get("scene_tile_quota") or {}
    if tiles.get("enabled") and tiles.get("limit") is not None:
        lines.append(
            f"map tiles of pictures: {tiles.get('current', 0):,} used of {tiles['limit']:,}"
        )
    return lines


def report_plan(key: str) -> None:
    """Planet's quota page gives /my/products, and /my/subscriptions for a plan that
    is not listed there. The second is what answered on 3 December 2026; its shape is
    not in Planet's pages, so every field is read as something that may be missing."""
    print("Plan and quota")
    try:
        plans = call(PLANS, key)
    except Refused as error:
        print(f"  could not be read ({error}). Check the account page on planet.com.")
        return
    if not isinstance(plans, list) or not plans:
        print("  the key lists no plan. Check the account page on planet.com.")
        return
    for plan in plans:
        if isinstance(plan, dict):
            lines = plan_lines(plan)
            print("  " + lines[0])
            for line in lines[1:]:
                print("    " + line)


def newest(key: str, item_type: str, box, since: str, downloadable: bool) -> str | None:
    """When the newest picture was taken, as Planet writes it (UTC), or None."""
    body = {
        "item_types": [item_type],
        "filter": search_filter(box, since, downloadable=downloadable),
    }
    features = call(f"{DATA}quick-search?_page_size=1&_sort=acquired%20desc", key, body).get(
        "features", []
    )
    return features[0].get("properties", {}).get("acquired") if features else None


def report_item_types(key: str) -> set[str]:
    print("\nKinds of picture the key can see")
    try:
        answer = call(DATA + "item-types/", key)
    except Refused as error:
        if error.code in (401, 403):
            raise
        print(f"  could not be read ({error}).")
        return set()
    ids = {item["id"] for item in answer.get("item_types", []) if "id" in item}
    print("  " + (", ".join(sorted(ids)) or "none"))
    return ids


def report_counts(key: str, item_type: str, box, since: str, cloud: float) -> bool:
    """Print the table of pictures a year. True if the key may download any of them."""
    columns = {
        "all": search_filter(box, since),
        "clear": search_filter(box, since, cloud=cloud),
        "ours": search_filter(box, since, downloadable=True),
        "clear, ours": search_filter(box, since, cloud=cloud, downloadable=True),
    }
    tables = {}
    for name, chosen in columns.items():
        body = {"item_types": [item_type], "interval": "day", "filter": chosen}
        tables[name] = by_year(call(DATA + "stats", key, body).get("buckets", []))
    years = sorted({year for table in tables.values() for year in table})
    if not years:
        print("  no pictures touch the box.")
        return False
    print("  pictures (days with a picture); 'ours' means the key may download them")
    print("  year  " + "".join(f"{name:>16}" for name in columns))
    for year in years:
        cells = []
        for name in columns:
            pictures, days = tables[name].get(year, (0, 0))
            cells.append(f"{f'{pictures} ({days})':>16}")
        print(f"  {year}  " + "".join(cells))
    latest = newest(key, item_type, box, since, downloadable=False)
    if tables["ours"]:
        # A plan may hold back the newest pictures: the gap between these two says so.
        ours = newest(key, item_type, box, since, downloadable=True)
        print(f"  newest picture: {(latest or '?')[:10]}; newest the key may download: ", end="")
        print((ours or "?")[:10])
    else:
        print(f"  newest picture: {(latest or '?')[:10]}")
    return bool(tables["ours"])


def report_sample(key: str, item_type: str, box, since: str, cloud: float, ours: bool) -> None:
    """Print what the newest clear pictures are like and which assets may be downloaded."""
    body = {
        "item_types": [item_type],
        "filter": search_filter(box, since, cloud=cloud, downloadable=ours),
    }
    url = f"{DATA}quick-search?_page_size={PAGE}&_sort=acquired%20desc"
    features = call(url, key, body).get("features", [])
    if not features:
        print("  no clear pictures to look at.")
        return
    properties = [feature.get("properties", {}) for feature in features]
    taken = sorted(p["acquired"] for p in properties if p.get("acquired"))
    whose = "that the key may download" if ours else "(none of which the key may download)"
    print(f"  the newest {len(features)} clear pictures {whose}:")
    if taken:
        hours = sorted(local_hour(t) for t in taken)
        print(f"    taken from {taken[0][:10]} to {taken[-1][:10]}")
        print(
            f"    time of day in New Zealand: {clock(hours[0])} to {clock(hours[-1])}, "
            f"middle {clock(statistics.median(hours))}"
        )
    sizes = [p["gsd"] for p in properties if isinstance(p.get("gsd"), int | float)]
    if sizes:
        print(f"    ground sample distance: middle {statistics.median(sizes):.1f} m")
    instruments = Counter(p.get("instrument") for p in properties if p.get("instrument"))
    if instruments:
        print("    instruments: " + ", ".join(f"{k} ({n})" for k, n in instruments.most_common()))
    if not ours:
        return
    tally: Counter[str] = Counter()
    for feature in features:
        tally.update(allowed_assets(feature.get("_permissions")))
    if tally:
        print("    assets the key may download (pictures out of the sample):")
        for name, count in sorted(tally.items()):
            print(f"      {name}: {count}")
        return
    # The search gave no permissions in the form expected: ask for one picture's assets.
    # The oldest of the sample, because the newest may not have all its assets made yet.
    oldest = min(features, key=lambda f: f.get("properties", {}).get("acquired", ""))
    link = (oldest.get("_links") or {}).get("assets")
    if not link:
        print("    assets the key may download: the search did not say.")
        return
    names = allowed_from_asset_list(call(link, key))
    print(f"    assets the key may download, for picture {oldest.get('id')}:")
    print("      " + (", ".join(sorted(names)) or "none"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--bbox",
        nargs=4,
        type=float,
        default=BOX,
        metavar=("WEST", "SOUTH", "EAST", "NORTH"),
        help="the box to search, in degrees (default: the study box)",
    )
    parser.add_argument("--since", default=SINCE, help=f"first date, UTC (default {SINCE})")
    parser.add_argument(
        "--cloud",
        type=float,
        default=CLOUD,
        help=f"most cloud for a picture to count as clear, 0 to 1 (default {CLOUD})",
    )
    parser.add_argument(
        "--item-types",
        nargs="+",
        default=list(ITEM_TYPES),
        help=f"kinds of picture to count (default {' '.join(ITEM_TYPES)})",
    )
    args = parser.parse_args(argv)
    box = tuple(args.bbox)

    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        print(
            f"{KEY_ENV} is not set. Put it in .env at the top of the repo (git ignores it) "
            "and run with: uv run --env-file .env python scripts/planet_search.py",
            file=sys.stderr,
        )
        return 2

    print(
        f"Box: west {box[0]}, south {box[1]}, east {box[2]}, north {box[3]} "
        f"(about {box_area_km2(box):,.0f} km2). Since {args.since}. "
        f"Clear means cloud cover of {args.cloud:.0%} or less.\n"
    )
    try:
        report_plan(key)
        seen = report_item_types(key)
        for item_type in args.item_types:
            print(f"\n{item_type}")
            if seen and item_type not in seen:
                print("  not among the kinds the key can see.")
                continue
            try:
                ours = report_counts(key, item_type, box, args.since, args.cloud)
                report_sample(key, item_type, box, args.since, args.cloud, ours)
            except Refused as error:
                if error.code in (401, 403):
                    raise
                print(f"  Planet refused the question ({error}).")
    except Refused as error:
        if error.code in (401, 403):
            print(f"\nPlanet refused {KEY_ENV} ({error}). Check the key.", file=sys.stderr)
            return 1
        raise
    except urllib.error.URLError as error:
        print(f"\nCould not reach Planet: {error.reason}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
