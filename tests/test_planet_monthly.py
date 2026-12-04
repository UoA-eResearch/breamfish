"""The monthly PlanetScope job (scripts/planet_monthly.py), with stand-ins for Planet
and for the parts that read pictures. Nothing here asks Planet anything or reads a
picture: an order in these tests is a line in a list.
"""

import datetime as dt
import hashlib
import json
from pathlib import Path

import pytest

import planet_boats
import planet_monthly as pm
import planet_order
from breamfish import config

BOX = pm.BOX
MONTH = "2026-10"
# 03:30 on 5 December 2026 in New Zealand: when the scheduled job runs.
START = dt.datetime(2026, 12, 4, 14, 30, tzinfo=dt.UTC)
MAY_DOWNLOAD = [f"assets.{planet_order.BUNDLE_ASSET}:download"]


class Clock:
    """Each look at the time is a second after the last."""

    def __init__(self, start: dt.datetime = START):
        self.t = start

    def __call__(self) -> dt.datetime:
        self.t += dt.timedelta(seconds=1)
        return self.t


def tide_table(year: int) -> bytes:
    """A made-up table in LINZ's form: October and November 2026, a tide every 6 h 12 min."""
    if year != 2026:
        raise OSError(f"no table for {year} in these tests")
    when = dt.datetime(2026, 9, 30, 11, 40, tzinfo=dt.UTC)  # 00:40 on 1 October there
    days: dict[dt.date, list[str]] = {}
    high = True
    while when < dt.datetime(2026, 11, 20, tzinfo=dt.UTC):
        local = when.astimezone(config.NZ)
        days.setdefault(local.date(), []).append(f"{local:%H:%M},{2.5 if high else 0.6}")
        when += dt.timedelta(hours=6, minutes=12)
        high = not high
    lines = [
        "﻿079,Marsden Point,35°50'S,174°30'E",
        "Based on constituent set with reference date:,01-Jan-2016",
        "Local Std or Daylight Time,Tidal heights in metres.",
    ]
    for day, pairs in days.items():
        pairs = pairs + [","] * (4 - len(pairs))
        lines.append(f"{day.day},{day:%a}"[:-1] + f",{day.month},{day.year}," + ",".join(pairs))
    return ("\r\n".join(lines) + "\r\n").encode()


def ring_of(box) -> list:
    west, south, east, north = box
    return [[west, south], [east, south], [east, north], [west, north], [west, south]]


def picture(scene: str, acquired: str, *, clear=98, sun=40.0, satellite="2506", box=None) -> dict:
    """One picture as a search gives it. By default it covers the whole boats box."""
    wide = (BOX[0] - 0.05, BOX[1] - 0.05, BOX[2] + 0.05, BOX[3] + 0.05)
    return {
        "id": scene,
        "geometry": {"type": "Polygon", "coordinates": [ring_of(box or wide)]},
        "properties": {
            "acquired": acquired,
            "satellite_id": satellite,
            "clear_percent": clear,
            "sun_elevation": sun,
        },
        "_permissions": MAY_DOWNLOAD,
    }


def october() -> list[dict]:
    """Six passes of October 2026, three of them usable. Times are 11 in the morning there."""
    west_half = (BOX[0] - 0.05, BOX[1] - 0.05, (BOX[0] + BOX[2]) / 2, BOX[3] + 0.05)
    return [
        picture("sat03", "2026-10-02T22:05:00Z"),  # Saturday the 3rd
        picture("wed07", "2026-10-06T22:10:00Z", clear=99),
        picture("sun11", "2026-10-10T22:01:00Z", clear=95),
        picture("thu15", "2026-10-14T22:03:00Z", clear=40),  # cloud
        picture("sat17", "2026-10-16T22:04:00Z", box=west_half),  # half the box
        picture("tue20a", "2026-10-19T22:02:00Z"),  # two whole pictures: twice the cost
        picture("tue20b", "2026-10-19T22:02:05Z"),
    ]


USABLE = ["2026-10-03-2506", "2026-10-11-2506", "2026-10-07-2506"]  # as choose() ranks them
ONE_PASS_KM2 = 440  # the boats box, near enough


