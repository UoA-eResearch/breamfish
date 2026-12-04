#!/usr/bin/env python3
"""The monthly job: choose a few days of PlanetScope pictures, order them, count the boats.

    uv run python scripts/planet_monthly.py --root ROOT --dry-run
    uv run python scripts/planet_monthly.py --root ROOT --count
    uv run python scripts/planet_monthly.py --root ROOT --order

It runs on the cluster on the 5th of each month (docs/boats.md, "The monthly job").
ROOT is private: /project/breamfish/planet there, mode 0700; on a development machine
somewhere under data/planet/, which git ignores. It holds

    STOP              a person's stop: while this file exists nothing is ordered
    ledger.jsonl      every order meant, placed, fetched or given up on; only ever added to
    raw/<order>/      Planet's files as ordered. Never published, never committed
    land.tif          the land file (planet_boats.py land)
    boats/<pass>/     one pass's candidates, their small pictures and which squares it saw
    months/<month>/   what a search found and which passes were chosen
    tides/            LINZ's tide tables for Marsden Point, a year a file
    out/boats.json    the count: passes and 1 km squares. No boat's position, no picture
    out/report.md     what the run did

Only the two files under out/ may leave ROOT. The cluster's wrapper publishes those two
and nothing else.

The three ways to run it:

  --dry-run  searches (which is free), chooses, checks every stop and says what it
             would order and what that may cost. It orders nothing, downloads nothing
             and writes nothing: the ledger is as it was.
  --count    asks Planet nothing. It counts what is already in raw/ and writes out/.
  --order    the whole job: search, choose, order and fetch one pass at a time, count,
             write. It works only for the scheduled job (see SCHEDULED_ENV).

The stages. Each leaves a file behind and is not done twice, but for choose, which
costs nothing and is worked out anew each run so that it agrees with the ledger:

  adopt    orders already in raw/ that the ledger does not hold (placed by hand before
           the job, or copied in) are checked against Planet's manifest and entered.
  settle   an earlier order that is not finished is finished first: looked for in
           Planet's list if the ledger has no answer for it, fetched if it is not down.
  search   every picture of the month before last that the key may download.
  choose   passes that cover the box and are clear; weekends and holidays first, then
           low sun or calm, then the stage of the tide with the fewest passes so far;
           as many as fit under the month's limit (choose()).
  order    one pass at a time: the stops, a line in the ledger saying what is meant,
           the order, a line saying what Planet answered, the download, the check
           against Planet's manifest. The next pass waits for all of that.
  count    the land file if there is none, then planet_boats.py's scan for each new
           pass and its judge over all of them, so the check for fixed things sees
           every day.
  write    out/boats.json and out/report.md.

Planet has no way to make a repeated order safe (its Orders pages, read 4 December
2026: no idempotency key). So the ledger is written before the request, and a line
with no answer is settled against Planet's own list of orders before anything else
is ordered.

Standard library only here; the count's own parts (planet_boats.py) need numpy, scipy
and rasterio from the dev group.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import dataclasses
import datetime as dt
import hashlib
import http.client
import io
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import planet_boats
import planet_order
import planet_search
from breamfish import config, tides
from breamfish.sources import linz_tides
from planet_search import DISPLAY_ZONE, Refused

REPO = Path(__file__).resolve().parent.parent

# ---- the limits, in one place -----------------------------------------------------
# Whose decision each one is, and when. Change one only on the owner's word, and write
# the new date beside it.

# The owner, 3 December 2026: the scheduled job may place orders by itself while the
# month's orders stay under this. Planet's plan allows 3,000 km2 a month; the rest is
# kept for orders by hand.
MONTH_KM2 = 2400.0
# The plan the owner approved on 3 December 2026 ("What next for breamfish", C). The
# figure was the assistant's: the boats box has cost 440 to 598 km2 a pass by our
# estimate, so an order over this is not the order that was meant.
ORDER_KM2 = 650.0
# The same plan: while a file of this name is in ROOT, nothing is ordered. Anyone who
# can write there can stop the job with `touch STOP`.
STOP_FILE = "STOP"
# The same plan: nothing is ordered while an earlier order is unreconciled, which here
# means the ledger does not yet say how it ended (Ledger.unsettled).
#
# The owner's yes is for the scheduled job on the cluster and for nothing else. An
# order by hand still needs asking first, with its cost (scripts/planet_order.py). So
# --order works only where the cluster's wrapper has set this.
SCHEDULED_ENV = "BREAMFISH_PLANET_JOB"
SCHEDULED_VALUE = "scheduled"

# ---- judgements made here, not the owner's ----------------------------------------

BOX = planet_order.BOX  # the boats box: the only one the job orders and counts

# Sun glint. The trial holds two kinds of day (docs/boats.md): the sun 28 degrees up,
# no glint on either day; 63 to 68 degrees up, glint on two days of four. Halfway
# between is taken as low enough. Nothing in between has been seen.
LOW_SUN_DEG = 45.0
# Calm: under force 3, where crests begin to break. Untested: no day held has both a
# picture and a reading from Northport's log, which began in late November 2026.
CALM_KN = 7.0
WIND_WINDOW_MIN = 45  # readings this close to the pass are its wind

# The stage of the tide, from LINZ's table for Marsden Point: within this many hours
# of high or low water is "high" or "low"; the rest is "rising" or "falling". It is
# the level's stage. The current's own slack comes later in the harbour, and the
# site's tide model would give it for each place (docs/currents.md); every pass is
# published with its time so that can be worked out afterwards.
TURN_H = 1.0
STAGES = ("low", "rising", "high", "falling")

# A 1 km square is seen on a pass if this share of it is in a picture and clear by
# Planet's own mask, and it is not in water too rough to count (planet_boats.rough).
SEEN_SHARE = 0.5
COVER_LATTICE = 6  # points along each side of a square that the share is taken from

# The land file needs several days, one of them without glint (planet_boats.build_land).
LAND_MIN_DAYS = 3
# The same days as the Sentinel-2 count's (the cluster's boats-map.py): the fixed-date
# public holidays. Easter, Matariki and the Mondays of long weekends count as weekdays.
HOLIDAYS = {(1, 1), (1, 2), (2, 6), (4, 25), (12, 25), (12, 26)}

VOID_AFTER = dt.timedelta(minutes=15)  # an unanswered order this old that Planet does not list
WAIT_MIN = 120.0  # how long to wait for Planet to make an order ready
DOWNLOADS = 4  # files fetched at once: from the cluster each connection is slow
SHEET_SAMPLE = 60

SQUARES = REPO / "web" / "public" / "boats" / "boats.geojson"
USER_AGENT = "breamfish-planet-monthly/1 (+https://github.com/UoA-eResearch/breamfish)"
# What the rules of the count were when a pass was scanned: they change with the file.
RULES = hashlib.sha256(Path(planet_boats.__file__).read_bytes()).hexdigest()[:12]

# Every key out/boats.json may hold. The writer refuses a document with any other, so
# a candidate's position or measurements cannot be published by a slip.
PUBLISHED_KEYS = {
    "schema", "made", "rules", "box", "square_m", "stages", "turn_hours", "seen_share",
    "passes", "squares",
    "t", "day", "weekday", "weekend", "stage", "height_m", "hours_from_high", "range_m",
    "cover", "clear", "sun_deg", "wind_kn", "water_km2", "squares_seen", "rest",
    "under_way", "elsewhere", "dropped",
    "ring", "fixed", "seen",
    # Why a candidate was not counted (planet_boats.judge and finish): counts only.
    # ("fixed" is one of them too.)
    "small", "shore", "ground", "glint", "surf", "rough",
}  # fmt: skip


class Stop(Exception):
    """The job cannot go on with this stage; the message says why."""


# ---- small things -----------------------------------------------------------------


def iso(when: dt.datetime) -> str:
    return when.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def read_json(path: Path):
    """What a file holds, or None if it is not there or not whole."""
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def write_atomic(path: Path, text: str | bytes) -> None:
    """Replace a file in one step, so that a stopped run leaves the old one or the new."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode() if isinstance(text, str) else text
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def digest(path: Path) -> str:
    sums = hashlib.sha256()
    with open(path, "rb") as handle:
        while block := handle.read(1 << 20):
            sums.update(block)
    return sums.hexdigest()[:12]


