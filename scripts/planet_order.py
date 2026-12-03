#!/usr/bin/env python3
"""Order one day's PlanetScope pictures of the bay from Planet, and fetch them.

    uv run --env-file .env python scripts/planet_order.py days
    uv run --env-file .env python scripts/planet_order.py order --day 2026-01-11
    uv run --env-file .env python scripts/planet_order.py order --day 2026-01-11 --place
    uv run --env-file .env python scripts/planet_order.py fetch ORDER_ID

`days` lists the days on which one satellite's clear pictures cover the whole box. It
only searches, so it uses no quota. `order` shows what would be ordered and what it
may cost; nothing is ordered without `--place`. **An order uses download quota**
(docs/boats.md): about the area of each picture inside the box, added up. `fetch`
waits for the order and downloads it to data/planet/raw/ORDER_ID/, which git ignores.

The files as ordered must never be committed: the terms of the plan allow publishing
what is made from them (map tiles, counts) but not handing on the files themselves
(docs/data-sources.md).

The key comes from the environment (PL_API_KEY), as for scripts/planet_search.py, and
is sent only to api.planet.com. Request shapes are from Planet's Orders API pages
(docs.planet.com/develop/apis/orders), read on 3 December 2026. Standard library only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import time
import urllib.request
from collections import defaultdict
from pathlib import Path, PurePosixPath

import planet_search
from planet_search import DATA, DISPLAY_ZONE, KEY_ENV, PLANS, Refused, call

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "planet" / "raw"
ORDERS = planet_search.API + "compute/ops/orders/v2"

# Judgement: the part of the study box where boats are, drawn from the Sentinel-2 count
# (web/public/boats/): the harbour entrance, Urquharts Bay, the Bream Head shore and the
# bay down to Waipu. About 440 km2; the whole study box is 1,430 km2, most of it open sea.
BOX = (174.42, -36.00, 174.64, -35.80)

# The eight-band picture, corrected to reflectance at the surface, with its cloud mask.
# One asset to pay for, and it holds the four ordinary bands as well; the extra blue and
# green bands see furthest into the water.
BUNDLE = "analytic_8b_sr_udm2"
BUNDLE_ASSET = "ortho_analytic_8b_sr"

# Judgement: how far back `days` looks, and what counts as a usable day.
SINCE = "2025-11-01"
MIN_COVER = 0.97
MIN_CLEAR = 90
# Points along each side of the lattice that measures how much of the box a picture covers.
LATTICE = 60

DONE = {"success", "partial", "failed", "cancelled"}


def inside(point: tuple[float, float], ring: list[list[float]]) -> bool:
    """Whether a point is inside a ring, by counting crossings of a line to the east."""
    x, y = point
    within = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1], strict=True):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            within = not within
    return within


def covered(geometry: dict, box: tuple[float, float, float, float]) -> set[int]:
    """Which points of a lattice over the box lie inside a picture's outline. Holes in
    the outline are ignored: a picture's outline has none."""
    polygons = geometry["coordinates"]
    if geometry["type"] == "Polygon":
        polygons = [polygons]
    west, south, east, north = box
    points = set()
    for row in range(LATTICE):
        y = south + (row + 0.5) * (north - south) / LATTICE
        for column in range(LATTICE):
            x = west + (column + 0.5) * (east - west) / LATTICE
            if any(inside((x, y), [p[:2] for p in polygon[0]]) for polygon in polygons):
                points.add(row * LATTICE + column)
    return points


def day_filter(box: tuple[float, float, float, float], day: dt.date) -> dict:
    """Pictures taken on one New Zealand day that touch the box and may be downloaded."""
    start = dt.datetime.combine(day, dt.time(), DISPLAY_ZONE)
    end = start + dt.timedelta(days=1)
    chosen = planet_search.search_filter(box, "1970-01-01", downloadable=True)
    for part in chosen["config"]:
        if part["type"] == "DateRangeFilter":
            part["config"] = {"gte": _utc(start), "lt": _utc(end)}
    return chosen


def _utc(when: dt.datetime) -> str:
    return when.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def search(key: str, chosen: dict) -> list[dict]:
    """Every PlanetScope picture a filter finds, following Planet's pages to the end."""
    body = {"item_types": ["PSScene"], "filter": chosen}
    page = call(
        f"{DATA}quick-search?_page_size={planet_search.PAGE}&_sort=acquired%20asc", key, body
    )
    found = list(page.get("features", []))
    while page.get("features") and (page.get("_links") or {}).get("_next"):
        page = call(page["_links"]["_next"], key)
        found += page.get("features", [])
    return found