class Planet:
    """Planet, as far as the job knows it. Every call is written down."""

    def __init__(self, clock, pictures=None, fail=None):
        self.clock = clock
        self.pictures = october() if pictures is None else pictures
        self.calls: list[str] = []
        self.placed: list[dict] = []  # the orders Planet holds
        self.downloaded: list[str] = []
        self.files: dict[str, bytes] = {}
        # {"download": 2} makes the second download fail; for "place" the order is
        # made and the answer is lost on the way back.
        self.fail = dict(fail or {})

    def _call(self, name: str) -> bool:
        self.calls.append(name)
        if name in self.fail:
            self.fail[name] -= 1
            if self.fail[name] == 0:
                del self.fail[name]
                return True
        return False

    def search(self, chosen: dict) -> list[dict]:
        if self._call("search"):
            raise OSError("no route to Planet")
        return self.pictures

    def orders(self, since: dt.datetime) -> list[dict]:
        if self._call("orders"):
            raise OSError("no route to Planet")
        return [dict(o) for o in self.placed if pm.parse_time(o["created_on"]) >= since]

    def item(self, item_type: str, item_id: str) -> dict:
        self._call("item")
        return next(p for p in self.pictures if p["id"] == item_id)

    def place(self, body: dict) -> dict:
        lost = self._call("place")
        order = {
            "id": f"order-{len(self.placed) + 1:02d}",
            "name": body["name"],
            "state": "queued",
            "created_on": pm.iso(self.clock()),
            "products": body["products"],
            "tools": body["tools"],
        }
        self.placed.append(order)
        if lost:
            raise OSError("the connection dropped before the answer")
        return dict(order)

    def order(self, order_id: str) -> dict:
        if self._call("order"):
            raise OSError("no route to Planet")
        order = next(o for o in self.placed if o["id"] == order_id)
        files = {}
        for scene in pm.items_of(order):
            about = next(p for p in self.pictures if p["id"] == scene)
            meta = {key: about[key] for key in ("id", "geometry", "properties")}
            files[f"PSScene/{scene}_metadata.json"] = json.dumps(meta).encode()
            files[f"PSScene/{scene}_3B_udm2_clip_file_format.tif"] = f"mask {scene}".encode()
        manifest = {
            "files": [
                {"path": p, "size": len(b), "digests": {"md5": hashlib.md5(b).hexdigest()}}
                for p, b in files.items()
            ]
        }
        files["manifest.json"] = json.dumps(manifest).encode()
        results = []
        for path, data in files.items():
            url = f"https://files.example/{order_id}/{path}"
            self.files[url] = data
            results.append({"name": f"{order_id}/{path}", "location": url})
        return order | {"state": "success", "_links": {"results": results}}

    def download(self, url: str, target: Path) -> None:
        if self._call("download"):
            raise OSError("the download stopped")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.files[url])
        self.downloaded.append(url)


class NoPlanet:
    """Nothing may be asked: any request fails the test."""

    def __getattr__(self, name):
        raise AssertionError(f"Planet was asked: {name}")


# Four 1 km squares in a row inside the boats box, and one outside it.
SQUARE_W, SQUARE_H = 0.011, 0.009


def square(west: float, south: float, **properties) -> dict:
    ring = ring_of((west, south, west + SQUARE_W, south + SQUARE_H))
    return {
        "type": "Feature",
        "geometry": {"type": "Polygon", "coordinates": [ring]},
        "properties": properties,
    }


SQUARES = [square(174.50 + i * SQUARE_W, -35.90, fixed=(i == 3)) for i in range(4)]
OUTSIDE = square(174.70, -35.90)


def metres(lon: float, lat: float) -> tuple[float, float]:
    """A stand-in for the pictures' own grid, good enough to say what is near what."""
    return round((lon - 174) * 90_000, 1), round((lat + 36) * 111_000, 1)


def spot(lon: float, lat: float, **changes) -> dict:
    """What a scan writes for one spot: a plain white boat at rest unless changed."""
    x, y = metres(lon, lat)
    base = {
        "id": "sat03-0001",
        "row": 1234,
        "col": 4321,
        "px": 60,
        "core_px": 20,
        "peak": 0.06,
        "white": 1.6,
        "shore_m": 250.0,
        "length_m": 25.0,
        "width_m": 21.0,
        "shift_m": 0.4,
        "clear": True,
        "x": x,
        "y": y,
        "lon": lon,
        "lat": lat,
    }
    return base | changes


# Every position the scans in these tests write. None may reach the published file.
SPOTS = [
    spot(174.503217, -35.896113),  # at rest in the first square
    spot(174.506431, -35.893377),  # at rest in the first square
    spot(174.514659, -35.894021, length_m=140.0, width_m=12.0),  # under way in the second
    spot(174.527803, -35.897245, white=0.5),  # rock in the third: dropped as ground
    spot(174.601877, -35.851239),  # at rest where there is no square
]


class Tools:
    """The parts that read pictures. Each writes what the real one would leave behind."""

    def __init__(self, fail=None):
        self.done: list[str] = []
        self.fail = dict(fail or {})

    def _call(self, name: str) -> None:
        if name in self.fail:
            self.fail[name] -= 1
            if self.fail[name] == 0:
                del self.fail[name]
                raise OSError(f"{name} stopped")

    def land(self, folders: list[Path], out: Path) -> dict:
        self._call("land")
        out.write_bytes(b"land")
        self.done.append("land")
        return {"days": len(folders)}

    def scan(self, folder: Path, out: Path, land: Path) -> None:
        self._call("scan")
        out.mkdir(parents=True, exist_ok=True)
        candidates = [dict(s) for s in SPOTS]
        planet_boats.finish(candidates)  # as the real scan does, with this day alone
        record = {
            "scenes": [{"id": "a-scene", "open_water_km2": 301.26}],
            "candidates": candidates,
        }
        (out / "candidates.json").write_text(json.dumps(record))
        self.done.append(f"scan {out.name}")

    def sheet(self, out: Path) -> None:
        self.done.append(f"sheet {out.name}")

    def cover(self, folder: Path, rings: list) -> list[dict]:
        self._call("cover")
        self.done.append(f"cover {folder.parent.name}")
        rows = []
        for ring in rings:
            x, y = metres(sum(p[0] for p in ring) / 4, sum(p[1] for p in ring) / 4)
            rows.append({"share": 1.0, "x": x, "y": y})
        return rows


@pytest.fixture
def squares_path(tmp_path) -> Path:
    path = tmp_path / "squares.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [*SQUARES, OUTSIDE]}))
    return path