def month_before_last(today: dt.date) -> str:
    """Pictures may be downloaded about 30 days after they are taken, so on the 5th the
    newest month that is whole is the one before last."""
    year, month = today.year, today.month - 2
    if month < 1:
        year, month = year - 1, month + 12
    return f"{year}-{month:02d}"


def weekend(day: dt.date) -> bool:
    return day.weekday() >= 5 or (day.month, day.day) in HOLIDAYS


def same_box(a, b) -> bool:
    if not a or not b or len(a) != len(b):
        return False
    return all(abs(x - y) < 1e-6 for x, y in zip(a, b, strict=True))


def clip_box(order: dict) -> tuple | None:
    """The box an order's pictures are cut to, from its own request, or None."""
    for tool in order.get("tools") or []:
        ring = (((tool.get("clip") or {}).get("aoi") or {}).get("coordinates") or [None])[0]
        if ring:
            xs, ys = [p[0] for p in ring], [p[1] for p in ring]
            return (min(xs), min(ys), max(xs), max(ys))
    return None


def items_of(order: dict) -> list[str]:
    return [i for product in order.get("products") or [] for i in product.get("item_ids") or []]


def pass_of_name(name: str) -> str | None:
    """bay-2026-01-11-2506 -> 2026-01-11-2506: the names planet_order.py and this job give."""
    return name.removeprefix("bay-") if name.startswith("bay-") else None


# ---- the ledger -------------------------------------------------------------------