def passes(pictures: list[dict], box: tuple[float, float, float, float]) -> list[dict]:
    """Group pictures into passes (one satellite on one New Zealand day) and say how
    much of the box each pass covers, how clear it is and what it may cost."""
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for picture in pictures:
        properties = picture["properties"]
        when = dt.datetime.fromisoformat(properties["acquired"].replace("Z", "+00:00"))
        local = when.astimezone(DISPLAY_ZONE)
        groups[(local.date().isoformat(), str(properties.get("satellite_id")))].append(picture)
    box_km2 = planet_search.box_area_km2(box)
    found = []
    for (day, satellite), group in sorted(groups.items()):
        union: set[int] = set()
        points = 0
        clear = 0.0
        for picture in group:
            mine = covered(picture["geometry"], box)
            union |= mine
            points += len(mine)
            clear += len(mine) * (picture["properties"].get("clear_percent") or 0)
        if not points:
            continue
        first = min(p["properties"]["acquired"] for p in group)
        found.append(
            {
                "day": day,
                "weekday": dt.date.fromisoformat(day).strftime("%a"),
                "satellite": satellite,
                "pictures": group,
                "cover": len(union) / LATTICE**2,
                "clear": clear / points,
                # Where two pictures of a pass overlap, the overlap is counted twice,
                # as an order would be charged if Planet charges for each picture.
                "km2": points / LATTICE**2 * box_km2,
                "time": planet_search.clock(planet_search.local_hour(first)),
            }
        )
    return found


def order_body(name: str, ids: list[str], box: tuple[float, float, float, float]) -> dict:
    """The order: these pictures, cut to the box, as cloud-optimised GeoTIFFs. No
    delivery block, so Planet keeps the files for download with the key."""
    return {
        "name": name,
        "source_type": "scenes",
        "order_type": "full",
        "products": [{"item_ids": ids, "item_type": "PSScene", "product_bundle": BUNDLE}],
        "tools": [
            {"clip": {"aoi": planet_search.box_polygon(box)}},
            {"file_format": {"format": "COG"}},
        ],
    }


def safe_path(folder: Path, name: str) -> Path:
    """Where a result is saved. The name comes from Planet, so it is not trusted to
    stay inside the folder."""
    parts = PurePosixPath(name).parts
    if not parts or PurePosixPath(name).is_absolute() or ".." in parts:
        raise ValueError(f"not a safe file name: {name!r}")
    return folder.joinpath(*parts)


def quota_used(key: str) -> float | None:
    try:
        plans = call(PLANS, key)
    except Refused:
        return None
    used = [p.get("quota_used") for p in plans if isinstance(p, dict)]
    return used[0] if used and isinstance(used[0], int | float) else None


def table(rows: list[dict]) -> None:
    print("day         satellite  pictures  cover  clear    km2   time")
    for row in rows:
        print(
            f"{row['day']} {row['weekday']}  {row['satellite']:>6}  {len(row['pictures']):8d}  "
            f"{row['cover']:5.0%}  {row['clear']:4.0f}%  {row['km2']:5.0f}  {row['time']}"
        )


def do_days(key: str, args) -> int:
    chosen = planet_search.search_filter(tuple(args.bbox), args.since, downloadable=True)
    rows = [
        row
        for row in passes(search(key, chosen), tuple(args.bbox))
        if row["cover"] >= MIN_COVER and row["clear"] >= MIN_CLEAR
    ]
    print(
        f"Passes since {args.since} that cover {MIN_COVER:.0%} of the box or more and are "
        f"{MIN_CLEAR}% clear or more. Times are New Zealand's; km2 is what an order may cost.\n"
    )
    table(rows)
    return 0