def make_job(root: Path, squares_path: Path, clock, planet=None, tools=None, **changes) -> pm.Job:
    said: list[str] = []
    job = pm.Job(
        root=root,
        month=MONTH,
        now=clock,
        planet=planet,
        squares_path=squares_path,
        tools=tools or Tools(),
        tide_csv=tide_table,
        sleep=lambda seconds: None,
        wait_min=0,
        say=said.append,
        **changes,
    )
    return job


def snapshot(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()
    }


def held_line(order_id: str, km2: float, placed_at: str, pass_id: str = "2026-01-11-2506") -> str:
    """A ledger line for an order placed by hand, as adopt() writes it."""
    record = {
        "t": placed_at,
        "event": "held",
        "id": order_id,
        "name": f"bay-{pass_id}",
        "km2": km2,
        "placed_at": placed_at,
        "box": list(BOX),
        "items": ["a"],
        "pass": pass_id,
    }
    return json.dumps(record) + "\n"


def a_plan(km2: float = 440.0) -> dict:
    """A plan with one pass chosen, as choose_stage() leaves it."""
    chosen = {
        "id": "2026-10-03-2506",
        "day": "2026-10-03",
        "items": ["sat03"],
        "km2": km2,
    }
    return {"month": MONTH, "passes": [chosen], "chosen": [chosen["id"]]}


# ---- the limits -------------------------------------------------------------------


def test_the_limits_are_the_owners():
    assert pm.MONTH_KM2 == 2400.0
    assert pm.ORDER_KM2 == 650.0
    assert pm.MONTH_KM2 < 3000  # under Planet's own monthly allowance


def test_an_order_over_the_months_limit_is_refused_before_anything_is_asked(tmp_path, squares_path):
    ledger_path = tmp_path / "ledger.jsonl"
    ledger_path.write_text(held_line("by-hand", 2100.0, "2026-12-02T03:00:00Z"))
    before = ledger_path.read_bytes()
    job = make_job(tmp_path, squares_path, Clock(), planet=NoPlanet())
    ledger = pm.Ledger(ledger_path)

    pm.order_stage(job, ledger, a_plan(440.0))  # NoPlanet fails the test if it is asked

    assert "2,100 km2 ordered already" in job.refused
    assert "2,400 km2 a month" in job.refused
    assert ledger_path.read_bytes() == before
    assert not (tmp_path / "raw").exists()


def test_the_month_is_the_month_of_ordering_in_utc(tmp_path):
    ledger_path = tmp_path / "ledger.jsonl"
    ledger_path.write_text(
        held_line("november", 2300.0, "2026-11-30T23:59:00Z")
        + held_line("december", 1900.0, "2026-12-01T00:00:00Z", "2026-02-07-2506")
    )
    ledger = pm.Ledger(ledger_path)
    assert ledger.spent("2026-11") == 2300.0
    assert ledger.spent("2026-12") == 1900.0
    assert pm.may_order(ledger, 500.0, tmp_path, START) is None  # 2,400 exactly
    assert "passes the limit" in pm.may_order(ledger, 500.1, tmp_path, START)


def test_one_order_over_its_limit_is_refused(tmp_path):
    ledger = pm.Ledger(tmp_path / "ledger.jsonl")
    assert pm.may_order(ledger, 650.0, tmp_path, START) is None
    assert "650 km2 an order" in pm.may_order(ledger, 650.1, tmp_path, START)


@pytest.mark.parametrize("cost", [None, 0, -5.0, float("nan"), "440"])
def test_an_order_of_unknown_cost_is_refused(tmp_path, cost):
    ledger = pm.Ledger(tmp_path / "ledger.jsonl")
    assert "not known" in pm.may_order(ledger, cost, tmp_path, START)


def test_a_stop_file_stops_every_order(tmp_path, squares_path):
    (tmp_path / "STOP").write_text("")
    job = make_job(tmp_path, squares_path, Clock(), planet=NoPlanet())
    ledger = pm.Ledger(tmp_path / "ledger.jsonl")
    pm.order_stage(job, ledger, a_plan())
    assert "STOP" in job.refused
    assert not (tmp_path / "ledger.jsonl").exists()


def test_nothing_is_ordered_while_an_earlier_order_is_unsettled(tmp_path):
    ledger = pm.Ledger(tmp_path / "ledger.jsonl")
    ledger.add(
        START, "intent", ref="r1", name="bay-x", km2=440.0, box=list(BOX), items=["a"],
        **{"pass": "x"},
    )  # fmt: skip
    assert "has no answer in the ledger" in pm.may_order(ledger, 440.0, tmp_path, START)
    ledger.add(START, "placed", ref="r1", id="one")
    assert "is not down yet" in pm.may_order(ledger, 440.0, tmp_path, START)
    ledger.add(START, "fetched", id="one")
    assert pm.may_order(ledger, 440.0, tmp_path, START) is None
    assert ledger.spent("2026-12") == 440.0


def test_a_refused_order_counts_for_nothing_and_a_failed_one_counts(tmp_path):
    ledger = pm.Ledger(tmp_path / "ledger.jsonl")
    for ref in ("r1", "r2"):
        ledger.add(
            START, "intent", ref=ref, name=f"bay-{ref}", km2=440.0, box=list(BOX), items=[ref],
            **{"pass": ref},
        )  # fmt: skip
    ledger.add(START, "void", ref="r1", why="Planet refused it")
    ledger.add(START, "placed", ref="r2", id="two")
    ledger.add(START, "ended", id="two", state="failed")
    assert ledger.spent("2026-12") == 440.0  # the failed one: we do not know it was free
    assert ledger.unsettled() == []
    assert not ledger.has("r1", BOX) and ledger.has("r2", BOX)
    # Read back from the file, it says the same.
    assert pm.Ledger(tmp_path / "ledger.jsonl").orders() == ledger.orders()