class Ledger:
    """ledger.jsonl: a line for everything that happens to an order, in the order it
    happened. Lines are added and never changed. With dry=True nothing is written: the
    lines of this run are kept in memory and gone when it ends.

    The events, and what an order's "state" is after each:

      intent   this job means to place an order, written before the request   meant
      placed   Planet answered with an order id                                placed
      void     Planet refused it, or its list shows it never arrived           void
      fetched  every file is down and matches Planet's manifest                fetched
      ended    Planet says it failed or was cancelled: there are no files      ended
      held     files found in raw/ for an order this job did not place         fetched
      found    Planet lists an order of this month that is not held here       elsewhere

    Everything but void counts towards its month: whether Planet charges for an order
    that failed is not known, so it is counted.
    """

    def __init__(self, path: Path, dry: bool = False):
        self.path, self.dry = path, dry
        self.events: list[dict] = []
        if path.exists():
            for number, line in enumerate(path.read_text().splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    self.events.append(json.loads(line))
                except ValueError:
                    raise Stop(
                        f"{path.name} line {number} is not whole. Nothing is ordered or "
                        "counted until a person has mended it."
                    ) from None

    def add(self, now: dt.datetime, event: str, **fields) -> dict:
        record = {"t": iso(now), "event": event, **fields}
        if not self.dry:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a") as handle:
                handle.write(json.dumps(record) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
        self.events.append(record)
        return record

    def orders(self) -> list[dict]:
        """Every order the ledger holds, with where it stands now."""
        found: dict[str, dict] = {}
        by_id: dict[str, dict] = {}
        for e in self.events:
            kind = e["event"]
            if kind == "intent":
                found[e["ref"]] = {
                    "ref": e["ref"],
                    "id": None,
                    "pass": e["pass"],
                    "name": e["name"],
                    "km2": e["km2"],
                    "items": e["items"],
                    "box": e["box"],
                    "at": e["t"],
                    "state": "meant",
                }
            elif kind == "placed":
                order = found[e["ref"]]
                order.update(id=e["id"], at=e.get("placed_at") or e["t"], state="placed")
                by_id[e["id"]] = order
            elif kind == "void":
                found[e["ref"]]["state"] = "void"
            elif kind in ("held", "found"):
                order = by_id.get(e["id"]) or {"ref": e["id"], "id": e["id"]}
                order.update(
                    {"pass": e.get("pass"), "name": e.get("name", ""), "km2": e["km2"]},
                    items=e.get("items", []),
                    box=e.get("box"),
                    at=e["placed_at"],
                    state="fetched" if kind == "held" else "elsewhere",
                )
                found[order["ref"]] = by_id[e["id"]] = order
            elif kind in ("fetched", "ended") and e["id"] in by_id:
                by_id[e["id"]]["state"] = kind
        return list(found.values())

    def spent(self, month: str) -> float:
        """Our estimate of the km2 ordered in a month (UTC, as YYYY-MM)."""
        return sum(o["km2"] for o in self.orders() if o["state"] != "void" and o["at"][:7] == month)

    def unsettled(self) -> list[dict]:
        """Orders whose end the ledger does not hold: meant with no answer, or placed
        and not yet down and checked. While there is one, nothing more is ordered."""
        return [o for o in self.orders() if o["state"] in ("meant", "placed")]

    def has(self, pass_id: str, box) -> bool:
        """Whether a pass over a box has been ordered already, by anyone, however it ended."""
        return any(
            o["pass"] == pass_id and same_box(o["box"], box) and o["state"] != "void"
            for o in self.orders()
        )


def may_order(ledger: Ledger, km2: float, root: Path, now: dt.datetime) -> str | None:
    """Why an order of km2 may not be placed now, or None if it may.

    It reads the ledger and looks for the STOP file and asks nothing of anyone, so an
    order that cannot be placed is refused before any request is made. The limits are
    at the top of this file.
    """
    if (root / STOP_FILE).exists():
        return f"a {STOP_FILE} file is in {root}"
    if not isinstance(km2, int | float) or not km2 > 0:
        return f"the order's cost is not known ({km2!r})"
    if km2 > ORDER_KM2:
        return f"one order of {km2:,.0f} km2 passes the limit of {ORDER_KM2:,.0f} km2 an order"
    month = iso(now)[:7]
    spent = ledger.spent(month)
    if spent + km2 > MONTH_KM2:
        return (
            f"{month} has {spent:,.0f} km2 ordered already, and {km2:,.0f} km2 more passes "
            f"the limit of {MONTH_KM2:,.0f} km2 a month"
        )
    open_orders = ledger.unsettled()
    if open_orders:
        first = open_orders[0]
        what = "has no answer in the ledger" if first["state"] == "meant" else "is not down yet"
        return f"an earlier order ({first['name']}) {what}"
    return None


# ---- Planet -----------------------------------------------------------------------


class Planet:
    """Everything the job asks of Planet. Tests pass a stand-in with the same methods."""

    def __init__(self, key: str):
        self.key = key

    def search(self, chosen: dict) -> list[dict]:
        return planet_order.search(self.key, chosen)

    def orders(self, since: dt.datetime) -> list[dict]:
        """Every scenes order made since a moment, from Planet's own list. It keeps
        three months of them (its Orders pages, read 4 December 2026)."""
        query = urllib.parse.urlencode({"created_on": f"{iso(since)}/..", "source_type": "scenes"})
        page = planet_search.call(f"{planet_order.ORDERS}?{query}", self.key)
        found = list(page.get("orders") or [])
        while page.get("orders") and (page.get("_links") or {}).get("next"):
            page = planet_search.call(page["_links"]["next"], self.key)
            found += page.get("orders") or []
        return found

    def item(self, item_type: str, item_id: str) -> dict:
        return planet_search.call(
            f"{planet_search.DATA}item-types/{item_type}/items/{item_id}", self.key
        )

    def place(self, body: dict) -> dict:
        """Place an order. This is the one request that uses quota."""
        return planet_search.call(planet_order.ORDERS, self.key, body)

    def order(self, order_id: str) -> dict:
        return planet_search.call(f"{planet_order.ORDERS}/{order_id}", self.key)

    def download(self, url: str, target: Path) -> None:
        """One file of an order. The link carries its own short-lived token and leads
        to a file store, so it is followed without the key."""
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".part")
        with urllib.request.urlopen(url, timeout=300) as response, open(partial, "wb") as out:
            while block := response.read(1 << 20):
                out.write(block)
        partial.replace(target)


def fetch_tide_csv(year: int) -> bytes:
    request = urllib.request.Request(
        config.TIDE_URL.format(year=year), headers={"User-Agent": USER_AGENT}
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


class Tools:
    """The parts that read the pictures. They need numpy and rasterio; tests pass stand-ins."""

    @staticmethod
    def land(folders: list[Path], out: Path) -> dict:
        return planet_boats.build_land(folders, out)

    @staticmethod
    def scan(folder: Path, out: Path, land: Path) -> None:
        planet_boats.scan(folder, out, None, land, None)

    @staticmethod
    def sheet(out: Path) -> None:
        planet_boats.sheet(out, SHEET_SAMPLE, 20260111)

    @staticmethod
    def cover(folder: Path, rings: list) -> list[dict]:
        return square_cover(folder, rings)


@dataclasses.dataclass
class Job:
    root: Path
    month: str
    now: Callable[[], dt.datetime]
    planet: object | None = None
    dry: bool = False
    wind_log: Path | None = None
    squares_path: Path = SQUARES
    tools: object = Tools
    tide_csv: Callable[[int], bytes] = fetch_tide_csv
    sleep: Callable[[float], None] = time.sleep
    wait_min: float = WAIT_MIN
    say: Callable[[str], None] = print
    report: list[str] = dataclasses.field(default_factory=list)
    failed: bool = False
    refused: str | None = None
    _tide_years: dict = dataclasses.field(default_factory=dict)

    def note(self, line: str = "") -> None:
        """A line of the report, said aloud too."""
        self.report.append(line)
        self.say(line)

    # -- the tide ---------------------------------------------------------------

    def tide_year(self, year: int) -> list[dict]:
        if year not in self._tide_years:
            path = self.root / "tides" / f"marsden-point-{year}.csv"
            if path.exists():
                body = path.read_bytes()
            else:
                body = self.tide_csv(year)
                linz_tides.parse_csv(body)  # raises unless it is one of LINZ's tables
                if not self.dry:
                    write_atomic(path, body)
            self._tide_years[year] = linz_tides.parse_csv(body)
        return self._tide_years[year]

    def tide_at(self, when: dt.datetime) -> dict | None:
        """planet_boats.tide_stage for a moment, with its "stage"; None without a table."""
        try:
            years = linz_tides.years_needed(when, when)
            events = sorted((e for y in years for e in self.tide_year(y)), key=lambda e: e["t"])
            tide = planet_boats.tide_stage(tides.label_high_low(events), when)
        except (OSError, ValueError) as error:
            self.say(f"No tide for {iso(when)}: {error}")
            return None
        tide["stage"] = stage_name(tide)
        return tide


def stage_name(tide: dict) -> str:
    if tide["hours_since_turn"] <= TURN_H:
        return tide["last"]["type"]
    if tide["hours_to_turn"] <= TURN_H:
        return tide["next"]["type"]
    return tide["state"]


def wind_at(folder: Path | None, when: dt.datetime) -> float | None:
    """The wind round the harbour at a moment, in knots, or None if nobody wrote it down.

    From the log the cluster keeps of Northport's weather page (northport-YYYY-MM.csv:
    observed_at in UTC, station, wind_kn): the middle one of every station's readings
    within WIND_WINDOW_MIN of the moment. The stations are in the harbour, not over
    the bay, so this says whether the morning was calm and little more.
    """
    if folder is None:
        return None
    window = dt.timedelta(minutes=WIND_WINDOW_MIN)
    months = {(when - window).strftime("%Y-%m"), (when + window).strftime("%Y-%m")}
    values = []
    for month in sorted(months):
        path = folder / f"northport-{month}.csv"
        if not path.exists():
            continue
        with open(path, newline="") as handle:
            for row in csv.DictReader(handle):
                try:
                    seen, knots = parse_time(row["observed_at"]), float(row["wind_kn"])
                except (KeyError, TypeError, ValueError):
                    continue
                if abs(seen - when) <= window:
                    values.append(knots)
    return round(statistics.median(values), 1) if values else None


# ---- passes -----------------------------------------------------------------------


def describe(row: dict) -> dict:
    """One of planet_order.passes()'s rows as the plan keeps it: no outline, only what
    the pass is."""
    properties = [p["properties"] for p in row["pictures"]]
    first = min(parse_time(p["acquired"]) for p in properties)
    suns = [
        p["sun_elevation"] for p in properties if isinstance(p.get("sun_elevation"), int | float)
    ]
    return {
        "id": f"{row['day']}-{row['satellite']}",
        "day": row["day"],
        "weekday": row["weekday"],
        "weekend": weekend(dt.date.fromisoformat(row["day"])),
        "satellite": row["satellite"],
        "t": iso(first),
        "time": row["time"],
        "items": [p["id"] for p in row["pictures"]],
        "cover": round(row["cover"], 3),
        "clear": round(row["clear"], 1),
        "km2": round(row["km2"], 1),
        "sun_deg": round(statistics.fmean(suns), 1) if suns else None,
        "may_download": all(
            planet_order.BUNDLE_ASSET in planet_search.allowed_assets(p.get("_permissions"))
            for p in row["pictures"]
        ),
    }


def glint(sun_deg: float | None, wind_kn: float | None) -> int:
    """0: low sun, or calm by the log. 1: high sun and no reading. 2: high sun and wind."""
    if sun_deg is not None and sun_deg < LOW_SUN_DEG:
        return 0
    if wind_kn is None:
        return 1
    return 0 if wind_kn < CALM_KN else 2


def choose(passes: list[dict], budget_km2: float, fill: dict[str, int]) -> list[str]:
    """Which passes to order, best first, and why not for each of the rest.

    passes are describe()'s, each with "glint", "stage" and "taken" (ordered already).
    Each is given a "why_not": "" for the ones chosen. fill is how many passes each
    stage of the tide holds so far. A pass is usable if it covers the box, is clear,
    may be downloaded, costs no more than one order may, is not likely to be spoiled
    by glint, and is the best pass of its day. Usable passes are taken one at a time:
    weekends and holidays first, then the surer against glint, then the stage of the
    tide with the fewest passes so far (counting those just chosen), then the clearest.
    A pass that does not fit what is left of the month is passed over for one that does.
    """
    fill = dict(fill)
    for p in passes:
        if p["taken"]:
            p["why_not"] = "held or ordered already"
        elif p["cover"] < planet_order.MIN_COVER:
            p["why_not"] = f"covers {p['cover']:.0%} of the box"
        elif p["clear"] < planet_order.MIN_CLEAR:
            p["why_not"] = f"{p['clear']:.0f}% clear"
        elif not p["may_download"]:
            p["why_not"] = "the key may not download its eight-band picture"
        elif p["km2"] > ORDER_KM2:
            p["why_not"] = f"over {ORDER_KM2:,.0f} km2 for one order"
        elif p["glint"] == 2:
            p["why_not"] = f"glint likely: the sun high and {p['wind_kn']} kn of wind"
        else:
            p["why_not"] = ""
    best: dict[str, dict] = {}
    for p in passes:
        if not p["why_not"]:
            known = best.get(p["day"])
            if known is None or (p["cover"], p["clear"]) > (known["cover"], known["clear"]):
                best[p["day"]] = p
    for p in passes:
        if not p["why_not"] and best[p["day"]] is not p:
            p["why_not"] = "another pass that day is better"

    def rank(p: dict):
        return (
            not p["weekend"],
            p["glint"],
            fill.get(p["stage"], 0),
            -p["clear"],
            p["km2"],
            p["id"],
        )

    left = [p for p in passes if not p["why_not"]]
    chosen = []
    while left:
        left.sort(key=rank)
        fits = next((p for p in left if p["km2"] <= budget_km2), None)
        if fits is None:
            break
        left.remove(fits)
        chosen.append(fits["id"])
        budget_km2 -= fits["km2"]
        if fits["stage"]:
            fill[fits["stage"]] = fill.get(fits["stage"], 0) + 1
    for p in left:
        p["why_not"] = "does not fit under the month's limit"
    return chosen


# ---- the stages that ask Planet ---------------------------------------------------


def verify(folder: Path) -> list[str]:
    """What is wrong with an order's files, by Planet's manifest. [] when nothing is."""
    if not (folder / "manifest.json").exists():
        return ["manifest.json: missing"]
    with contextlib.redirect_stdout(io.StringIO()):  # it says each line aloud; the report does
        return planet_order.check(folder, {})


def metadata(folder: Path) -> list[dict]:
    """The pictures of an order as a search gives them, from the files that came with it."""
    return [json.loads(p.read_text()) for p in sorted((folder / "PSScene").glob("*_metadata.json"))]


def adopt(job: Job, ledger: Ledger) -> None:
    """Enter orders whose files are in raw/ and that the ledger does not hold as fetched.

    They were placed by hand before the job (each with the owner's yes) or copied in.
    Each must match Planet's manifest. Its cost is our estimate from its own pictures,
    and it counts in the month it was placed.
    """
    raw = job.root / "raw"
    if not raw.is_dir():
        return
    states = {o["id"]: o["state"] for o in ledger.orders() if o["id"]}
    for folder in sorted(p for p in raw.iterdir() if p.is_dir()):
        record = read_json(folder / "order.json")
        if states.get(folder.name) in ("fetched", "placed", "ended") or not record:
            continue  # a placed order of the job's own is finished by settle(), not here
        order, request = record.get("order") or {}, record.get("request") or {}
        if order.get("id") != folder.name:
            job.note(f"- raw/{folder.name}: order.json is for another order. Left alone.")
            continue
        if bad := verify(folder):
            job.note(f"- raw/{folder.name}: does not match its manifest ({bad[0]}). Left alone.")
            continue
        box = clip_box(request)
        rows = planet_order.passes(metadata(folder), box) if box else []
        if not rows:
            job.note(f"- raw/{folder.name}: no pictures over its box. Left alone.")
            continue
        best = max(rows, key=lambda r: (r["cover"], r["clear"]))
        ledger.add(
            job.now(),
            "held",
            id=folder.name,
            name=order.get("name", ""),
            km2=round(sum(r["km2"] for r in rows), 1),
            placed_at=order.get("created_on") or iso(job.now()),
            box=list(box),
            items=items_of(request),
            **{"pass": f"{best['day']}-{best['satellite']}"},
        )
        job.note(f"- Entered in the ledger: {order.get('name')}, placed {order.get('created_on')}.")


def month_filter(box, month: str) -> dict:
    """Pictures taken in one New Zealand month that touch the box and may be downloaded."""
    first = dt.date.fromisoformat(f"{month}-01")
    after = (first.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    chosen = planet_search.search_filter(box, "1970-01-01", downloadable=True)
    for part in chosen["config"]:
        if part["type"] == "DateRangeFilter":
            part["config"] = {
                "gte": iso(dt.datetime.combine(first, dt.time(), DISPLAY_ZONE)),
                "lt": iso(dt.datetime.combine(after, dt.time(), DISPLAY_ZONE)),
            }
    return chosen


def search_stage(job: Job) -> list[dict]:
    """The month's pictures. Searching is free and orders nothing."""
    path = job.root / "months" / job.month / "search.json"
    kept = read_json(path)
    if kept:
        job.note(f"The search of {job.month} was made on {kept['searched']}: {path.name} is read.")
        return kept["pictures"]
    found = job.planet.search(month_filter(BOX, job.month))
    pictures = [
        {key: p.get(key) for key in ("id", "geometry", "properties", "_permissions")} for p in found
    ]
    if not job.dry:
        record = {"month": job.month, "searched": iso(job.now()), "box": BOX, "pictures": pictures}
        write_atomic(path, json.dumps(record))
    job.note(f"Searched {job.month}: {len(pictures)} pictures touch the box and may be downloaded.")
    return pictures


def choose_stage(job: Job, ledger: Ledger, pictures: list[dict]) -> dict:
    """The plan: every pass of the month, which are chosen, and why not the others.

    It is worked out anew on every run, from the kept search and the ledger as it now
    stands, so it cannot fall behind the ledger: a pass ordered since is "held or
    ordered already", and one whose order never arrived may be chosen again.
    plan.json is the last run's plan, kept for a person to read.
    """
    now = job.now()
    spend_month = iso(now)[:7]
    path = job.root / "months" / job.month / "plan.json"
    passes = [describe(row) for row in planet_order.passes(pictures, BOX)]
    fill = dict.fromkeys(STAGES, 0)
    for held in held_passes(job, ledger):
        tide = job.tide_at(parse_time(held["t"]))
        if tide:
            fill[tide["stage"]] += 1
    for p in passes:
        when = parse_time(p["t"])
        tide = job.tide_at(when)
        p["stage"] = tide["stage"] if tide else None
        p["height_m"] = tide["height_m"] if tide else None
        p["wind_kn"] = wind_at(job.wind_log, when)
        p["glint"] = glint(p["sun_deg"], p["wind_kn"])
        p["taken"] = ledger.has(p["id"], BOX)
    spent = ledger.spent(spend_month)
    chosen = choose(passes, MONTH_KM2 - spent, fill)
    # The same choice with nothing spent, so a month that is already full still shows
    # what the job would do in an ordinary one.
    empty = choose([dict(p) for p in passes], MONTH_KM2, fill)
    plan = {
        "month": job.month,
        "made": iso(now),
        "spend_month": spend_month,
        "spent_km2": round(spent, 1),
        "held_by_stage": fill,
        "passes": passes,
        "chosen": chosen,
        "chosen_in_an_empty_month": empty,
    }
    if not job.dry:
        write_atomic(path, json.dumps(plan, indent=1))
    say_plan(job, plan)
    return plan


def say_plan(job: Job, plan: dict) -> None:
    passes = {p["id"]: p for p in plan["passes"]}
    words = {0: "low sun or calm", 1: "not known", 2: "likely"}
    job.note()
    job.note(f"### Passes of {plan['month']}")
    job.note()
    job.note(
        f"{plan['spend_month']} has {plan['spent_km2']:,.0f} km2 ordered already, by our "
        f"estimate, of the {MONTH_KM2:,.0f} km2 the job may order in a month. Passes held "
        "so far by stage of the tide: "
        + ", ".join(f"{stage} {count}" for stage, count in plan["held_by_stage"].items())
        + "."
    )
    job.note()
    job.note("| Day | Time | Cover | Clear | km2 | Sun | Wind | Glint | Tide | |")
    job.note("|---|---|---|---|---|---|---|---|---|---|")
    order = plan["chosen"] + [p["id"] for p in plan["passes"] if p["id"] not in plan["chosen"]]
    for pass_id in order:
        p = passes[pass_id]
        sun = "?" if p["sun_deg"] is None else f"{p['sun_deg']:.0f}°"
        wind = "none logged" if p["wind_kn"] is None else f"{p['wind_kn']} kn"
        tide = "?" if not p["stage"] else f"{p['stage']}, {p['height_m']} m"
        said = "**chosen**" if pass_id in plan["chosen"] else p["why_not"]
        day = f"{p['weekday']} {p['day']}" + (" (weekend or holiday)" if p["weekend"] else "")
        job.note(
            f"| {day} | {p['time']} | {p['cover']:.0%} | {p['clear']:.0f}% | {p['km2']:,.0f} | "
            f"{sun} | {wind} | {words[p['glint']]} | {tide} | {said} |"
        )
    cost = sum(passes[i]["km2"] for i in plan["chosen"])
    job.note()
    count = len(plan["chosen"])
    job.note(
        f"Chosen: {count} {'pass' if count == 1 else 'passes'}, {cost:,.0f} km2 by our estimate."
    )
    if plan["chosen_in_an_empty_month"] != plan["chosen"]:
        empty = plan["chosen_in_an_empty_month"]
        cost = sum(passes[i]["km2"] for i in empty)
        days = ", ".join(passes[i]["day"] for i in empty) or "none"
        job.note(
            f"In a month with nothing ordered yet the choice would be {days}: {cost:,.0f} km2."
        )


def estimate(job: Job, order: dict) -> float:
    """Our estimate of what an order found in Planet's list cost, from its pictures'
    outlines: the area of each inside the order's box, added up, as for our own."""
    box = clip_box(order)
    total = 0.0
    for product in order.get("products") or []:
        for item_id in product.get("item_ids") or []:
            outline = job.planet.item(product.get("item_type", "PSScene"), item_id)["geometry"]
            rings = outline["coordinates"]
            rings = [rings] if outline["type"] == "Polygon" else rings
            xs = [p[0] for polygon in rings for p in polygon[0]]
            ys = [p[1] for polygon in rings for p in polygon[0]]
            use = box or (min(xs), min(ys), max(xs), max(ys))
            share = len(planet_order.covered(outline, use)) / planet_order.LATTICE**2
            total += share * planet_search.box_area_km2(use)
    return round(total, 1)


def reconcile(job: Job, ledger: Ledger) -> None:
    """Set the ledger against Planet's own list of orders.

    An order the ledger meant to place and has no answer for is looked for by its
    name and pictures: found, it is entered as placed; not found after VOID_AFTER, it
    never arrived. An order of this month that Planet lists and the ledger does not
    hold was placed by someone else with the same key: it is entered with our
    estimate of its cost, because it used the same month's quota.
    """
    now = job.now()
    month_start = now.astimezone(dt.UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    bare = [o for o in ledger.orders() if o["state"] == "meant"]
    since = min([month_start] + [parse_time(o["at"]) - dt.timedelta(days=1) for o in bare])
    listed = job.planet.orders(since)
    known = {o["id"] for o in ledger.orders() if o["id"]}
    for meant in bare:
        match = next(
            (
                p
                for p in listed
                if p["id"] not in known
                and p.get("name") == meant["name"]
                and set(items_of(p)) == set(meant["items"])
                and parse_time(p["created_on"]) >= parse_time(meant["at"]) - dt.timedelta(minutes=2)
            ),
            None,
        )
        if match:
            ledger.add(
                now, "placed", ref=meant["ref"], id=match["id"], placed_at=match["created_on"]
            )
            known.add(match["id"])
            job.note(f"- {meant['name']} had no answer in the ledger; Planet lists it. Entered.")
        elif now - parse_time(meant["at"]) >= VOID_AFTER:
            ledger.add(now, "void", ref=meant["ref"], why="Planet's list holds no such order")
            job.note(f"- {meant['name']} had no answer in the ledger; Planet has no such order.")
    for order in listed:
        if order["id"] in known or parse_time(order["created_on"]) < month_start:
            continue
        name = order.get("name", "")
        ledger.add(
            now,
            "found",
            id=order["id"],
            name=name,
            km2=estimate(job, order),
            placed_at=order["created_on"],
            box=list(clip_box(order) or []) or None,
            items=items_of(order),
            **{"pass": pass_of_name(name)},
        )
        job.note(f"- Planet lists an order this ledger did not hold: {name}. Counted in the month.")


def fetch(job: Job, ledger: Ledger, order: dict) -> str:
    """Wait for an order, download it and check it: "fetched", "ended" or "waiting"."""
    folder = job.root / "raw" / order["id"]
    deadline = time.monotonic() + job.wait_min * 60
    remote = job.planet.order(order["id"])
    while remote.get("state") not in planet_order.DONE and time.monotonic() < deadline:
        job.sleep(30)
        remote = job.planet.order(order["id"])
    state = remote.get("state")
    if state in ("failed", "cancelled"):
        ledger.add(job.now(), "ended", id=order["id"], state=state)
        job.note(f"- {order['name']}: Planet says it {state}. No files; counted all the same.")
        job.failed = True
        return "ended"
    if state not in ("success", "partial"):
        job.note(f"- {order['name']}: not ready after {job.wait_min:.0f} minutes ({state}).")
        job.failed = True
        return "waiting"
    wanted = []
    for result in (remote.get("_links") or {}).get("results") or []:
        # The folder is already named for the order, so drop that part of the name.
        target = planet_order.safe_path(folder, result["name"].removeprefix(f"{order['id']}/"))
        if not target.exists():
            wanted.append((result["location"], target))
    with ThreadPoolExecutor(DOWNLOADS) as pool:
        list(pool.map(lambda pair: job.planet.download(*pair), wanted))
    bad = verify(folder)
    if bad:
        # A file of the wrong size or sum is taken away, so that the next run fetches it again.
        for line in bad:
            name = line.rsplit(":", 1)[0]
            if not line.endswith("missing"):
                planet_order.safe_path(folder, name).unlink(missing_ok=True)
        job.note(f"- {order['name']}: {len(bad)} files do not match Planet's manifest.")
        job.failed = True
        return "waiting"
    files = [p for p in folder.rglob("*") if p.is_file()]
    ledger.add(
        job.now(),
        "fetched",
        id=order["id"],
        files=len(files),
        bytes=sum(p.stat().st_size for p in files),
    )
    job.note(f"- {order['name']}: {len(files)} files down, and they match Planet's manifest.")
    return "fetched"


def settle_stage(job: Job, ledger: Ledger) -> None:
    """Finish earlier orders: they are paid for, whatever stops a new one.

    An order with no answer in the ledger is looked for in Planet's list; one that was
    placed and is not down is fetched. It comes before the passes are chosen, so that
    a pass whose order never arrived can be chosen again in the same run.
    """
    if not ledger.unsettled():
        return
    job.note("### Earlier orders")
    job.note()
    if job.dry:
        for o in ledger.unsettled():
            job.note(f"- {o['name']} is unfinished ({o['state']}). A real run would settle it.")
    else:
        if any(o["state"] == "meant" for o in ledger.unsettled()):
            reconcile(job, ledger)
        for o in [o for o in ledger.unsettled() if o["state"] == "placed"]:
            fetch(job, ledger, o)
    job.note()


def order_stage(job: Job, ledger: Ledger, plan: dict) -> None:
    """Place and fetch the chosen passes, one at a time.

    In a dry run it says what it would do. It still reads Planet's list of orders, which
    costs nothing, so that what it says is what a real run would find.
    """
    passes = {p["id"]: p for p in plan["passes"]}
    todo = [passes[i] for i in plan["chosen"] if not ledger.has(i, BOX)]
    job.note()
    job.note("### Orders")
    job.note()
    if not todo:
        job.note("Nothing to order.")
        return
    # The stops that need only the ledger come before anything is asked of Planet.
    refusal = may_order(ledger, todo[0]["km2"], job.root, job.now())
    if refusal is None:
        try:
            reconcile(job, ledger)
        except (Refused, OSError) as error:
            refusal = f"Planet's list of orders could not be read ({error})"
    for p in todo:
        refusal = refusal or may_order(ledger, p["km2"], job.root, job.now())
        if refusal:
            job.refused = refusal
            job.note(f"**Nothing ordered: {refusal}.**")
            return
        name = f"bay-{p['id']}"
        body = planet_order.order_body(name, p["items"], BOX)
        ref = uuid.uuid4().hex
        # Written before the request: if this run dies now, the next one knows to look.
        ledger.add(
            job.now(), "intent", ref=ref, name=name, km2=p["km2"], box=list(BOX), items=p["items"],
            **{"pass": p["id"]},
        )  # fmt: skip
        if job.dry:
            job.note(
                f"- Would order {name}: {len(p['items'])} pictures, about {p['km2']:,.0f} km2."
            )
            ledger.add(job.now(), "placed", ref=ref, id=f"dry-{ref}")
            ledger.add(job.now(), "fetched", id=f"dry-{ref}")
            continue
        try:
            answer = job.planet.place(body)
            if not isinstance(answer, dict) or not answer.get("id"):
                raise Stop(f"Planet's answer to {name} had no order id; the ledger has no answer")
        except Refused as error:
            if not 400 <= error.code < 500:
                # A fault at Planet's end says nothing of whether the order was made.
                # The line stays without an answer, and the next run looks in Planet's list.
                raise Stop(
                    f"Planet answered {name} with a fault ({error}); the ledger has no answer"
                ) from None
            # Planet answered, and the answer was no: there is no order.
            ledger.add(job.now(), "void", ref=ref, why=f"Planet refused it ({error})")
            job.failed = True
            job.note(f"- {name}: Planet refused the order ({error}). Nothing more is ordered.")
            return
        ledger.add(job.now(), "placed", ref=ref, id=answer["id"], state=answer.get("state"))
        folder = job.root / "raw" / answer["id"]
        record = {"order": answer, "request": body, "km2": p["km2"], "pass": p["id"]}
        write_atomic(folder / "order.json", json.dumps(record, indent=1))
        job.note(f"- Ordered {name}: about {p['km2']:,.0f} km2.")
        order = next(o for o in ledger.orders() if o["id"] == answer["id"])
        if fetch(job, ledger, order) != "fetched":
            job.note("Nothing more is ordered until that one is settled.")
            return
    month = iso(job.now())[:7]
    job.note()
    job.note(f"{month} now has {ledger.spent(month):,.0f} km2 ordered, by our estimate.")


# ---- the count --------------------------------------------------------------------


def held_passes(job: Job, ledger: Ledger) -> list[dict]:
    """The passes over the boats box whose files are down and checked: what is counted."""
    found = []
    for order in ledger.orders():
        folder = job.root / "raw" / str(order["id"])
        if order["state"] != "fetched" or not same_box(order["box"], BOX) or not folder.is_dir():
            continue
        rows = planet_order.passes(metadata(folder), BOX)
        if not rows:
            continue
        best = max(rows, key=lambda r: (r["cover"], r["clear"]))
        found.append(describe(best) | {"order": order["id"], "folder": folder / "PSScene"})
    return sorted(found, key=lambda p: p["t"])


def load_squares(path: Path) -> dict:
    """The Sentinel-2 layer's 1 km squares whose middle is in the boats box."""
    body = path.read_bytes()
    squares = []
    for feature in json.loads(body)["features"]:
        ring = [[round(x, 6), round(y, 6)] for x, y in feature["geometry"]["coordinates"][0][:4]]
        cx, cy = sum(p[0] for p in ring) / 4, sum(p[1] for p in ring) / 4
        if BOX[0] <= cx <= BOX[2] and BOX[1] <= cy <= BOX[3]:
            squares.append({"ring": ring, "fixed": bool(feature["properties"].get("fixed"))})
    return {"version": hashlib.sha256(body).hexdigest()[:12], "squares": squares}


def square_cover(folder: Path, rings: list) -> list[dict]:
    """For each square, the share of it that a pass's pictures show clear, and its
    middle on the pictures' own grid (for planet_boats.rough).

    Clear is Planet's own word (the first band of each picture's mask). The share is
    taken at COVER_LATTICE points a side, in any of the pass's pictures.
    """
    import numpy as np
    import rasterio
    from rasterio.warp import transform

    steps = [(i + 0.5) / COVER_LATTICE for i in range(COVER_LATTICE)]
    lons, lats = [], []
    for a, b, c, d in rings:
        for u in steps:
            for v in steps:
                lons.append(
                    (1 - u) * (1 - v) * a[0]
                    + u * (1 - v) * b[0]
                    + u * v * c[0]
                    + (1 - u) * v * d[0]
                )
                lats.append(
                    (1 - u) * (1 - v) * a[1]
                    + u * (1 - v) * b[1]
                    + u * v * c[1]
                    + (1 - u) * v * d[1]
                )
    clear = np.zeros(len(lons), bool)
    xs = ys = crs = None
    for path in sorted(folder.glob("*_3B_udm2_clip_file_format.tif")):
        with rasterio.open(path) as src:
            if crs is None:
                crs = src.crs
                xs, ys = (np.array(v) for v in transform("EPSG:4326", crs, lons, lats))
            elif src.crs != crs:
                raise Stop(f"{path.name} is on another projection")
            band = src.read(1)
            back = ~src.transform
            cols = np.floor(back.a * xs + back.b * ys + back.c).astype(int)
            rows = np.floor(back.d * xs + back.e * ys + back.f).astype(int)
            inside = (rows >= 0) & (rows < band.shape[0]) & (cols >= 0) & (cols < band.shape[1])
            clear[inside] |= band[rows[inside], cols[inside]] == 1
    if crs is None:
        raise Stop(f"no cloud masks in {folder}")
    per = COVER_LATTICE**2
    return [
        {
            "share": round(float(clear[i * per : (i + 1) * per].mean()), 3),
            "x": round(float(xs[i * per : (i + 1) * per].mean()), 1),
            "y": round(float(ys[i * per : (i + 1) * per].mean()), 1),
        }
        for i in range(len(rings))
    ]


def count_stage(job: Job, ledger: Ledger) -> list[dict]:
    """The land file, a scan of each pass not yet scanned, and one judge over them all."""
    held = held_passes(job, ledger)
    job.note()
    job.note("### The count")
    job.note()
    if not held:
        job.note("No pass of the boats box is held, so there is nothing to count.")
        return []
    land = job.root / "land.tif"
    if not land.exists():
        if len(held) < LAND_MIN_DAYS:
            raise Stop(
                f"the land file needs {LAND_MIN_DAYS} days of the box and {len(held)} are held"
            )
        about = job.tools.land([p["folder"] for p in held], land)
        record = {"made": iso(job.now()), "passes": [p["id"] for p in held], "about": about}
        write_atomic(job.root / "land.json", json.dumps(record, indent=1))
        job.note(f"- Made the land file from {len(held)} passes.")
    land_version = digest(land)
    squares = load_squares(job.squares_path)
    rings = [s["ring"] for s in squares["squares"]]
    for p in held:
        out = job.root / "boats" / p["id"]
        stamp = read_json(out / "pass.json") or {}
        if stamp.get("land") != land_version or stamp.get("rules") != RULES:
            job.tools.scan(p["folder"], out, land)
            try:
                job.tools.sheet(out)  # for a person's check; it stays in ROOT
            except Exception as error:  # the sheet is a convenience, not the count
                job.say(f"No sheet for {p['id']}: {error}")
            stamp = {
                "order": p["order"],
                "land": land_version,
                "rules": RULES,
                "scanned": iso(job.now()),
            }
            write_atomic(out / "pass.json", json.dumps(stamp))
            job.note(f"- Scanned {p['id']}.")
        cover = read_json(out / "cover.json") or {}
        if cover.get("squares") != squares["version"]:
            rows = job.tools.cover(p["folder"], rings)
            write_atomic(
                out / "cover.json", json.dumps({"squares": squares["version"], "cover": rows})
            )
    # Judged together, so the check for fixed things sees every day. Only when the days
    # or the rules have changed.
    want = {"rules": RULES, "land": land_version, "passes": [p["id"] for p in held]}
    stamp_path = job.root / "boats" / "judged.json"
    if read_json(stamp_path) != want:
        folders = [job.root / "boats" / p["id"] for p in held]
        for folder in folders:
            record = json.loads((folder / "candidates.json").read_text())
            planet_boats.finish(record["candidates"], planet_boats.other_grounds(folder, folders))
            write_atomic(folder / "candidates.json", json.dumps(record, indent=1))
        write_atomic(stamp_path, json.dumps(want))
        job.note(f"- Judged {len(held)} passes together.")
    return held


def build_document(passes: list[dict], squares: list[dict], made: dt.datetime) -> dict:
    """out/boats.json from the passes' candidates. Nothing finer than a square goes in.

    passes are held_passes()'s, each with "tide" (Job.tide_at), "wind_kn", "record"
    (the pass's candidates.json) and "squares" (its cover.json rows). A boat is put in
    the square it lies in if the pass saw that square (SEEN_SHARE, and not rough);
    otherwise it is counted for the pass only, as "elsewhere".
    """
    stages = list(STAGES)
    tally = [
        {"seen": [0] * len(stages), "rest": [0] * len(stages), "under_way": [0] * len(stages)}
        for _ in squares
    ]
    reach = [
        (
            min(p[0] for p in s["ring"]),
            min(p[1] for p in s["ring"]),
            max(p[0] for p in s["ring"]),
            max(p[1] for p in s["ring"]),
        )
        for s in squares
    ]
    closed = [s["ring"] + s["ring"][:1] for s in squares]
    out_passes = []
    for p in passes:
        stage = stages.index(p["tide"]["stage"])
        candidates = p["record"]["candidates"]
        glints = [
            (c["x"], c["y"])
            for c in candidates
            if c["why_not"] in ("ground", "glint") and c["shore_m"] >= planet_boats.ROUGH_SHORE_M
        ]
        rough = planet_boats.rough([(s["x"], s["y"]) for s in p["squares"]], glints)
        seen = [
            s["share"] >= SEEN_SHARE and not is_rough
            for s, is_rough in zip(p["squares"], rough, strict=True)
        ]
        for i, was_seen in enumerate(seen):
            tally[i]["seen"][stage] += was_seen
        counts = {"rest": 0, "under_way": 0}
        elsewhere = {"rest": 0, "under_way": 0}
        dropped: dict[str, int] = {}
        for c in candidates:
            if not c["boat"]:
                dropped[c["why_not"]] = dropped.get(c["why_not"], 0) + 1
                continue
            state = "rest" if c["state"] == "rest" else "under_way"
            counts[state] += 1
            home = next(
                (
                    i
                    for i, (west, south, east, north) in enumerate(reach)
                    if west <= c["lon"] <= east
                    and south <= c["lat"] <= north
                    and planet_boats.in_ring(c["lon"], c["lat"], closed[i])
                ),
                None,
            )
            if home is not None and seen[home]:
                tally[home][state][stage] += 1
            else:
                elsewhere[state] += 1
        when = parse_time(p["t"])
        out_passes.append(
            {
                "t": when.strftime("%Y-%m-%dT%H:%MZ"),
                "day": p["day"],
                "weekday": p["weekday"],
                "weekend": p["weekend"],
                "stage": p["tide"]["stage"],
                "height_m": p["tide"]["height_m"],
                "hours_from_high": p["tide"]["hours_from_high"],
                "range_m": p["tide"]["range_m"],
                "cover": p["cover"],
                "clear": p["clear"],
                "sun_deg": p["sun_deg"],
                "wind_kn": p["wind_kn"],
                "water_km2": round(sum(s["open_water_km2"] for s in p["record"]["scenes"]), 1),
                "squares_seen": sum(seen),
                "rest": counts["rest"],
                "under_way": counts["under_way"],
                "elsewhere": elsewhere,
                "dropped": dict(sorted(dropped.items())),
            }
        )
    return {
        "schema": 1,
        "made": iso(made),
        "rules": RULES,
        "box": list(BOX),
        "square_m": 1000,
        "stages": stages,
        "turn_hours": TURN_H,
        "seen_share": SEEN_SHARE,
        "passes": out_passes,
        "squares": [
            {"ring": s["ring"], "fixed": s["fixed"]} | t
            for s, t in zip(squares, tally, strict=True)
            if sum(t["seen"])
        ],
    }


def keys_of(value) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys_of(v)}
    if isinstance(value, list):
        return {k for v in value for k in keys_of(v)}
    return set()


def write_stage(job: Job, held: list[dict]) -> None:
    """out/boats.json and out/report.md. A document that cannot be made whole is not
    written: the last good one stays."""
    if not held:
        return
    squares = load_squares(job.squares_path)
    passes = []
    for p in held:
        out = job.root / "boats" / p["id"]
        when = parse_time(p["t"])
        tide = job.tide_at(when)
        if tide is None:
            raise Stop(f"no tide table for {p['day']}: out/boats.json is left as it was")
        cover = read_json(out / "cover.json") or {}
        if cover.get("squares") != squares["version"]:
            raise Stop(f"{p['id']} has not been set against the squares")
        passes.append(
            p
            | {
                "tide": tide,
                "wind_kn": wind_at(job.wind_log, when),
                "record": json.loads((out / "candidates.json").read_text()),
                "squares": cover["cover"],
            }
        )
    document = build_document(passes, squares["squares"], job.now())
    extra = keys_of(document) - PUBLISHED_KEYS
    if extra:
        raise Stop(f"out/boats.json would hold what it must not: {sorted(extra)}")
    # Written by every run, changed or not: its "made" is how the site knows the job
    # still runs.
    write_atomic(
        job.root / "out" / "boats.json", json.dumps(document, separators=(",", ":")) + "\n"
    )
    job.note()
    job.note("| Pass | Tide at Marsden Point | Clear | Squares seen | At rest | Under way |")
    job.note("|---|---|---|---|---|---|")
    for p in document["passes"]:
        day = f"{p['weekday']} {p['day']}" + (", weekend or holiday" if p["weekend"] else "")
        job.note(
            f"| {day} | {p['stage']}, {p['height_m']} m | {p['clear']:.0f}% | "
            f"{p['squares_seen']} | {p['rest']} | {p['under_way']} |"
        )
    job.note()
    rest, under = (sum(p[key] for p in document["passes"]) for key in ("rest", "under_way"))
    job.note(
        f"{len(document['passes'])} passes, {len(document['squares'])} squares, {rest} boats at "
        f"rest and {under} under way. Where boats were, not where fish are."
    )


# ---- the run ----------------------------------------------------------------------


def run(job: Job, mode: str) -> int:
    """One run. 0 if all went well, 1 if something failed, 3 if an order was refused."""
    local = job.now().astimezone(DISPLAY_ZONE)
    job.note(f"# The monthly PlanetScope boat count: {local:%-d %B %Y, %H:%M} New Zealand time")
    job.note()
    kind = {
        "dry-run": "A dry run: nothing is ordered, downloaded or written.",
        "count": "A count of what is held: Planet is asked nothing.",
        "order": "The whole job.",
    }[mode]
    job.note(f"{kind} Pictures of {job.month}. Rules of the count: {RULES}.")
    job.note()

    def planet_part(ledger: Ledger) -> None:
        settle_stage(job, ledger)
        order_stage(job, ledger, choose_stage(job, ledger, search_stage(job)))

    def count_part(ledger: Ledger) -> None:
        write_stage(job, count_stage(job, ledger))

    parts = {"dry-run": [planet_part], "count": [count_part], "order": [planet_part, count_part]}
    try:
        ledger = Ledger(job.root / "ledger.jsonl", dry=job.dry)
        adopt(job, ledger)
    except Stop as stop:
        job.failed = True
        job.note(f"**Stopped: {stop}.**")
        parts = {mode: []}
    # A fault in one part does not stop the other: what is held is still counted when
    # Planet cannot be reached.
    for part in parts[mode]:
        try:
            part(ledger)
        except Stop as stop:
            said = str(stop)
        except Refused as error:
            said = f"Planet refused a request ({error})"
        except (OSError, ValueError, KeyError, http.client.HTTPException) as error:
            said = f"{type(error).__name__}: {error}"
        else:
            continue
        job.failed = True
        job.note()
        job.note(f"**Stopped: {said}.**")
    if not job.dry:
        write_atomic(job.root / "out" / "report.md", "\n".join(job.report) + "\n")
    return 1 if job.failed else 3 if job.refused and mode == "order" else 0


def read_key(path: Path | None) -> str:
    """The key, from a file of KEY=VALUE lines if one is given, else from the environment.
    A file keeps it out of the command line and the shell's own tracing."""
    if path is not None:
        try:
            lines = path.read_text().splitlines()
        except OSError:
            return ""
        for line in lines:
            name, _, value = line.strip().partition("=")
            if name == planet_search.KEY_ENV:
                return value.strip().strip("\"'")
        return ""
    return os.environ.get(planet_search.KEY_ENV, "").strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, required=True, help="the private directory")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="say what would be ordered")
    mode.add_argument("--count", action="store_true", help="count what is held; ask nothing")
    mode.add_argument("--order", action="store_true", help="the scheduled job: uses quota")
    parser.add_argument("--month", help="the month of pictures, as 2026-10 (default: before last)")
    parser.add_argument(
        "--key-file", type=Path, help=f"a file with a {planet_search.KEY_ENV}= line"
    )
    parser.add_argument("--wind-log", type=Path, help="the folder of northport-YYYY-MM.csv")
    parser.add_argument("--wait", type=float, default=WAIT_MIN, help="minutes to wait for an order")
    args = parser.parse_args(argv)
    chosen = "dry-run" if args.dry_run else "count" if args.count else "order"

    if chosen == "order" and os.environ.get(SCHEDULED_ENV) != SCHEDULED_VALUE:
        print(
            "--order is for the scheduled job on the cluster: the owner's yes of 3 December "
            f"2026 covers that job and nothing run by hand. Its wrapper sets {SCHEDULED_ENV}. "
            "To see what would be ordered, use --dry-run; to order one day by hand, ask the "
            "owner first with the cost and use scripts/planet_order.py.",
            file=sys.stderr,
        )
        return 2
    planet = None
    if chosen != "count":
        key = read_key(args.key_file)
        if not key:
            print(
                f"{planet_search.KEY_ENV} is not set, and no --key-file holds it.", file=sys.stderr
            )
            return 2
        planet = Planet(key)

    def now() -> dt.datetime:
        return dt.datetime.now(dt.UTC)

    month = args.month or month_before_last(now().astimezone(DISPLAY_ZONE).date())
    dt.date.fromisoformat(f"{month}-01")  # raises unless it is a month
    job = Job(
        root=args.root,
        month=month,
        now=now,
        planet=planet,
        dry=chosen == "dry-run",
        wind_log=args.wind_log,
        wait_min=args.wait,
    )
    return run(job, chosen)


if __name__ == "__main__":
    sys.exit(main())