def do_order(key: str, args) -> int:
    box = tuple(args.bbox)
    day = dt.date.fromisoformat(args.day)
    rows = passes(search(key, day_filter(box, day)), box)
    if args.satellite:
        rows = [row for row in rows if row["satellite"] == args.satellite]
    if not rows:
        print("No pictures the key may download for that day.", file=sys.stderr)
        return 1
    table(rows)
    row = max(rows, key=lambda r: (r["cover"], r["clear"]))
    ids = [picture["id"] for picture in row["pictures"]]
    missing = [
        picture["id"]
        for picture in row["pictures"]
        if BUNDLE_ASSET not in planet_search.allowed_assets(picture.get("_permissions"))
    ]
    if missing:
        print(f"The key may not download {BUNDLE_ASSET} for: {', '.join(missing)}", file=sys.stderr)
        return 1
    body = order_body(f"bay-{row['day']}-{row['satellite']}", ids, box)
    print(f"\nThe pass by satellite {row['satellite']}: {', '.join(ids)}")
    print(f"Bundle {BUNDLE}, cut to the box. It may use about {row['km2']:,.0f} km2 of quota.")
    if not args.place:
        print("\nNothing ordered. Add --place to order it. The request would be:")
        print(json.dumps(body, indent=1))
        return 0
    before = quota_used(key)
    order = call(ORDERS, key, body)
    record = {"order": order, "request": body, "quota_used_before": before, "cover": row["cover"]}
    folder = RAW / order["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "order.json").write_text(json.dumps(record, indent=1))
    print(f"\nOrdered: {order['id']} ({order.get('state')}). Quota used before: {before} km2.")
    print(
        f"Fetch it with: uv run --env-file .env python scripts/planet_order.py fetch {order['id']}"
    )
    return 0


def do_fetch(key: str, args) -> int:
    url = f"{ORDERS}/{args.order_id}"
    deadline = time.monotonic() + args.wait * 60
    order = call(url, key)
    while order.get("state") not in DONE and time.monotonic() < deadline:
        time.sleep(30)
        order = call(url, key)
    state = order.get("state")
    print(f"Order {args.order_id}: {state}. {order.get('last_message') or ''}")
    if state not in ("success", "partial"):
        for hint in order.get("error_hints") or []:
            print(f"  {hint}")
        return 0 if state not in DONE else 1
    folder = RAW / args.order_id
    saved = {}
    for result in (order.get("_links") or {}).get("results") or []:
        # The folder is already named for the order, so drop that part of the name.
        name = result["name"].removeprefix(f"{args.order_id}/")
        target = safe_path(folder, name)
        saved[result["name"]] = target
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        # The link carries its own short-lived token and leads to a file store, so it
        # is followed without the key.
        partial = target.with_name(target.name + ".part")
        link = urllib.request.urlopen(result["location"], timeout=300)
        with link as response, open(partial, "wb") as out:
            while block := response.read(1 << 20):
                out.write(block)
        partial.replace(target)
        print(f"  {name}  {target.stat().st_size / 1e6:,.1f} MB")
    bad = check(folder, saved)
    print(f"Saved under {folder.relative_to(ROOT)}. Quota used now: {quota_used(key)} km2.")
    return 1 if bad else 0


def check(folder: Path, saved: dict[str, Path]) -> list[str]:
    """Compare what was saved with the sizes and MD5 sums in Planet's manifest."""
    manifest = folder / "manifest.json"
    if not manifest.exists():
        print("  no manifest to check the files against.")
        return []
    bad = []
    for entry in json.loads(manifest.read_text()).get("files", []):
        target = safe_path(folder, entry["path"])
        want = (entry.get("digests") or {}).get("md5")
        if not target.exists():
            bad.append(f"{entry['path']}: missing")
        elif target.stat().st_size != entry.get("size"):
            bad.append(f"{entry['path']}: wrong size")
        elif want and hashlib.md5(target.read_bytes()).hexdigest() != want:
            bad.append(f"{entry['path']}: wrong MD5 sum")
    for line in bad:
        print(f"  {line}")
    if not bad:
        print("  every file matches Planet's manifest.")
    return bad


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--bbox",
        nargs=4,
        type=float,
        default=BOX,
        metavar=("WEST", "SOUTH", "EAST", "NORTH"),
        help="the box to order, in degrees (default: where the boats are)",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    days = commands.add_parser("days", help="list usable days; uses no quota")
    days.add_argument("--since", default=SINCE, help=f"first date, UTC (default {SINCE})")
    order = commands.add_parser("order", help="show an order, and place it with --place")
    order.add_argument("--day", required=True, help="the New Zealand date, as 2026-01-11")
    order.add_argument("--satellite", help="which satellite's pass, if the day has several")
    order.add_argument("--place", action="store_true", help="place the order: uses quota")
    fetch = commands.add_parser("fetch", help="wait for an order and download it")
    fetch.add_argument("order_id")
    fetch.add_argument("--wait", type=float, default=30, help="minutes to wait (default 30)")
    args = parser.parse_args(argv)

    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        print(
            f"{KEY_ENV} is not set. Put it in .env at the top of the repo (git ignores it) "
            "and run with: uv run --env-file .env python scripts/planet_order.py ...",
            file=sys.stderr,
        )
        return 2
    try:
        return {"days": do_days, "order": do_order, "fetch": do_fetch}[args.command](key, args)
    except Refused as error:
        print(f"Planet refused the request ({error}).", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