def test_a_ledger_that_is_not_whole_stops_the_job(tmp_path, squares_path):
    (tmp_path / "ledger.jsonl").write_text(held_line("a", 1.0, "2026-12-02T03:00:00Z") + '{"t": ')
    with pytest.raises(pm.Stop, match="line 2 is not whole"):
        pm.Ledger(tmp_path / "ledger.jsonl")
    job = make_job(tmp_path, squares_path, Clock(), planet=NoPlanet())
    assert pm.run(job, "order") == 1  # and Planet was asked nothing


def test_an_order_by_hand_found_in_planets_list_counts_before_ours(tmp_path, squares_path):
    clock = Clock()
    planet = Planet(clock)
    # Somebody placed five passes by hand this month with the same key.
    for n in range(5):
        planet.place(planet_order.order_body(f"bay-hand-{n}", ["sat03"], BOX))
    planet.calls.clear()
    job = make_job(tmp_path, squares_path, clock, planet=planet)
    ledger = pm.Ledger(tmp_path / "ledger.jsonl")

    pm.order_stage(job, ledger, a_plan(440.0))

    assert "place" not in planet.calls
    assert "passes the limit of 2,400 km2 a month" in job.refused
    assert ledger.spent("2026-12") == pytest.approx(5 * ONE_PASS_KM2, rel=0.02)
    assert [o["state"] for o in ledger.orders()] == ["elsewhere"] * 5


def test_order_works_only_for_the_scheduled_job(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(pm.SCHEDULED_ENV, raising=False)
    monkeypatch.setattr(pm, "Planet", NoPlanet)
    assert pm.main(["--root", str(tmp_path), "--order"]) == 2
    assert "scheduled job" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_without_a_key_nothing_is_asked(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(pm.planet_search.KEY_ENV, raising=False)
    assert pm.main(["--root", str(tmp_path), "--dry-run"]) == 2
    key_file = tmp_path / "planet.env"
    key_file.write_text("OTHER=1\n")
    assert pm.main(["--root", str(tmp_path), "--dry-run", "--key-file", str(key_file)]) == 2
    missing = str(tmp_path / "no-such-file")
    assert pm.main(["--root", str(tmp_path), "--dry-run", "--key-file", missing]) == 2
    assert pm.planet_search.KEY_ENV in capsys.readouterr().err


def test_the_key_is_read_from_a_file(tmp_path):
    key_file = tmp_path / "planet.env"
    key_file.write_text("# the key\nPL_API_KEY='not-a-real-key'\n")
    assert pm.read_key(key_file) == "not-a-real-key"


# ---- choosing ---------------------------------------------------------------------


def a_pass(pass_id: str, **changes) -> dict:
    day = pass_id[:10]
    base = {
        "id": pass_id,
        "day": day,
        "weekend": pm.weekend(dt.date.fromisoformat(day)),
        "cover": 1.0,
        "clear": 98.0,
        "km2": 440.0,
        "sun_deg": 40.0,
        "wind_kn": None,
        "glint": 0,
        "stage": "rising",
        "taken": False,
        "may_download": True,
    }
    return base | changes


def test_the_month_before_last():
    assert pm.month_before_last(dt.date(2026, 12, 5)) == "2026-10"
    assert pm.month_before_last(dt.date(2027, 1, 5)) == "2026-11"
    assert pm.month_before_last(dt.date(2027, 2, 5)) == "2026-12"


def test_weekends_and_fixed_holidays():
    assert pm.weekend(dt.date(2026, 10, 3)) and pm.weekend(dt.date(2026, 10, 4))
    assert not pm.weekend(dt.date(2026, 10, 7))
    assert pm.weekend(dt.date(2026, 2, 6))  # Waitangi Day, a Friday
    assert not pm.weekend(dt.date(2026, 10, 26))  # Labour Day moves, so it is not counted


def test_glint_is_judged_from_the_sun_and_the_wind():
    assert pm.glint(28.0, None) == 0 and pm.glint(28.0, 20.0) == 0  # low sun
    assert pm.glint(65.0, None) == 1  # high sun, nobody wrote the wind down
    assert pm.glint(65.0, 4.0) == 0 and pm.glint(65.0, 12.0) == 2
    assert pm.glint(None, None) == 1


def test_choose_takes_weekends_first_then_the_emptiest_stage_of_the_tide():
    passes = [
        a_pass("2026-10-07-1", stage="low"),  # a Wednesday
        a_pass("2026-10-03-1", stage="rising"),  # Saturday, the stage that is full already
        a_pass("2026-10-10-1", stage="high"),  # Saturday
        a_pass("2026-10-11-1", stage="high", glint=1),  # Sunday, less sure against glint
    ]
    fill = {"low": 0, "rising": 4, "high": 0, "falling": 0}
    chosen = pm.choose(passes, 2400.0, fill)
    assert chosen == ["2026-10-10-1", "2026-10-03-1", "2026-10-11-1", "2026-10-07-1"]
    assert all(p["why_not"] == "" for p in passes)
    assert fill == {"low": 0, "rising": 4, "high": 0, "falling": 0}  # the caller's is not changed


def test_choose_stays_under_what_is_left_of_the_month():
    passes = [a_pass(f"2026-10-{day:02d}-1") for day in (3, 4, 10, 11, 17, 18)]
    chosen = pm.choose(passes, 2400.0, {})
    assert len(chosen) == 5 and sum(440.0 for _ in chosen) <= 2400.0
    left = [p for p in passes if p["id"] not in chosen]
    assert [p["why_not"] for p in left] == ["does not fit under the month's limit"]
    assert pm.choose([a_pass("2026-10-03-1")], 439.0, {}) == []


def test_choose_says_why_not():
    passes = [
        a_pass("2026-10-03-1", taken=True),
        a_pass("2026-10-04-1", cover=0.5),
        a_pass("2026-10-10-1", clear=40.0),
        a_pass("2026-10-11-1", may_download=False),
        a_pass("2026-10-17-1", km2=880.0),
        a_pass("2026-10-18-1", glint=2, sun_deg=65.0, wind_kn=14.0),
        a_pass("2026-10-24-1", clear=92.0),
        a_pass("2026-10-24-2", clear=99.0),
    ]
    assert pm.choose(passes, 2400.0, {}) == ["2026-10-24-2"]
    assert [p["why_not"] for p in passes] == [
        "held or ordered already",
        "covers 50% of the box",
        "40% clear",
        "the key may not download its eight-band picture",
        "over 650 km2 for one order",
        "glint likely: the sun high and 14.0 kn of wind",
        "another pass that day is better",
        "",
    ]


def test_the_stage_of_the_tide(tmp_path, squares_path):
    job = make_job(tmp_path, squares_path, Clock())
    high = dt.datetime(2026, 9, 30, 11, 40, tzinfo=dt.UTC)  # the made-up table's first high
    stages = [
        job.tide_at(high + dt.timedelta(hours=6, minutes=12) + dt.timedelta(hours=h))["stage"]
        for h in (-3.0, -0.5, 0.5, 3.0, 5.5)
    ]
    assert stages == ["falling", "low", "low", "rising", "high"]
    assert job.tide_at(dt.datetime(2025, 3, 1, tzinfo=dt.UTC)) is None  # no table: no stage


def test_the_wind_is_the_middle_reading_near_the_pass(tmp_path):
    (tmp_path / "northport-2026-12.csv").write_text(
        "observed_at,station,wind_kn\n"
        "2026-12-01T21:00:00Z,a,3.0\n"
        "2026-12-01T21:30:00Z,a,5.0\n"
        "2026-12-01T21:40:00Z,b,11.0\n"
        "2026-12-01T21:50:00Z,b,not a number\n"
        "2026-12-01T23:30:00Z,a,25.0\n"
    )
    when = dt.datetime(2026, 12, 1, 21, 30, tzinfo=dt.UTC)
    assert pm.wind_at(tmp_path, when) == 5.0
    assert pm.wind_at(tmp_path, when - dt.timedelta(days=40)) is None
    assert pm.wind_at(None, when) is None


# ---- the whole job ----------------------------------------------------------------


def whole_run(root: Path, squares_path: Path, planet_fail=None, tools_fail=None, runs: int = 1):
    """Run the scheduled job `runs` times over one ROOT, the first with something made
    to fail. Returns Planet, the tools and what each run answered."""
    clock = Clock()
    planet = Planet(clock, fail=planet_fail)
    tools = Tools(fail=tools_fail)
    codes = []
    for _ in range(runs):
        codes.append(
            pm.run(make_job(root, squares_path, clock, planet=planet, tools=tools), "order")
        )
    return planet, tools, codes


def document(root: Path) -> dict:
    return json.loads((root / "out" / "boats.json").read_text())


def test_the_whole_job_orders_fetches_counts_and_writes(tmp_path, squares_path):
    planet, tools, codes = whole_run(tmp_path, squares_path)
    assert codes == [0]
    assert [o["name"] for o in planet.placed] == [f"bay-{p}" for p in USABLE]
    assert planet.calls.count("search") == 1
    assert tools.done.count("land") == 1
    assert sorted(d for d in tools.done if d.startswith("scan")) == sorted(
        f"scan {p}" for p in USABLE
    )
    ledger = pm.Ledger(tmp_path / "ledger.jsonl")
    assert [o["state"] for o in ledger.orders()] == ["fetched"] * 3
    assert ledger.spent("2026-12") == pytest.approx(3 * ONE_PASS_KM2, rel=0.02)
    plan = json.loads((tmp_path / "months" / MONTH / "plan.json").read_text())
    why = {p["id"]: p["why_not"] for p in plan["passes"]}
    assert why["2026-10-15-2506"] == "40% clear"
    assert why["2026-10-17-2506"].startswith("covers 5")
    assert why["2026-10-20-2506"] == "over 650 km2 for one order"

    doc = document(tmp_path)
    assert [p["day"] for p in doc["passes"]] == ["2026-10-03", "2026-10-07", "2026-10-11"]
    for p in doc["passes"]:
        assert (p["rest"], p["under_way"]) == (3, 1)
        assert p["elsewhere"] == {"rest": 1, "under_way": 0}
        assert p["dropped"] == {"ground": 1}
        assert p["squares_seen"] == 4
        assert p["stage"] in pm.STAGES
        assert p["water_km2"] == 301.3
    assert len(doc["squares"]) == 4  # the one outside the box is not in it
    first, second, third, fourth = doc["squares"]
    assert sum(first["rest"]) == 6 and sum(first["under_way"]) == 0  # two a pass, three passes
    assert sum(second["under_way"]) == 3 and sum(second["rest"]) == 0
    assert sum(third["rest"]) == sum(third["under_way"]) == 0  # the rock is not a boat
    assert fourth["fixed"] is True and first["fixed"] is False
    for s in doc["squares"]:
        assert sum(s["seen"]) == 3
        assert len(s["seen"]) == len(s["rest"]) == len(s["under_way"]) == len(doc["stages"])
    report = (tmp_path / "out" / "report.md").read_text()
    assert "Where boats were, not where fish are." in report
    assert "Ordered bay-2026-10-03-2506" in report


def test_the_published_file_has_no_positions(tmp_path, squares_path):
    whole_run(tmp_path, squares_path)
    text = (tmp_path / "out" / "boats.json").read_text()
    doc = json.loads(text)

    assert pm.keys_of(doc) <= pm.PUBLISHED_KEYS
    assert not pm.keys_of(doc) & {"lon", "lat", "x", "y", "id", "row", "col", "px", "items"}
    # No spot's position, on either grid, to any precision that would place it.
    for s in SPOTS:
        for key in ("lon", "lat", "x", "y"):
            assert str(s[key]) not in text
            assert f"{s[key]:.4f}" not in text
    # Every coordinate in the file is a corner of one of the Sentinel-2 layer's squares.
    corners = {
        (round(x, 6), round(y, 6)) for f in SQUARES for x, y in f["geometry"]["coordinates"][0]
    }

    def pairs(value):
        if isinstance(value, list):
            if len(value) == 2 and all(isinstance(v, float) for v in value):
                yield tuple(value)
            for v in value:
                yield from pairs(v)
        elif isinstance(value, dict):
            for key, v in value.items():
                if key != "box":
                    yield from pairs(v)

    found = set(pairs(doc))
    assert found and found <= corners
    assert doc["box"] == list(BOX)
    # No picture's name, no order's, and nothing longer than a date and a time.
    for name in ("sat03", "order-", "PSScene", "bay-"):
        assert name not in text

    def strings(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, list):
            for v in value:
                yield from strings(v)
        elif isinstance(value, dict):
            for v in value.values():
                yield from strings(v)

    assert max(len(s) for s in strings(doc)) <= len("2026-10-03T22:05:00Z")


def test_a_document_with_anything_else_in_it_is_not_written(tmp_path, squares_path, monkeypatch):
    whole_run(tmp_path, squares_path)
    good = (tmp_path / "out" / "boats.json").read_bytes()
    build = pm.build_document

    def slipped(passes, squares, made):
        doc = build(passes, squares, made)
        doc["passes"][0]["boats"] = [{"lon": 174.5, "lat": -35.9}]
        return doc

    monkeypatch.setattr(pm, "build_document", slipped)
    job = make_job(tmp_path, squares_path, Clock(START + dt.timedelta(hours=1)))
    assert pm.run(job, "count") == 1
    assert "must not" in "\n".join(job.report)
    assert (tmp_path / "out" / "boats.json").read_bytes() == good


def test_a_boat_in_a_square_the_pass_did_not_see_is_not_put_in_it(tmp_path, squares_path):
    class HalfBlind(Tools):
        def cover(self, folder, rings):
            rows = super().cover(folder, rings)
            rows[0]["share"] = 0.3  # cloud over the first square
            return rows

    clock = Clock()
    job = make_job(tmp_path, squares_path, clock, planet=Planet(clock), tools=HalfBlind())
    assert pm.run(job, "order") == 0
    doc = document(tmp_path)
    assert len(doc["squares"]) == 3  # a square no pass saw is left out
    assert all(sum(s["rest"]) == 0 for s in doc["squares"])
    assert all(p["elsewhere"] == {"rest": 3, "under_way": 0} for p in doc["passes"])
    assert all(p["squares_seen"] == 3 for p in doc["passes"])


def test_a_dry_run_leaves_the_ledger_and_everything_else_as_it_was(tmp_path, squares_path):
    root = tmp_path / "root"
    whole_run(root, squares_path)  # a ROOT with a ledger, orders and a count in it
    # A new month, and an order in raw/ that the ledger does not hold yet.
    stray = root / "raw" / "stray"
    stray.mkdir()
    (stray / "order.json").write_text(json.dumps({"order": {"id": "stray"}, "request": {}}))
    before = snapshot(root)
    assert "ledger.jsonl" in before

    clock = Clock(START + dt.timedelta(days=31))  # 5 January 2027
    extra = picture("sat24", "2026-10-23T22:05:00Z")
    planet = Planet(clock, pictures=[*october(), extra])
    planet.fail = {}
    job = make_job(root, squares_path, clock, planet=planet, dry=True)
    job.month = "2026-10"
    (root / "months" / MONTH / "search.json").unlink()  # so the dry run searches too
    before.pop(f"months/{MONTH}/search.json")

    assert pm.run(job, "dry-run") == 0

    assert snapshot(root) == before
    assert planet.calls.count("search") == 1
    assert "place" not in planet.calls and "download" not in planet.calls
    assert planet.placed == []
    said = "\n".join(job.report)
    assert "Would order bay-2026-10-24-2506" in said
    assert "A dry run" in said


def test_a_dry_run_in_an_empty_root_writes_nothing(tmp_path, squares_path):
    root = tmp_path / "root"
    root.mkdir()
    clock = Clock()
    planet = Planet(clock)
    job = make_job(root, squares_path, clock, planet=planet, dry=True)
    assert pm.run(job, "dry-run") == 0
    assert list(root.iterdir()) == []
    assert planet.placed == []
    said = "\n".join(job.report)
    for pass_id in USABLE:
        assert f"Would order bay-{pass_id}" in said


# What a clean run does once. A run that is stopped and started again must not do any
# of it twice.
FAILURES = [
    ("the search fails", {"search": 1}, {}),
    ("Planet's list of orders cannot be read", {"orders": 1}, {}),
    ("the answer to the first order is lost", {"place": 1}, {}),
    ("the answer to the second order is lost", {"place": 2}, {}),
    ("an order's state cannot be read", {"order": 1}, {}),
    ("the first download stops", {"download": 1}, {}),
    ("a later download stops", {"download": 5}, {}),
    ("the land file fails", {}, {"land": 1}),
    ("the first scan fails", {}, {"scan": 1}),
    ("the last scan fails", {}, {"scan": 3}),
    ("setting a pass against the squares fails", {}, {"cover": 2}),
]


@pytest.mark.parametrize(
    ("what", "planet_fail", "tools_fail"), FAILURES, ids=[f[0] for f in FAILURES]
)
def test_a_restart_after_any_stage_does_not_repeat_it(
    tmp_path, squares_path, what, planet_fail, tools_fail
):
    clean_planet, clean_tools, codes = whole_run(tmp_path / "clean", squares_path)
    assert codes == [0]

    planet, tools, codes = whole_run(
        tmp_path / "stopped", squares_path, planet_fail=planet_fail, tools_fail=tools_fail, runs=3
    )

    assert codes[0] != 0, what  # the first run did stop
    assert codes[-1] == 0
    # No order is placed twice, and no file is fetched twice.
    assert sorted(o["name"] for o in planet.placed) == sorted(
        o["name"] for o in clean_planet.placed
    )
    assert sorted(planet.downloaded) == sorted(clean_planet.downloaded)
    assert len(set(planet.downloaded)) == len(planet.downloaded)
    # The month is searched once, unless it was the search that failed.
    assert planet.calls.count("search") == (2 if "search" in planet_fail else 1)
    # The land file is made once and each pass scanned and set against the squares once.
    assert sorted(tools.done) == sorted(clean_tools.done)
    # And the count comes out the same.
    ours, theirs = document(tmp_path / "stopped"), document(tmp_path / "clean")
    assert ours.pop("made") != theirs.pop("made")
    assert ours == theirs
    ledger = pm.Ledger(tmp_path / "stopped" / "ledger.jsonl")
    assert [o["state"] for o in ledger.orders()] == ["fetched"] * 3
    assert ledger.spent("2026-12") == pytest.approx(3 * ONE_PASS_KM2, rel=0.02)


def test_a_finished_job_run_again_does_nothing_but_write(tmp_path, squares_path):
    planet, tools, codes = whole_run(tmp_path, squares_path, runs=1)
    calls, done = list(planet.calls), list(tools.done)
    ledger = (tmp_path / "ledger.jsonl").read_bytes()
    first = document(tmp_path)

    clock = Clock(START + dt.timedelta(hours=2))
    job = make_job(tmp_path, squares_path, clock, planet=planet, tools=tools)
    assert pm.run(job, "order") == 0

    assert planet.calls == calls  # nothing to order, so Planet is not asked at all
    assert tools.done == done
    assert (tmp_path / "ledger.jsonl").read_bytes() == ledger
    again = document(tmp_path)
    assert again.pop("made") > first.pop("made")  # the site sees the job is alive
    assert again == first
    assert "Scanned" not in "\n".join(job.report) and "Judged" not in "\n".join(job.report)


def test_an_order_with_no_answer_that_planet_does_not_list(tmp_path, squares_path):
    """The request never arrived. For a quarter of an hour nothing is ordered; after
    that the line is void and the pass is ordered again."""
    clock = Clock()
    planet = Planet(clock)
    ledger = pm.Ledger(tmp_path / "ledger.jsonl")
    ledger.add(
        clock(), "intent", ref="r1", name=f"bay-{USABLE[0]}", km2=440.0, box=list(BOX),
        items=["sat03"], **{"pass": USABLE[0]},
    )  # fmt: skip

    job = make_job(tmp_path, squares_path, clock, planet=planet)
    assert pm.run(job, "order") == 3
    assert planet.placed == []
    assert "has no answer in the ledger" in job.refused

    clock.t += dt.timedelta(minutes=20)
    job = make_job(tmp_path, squares_path, clock, planet=planet)
    assert pm.run(job, "order") == 0
    assert sorted(o["name"] for o in planet.placed) == sorted(f"bay-{p}" for p in USABLE)
    states = [o["state"] for o in pm.Ledger(tmp_path / "ledger.jsonl").orders()]
    assert states.count("void") == 1 and states.count("fetched") == 3


def test_an_order_planet_refuses_is_void_and_stops_the_ordering(tmp_path, squares_path):
    clock = Clock()

    class Full(Planet):
        def place(self, body):
            self.calls.append("place")
            raise pm.Refused(403, "quota exceeded")

    planet = Full(clock)
    job = make_job(tmp_path, squares_path, clock, planet=planet)
    assert pm.run(job, "order") == 1
    assert planet.calls.count("place") == 1  # the other passes are not tried
    ledger = pm.Ledger(tmp_path / "ledger.jsonl")
    assert [o["state"] for o in ledger.orders()] == ["void"]
    assert ledger.spent("2026-12") == 0


def test_a_fault_at_planet_leaves_the_order_to_be_looked_for(tmp_path, squares_path):
    """A 502 does not say whether the order was made. Here it was."""
    clock = Clock()

    class Faulty(Planet):
        faults = 1

        def place(self, body):
            order = super().place(body)
            if self.faults:
                self.faults -= 1
                raise pm.Refused(502, "bad gateway")
            return order

    planet = Faulty(clock)
    assert pm.run(make_job(tmp_path, squares_path, clock, planet=planet), "order") == 1
    (bare,) = pm.Ledger(tmp_path / "ledger.jsonl").unsettled()
    assert bare["state"] == "meant"
    assert pm.run(make_job(tmp_path, squares_path, clock, planet=planet), "order") == 0
    assert sorted(o["name"] for o in planet.placed) == sorted(f"bay-{p}" for p in USABLE)
    assert [o["state"] for o in pm.Ledger(tmp_path / "ledger.jsonl").orders()] == ["fetched"] * 3


def test_an_order_that_failed_at_planet_is_counted_and_not_repeated(tmp_path, squares_path):
    clock = Clock()

    class Fails(Planet):
        def order(self, order_id):
            return super().order(order_id) | {"state": "failed", "_links": {"results": []}}

    planet = Fails(clock)
    assert pm.run(make_job(tmp_path, squares_path, clock, planet=planet), "order") == 1
    assert len(planet.placed) == 1
    ledger = pm.Ledger(tmp_path / "ledger.jsonl")
    assert [o["state"] for o in ledger.orders()] == ["ended"]
    assert ledger.spent("2026-12") == pytest.approx(ONE_PASS_KM2, rel=0.02)
    # The next run does not order that pass again; it goes on to the others.
    assert pm.run(make_job(tmp_path, squares_path, clock, planet=planet), "order") == 1
    assert [o["name"] for o in planet.placed] == [f"bay-{p}" for p in USABLE[:2]]


def test_a_file_that_does_not_match_the_manifest_is_fetched_again(tmp_path, squares_path):
    clock = Clock()

    class Garbles(Planet):
        garbled = False

        def download(self, url, target):
            super().download(url, target)
            if url.endswith("udm2_clip_file_format.tif") and not self.garbled:
                Garbles.garbled = True
                target.write_bytes(b"cut short")

    planet = Garbles(clock)
    assert pm.run(make_job(tmp_path, squares_path, clock, planet=planet), "order") == 1
    assert len(planet.placed) == 1  # nothing more is ordered until that one is right
    assert pm.Ledger(tmp_path / "ledger.jsonl").unsettled()
    assert pm.run(make_job(tmp_path, squares_path, clock, planet=planet), "order") == 0
    assert len(planet.placed) == 3
    assert len(planet.downloaded) == len(set(planet.downloaded)) + 1  # that one file, twice


def test_orders_placed_by_hand_are_entered_from_their_files(tmp_path, squares_path):
    """What the eight orders of the trial look like in raw/: order.json as
    planet_order.py leaves it, the manifest, and the pictures' own metadata."""
    clock = Clock()
    hand = Planet(clock)
    body = planet_order.order_body("bay-2026-10-03-2506", ["sat03"], BOX)
    order = hand.place(body)
    order["created_on"] = "2026-11-28T02:00:00Z"
    folder = tmp_path / "raw" / order["id"]
    for result in hand.order(order["id"])["_links"]["results"]:
        hand.download(result["location"], folder / result["name"].removeprefix(order["id"] + "/"))
    (folder / "order.json").write_text(json.dumps({"order": order, "request": body}))

    job = make_job(tmp_path, squares_path, clock, planet=NoPlanet())
    ledger = pm.Ledger(tmp_path / "ledger.jsonl")
    pm.adopt(job, ledger)
    pm.adopt(job, ledger)  # a second look enters nothing more

    (entered,) = ledger.orders()
    assert entered["state"] == "fetched" and entered["pass"] == "2026-10-03-2506"
    assert entered["km2"] == pytest.approx(ONE_PASS_KM2, rel=0.02)
    assert ledger.spent("2026-11") == entered["km2"] and ledger.spent("2026-12") == 0
    assert ledger.has("2026-10-03-2506", BOX)
    assert [p["id"] for p in pm.held_passes(job, ledger)] == ["2026-10-03-2506"]
    # A folder whose files do not match is left alone and said so.
    (folder / "PSScene" / "sat03_3B_udm2_clip_file_format.tif").write_bytes(b"other")
    other = pm.Ledger(tmp_path / "other.jsonl")
    pm.adopt(job, other)
    assert other.orders() == []
    assert "does not match its manifest" in "\n".join(job.report)


def test_count_asks_planet_nothing(tmp_path, squares_path):
    whole_run(tmp_path, squares_path)
    job = make_job(tmp_path, squares_path, Clock(START + dt.timedelta(hours=3)), planet=None)
    assert pm.run(job, "count") == 0
    assert len(document(tmp_path)["passes"]) == 3


def test_the_real_squares_are_read():
    squares = pm.load_squares(pm.SQUARES)
    assert len(squares["squares"]) > 100
    for s in squares["squares"]:
        assert len(s["ring"]) == 4
        assert BOX[0] <= sum(p[0] for p in s["ring"]) / 4 <= BOX[2]
