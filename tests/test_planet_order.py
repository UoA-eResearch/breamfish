"""The Planet order script: the parts that can be tested without asking Planet."""

import datetime as dt
import hashlib

import pytest

import planet_order

BOX = (174.0, -36.0, 175.0, -35.0)


def outline(west, south, east, north):
    ring = [[west, south], [east, south], [east, north], [west, north], [west, south]]
    return {"type": "Polygon", "coordinates": [ring]}


def picture(name, satellite, acquired, geometry, clear):
    properties = {"acquired": acquired, "satellite_id": satellite, "clear_percent": clear}
    return {"id": name, "geometry": geometry, "properties": properties}


def test_a_picture_over_the_west_half_covers_half_the_lattice():
    points = planet_order.covered(outline(173.0, -37.0, 174.5, -34.0), BOX)
    assert len(points) == planet_order.LATTICE**2 // 2
    assert planet_order.covered(outline(170.0, -37.0, 171.0, -34.0), BOX) == set()


def test_a_pass_is_one_satellite_on_one_new_zealand_day():
    west = outline(173.0, -37.0, 174.6, -34.0)
    east = outline(174.4, -37.0, 176.0, -34.0)
    pictures = [
        # 22:50 UTC on 10 January is 11:50 on 11 January in New Zealand.
        picture("a", "2506", "2026-01-10T22:50:00.0Z", west, 100),
        picture("b", "2506", "2026-01-10T22:50:05.0Z", east, 90),
        picture("c", "24b7", "2026-01-10T21:30:00.0Z", west, 50),
    ]
    rows = {row["satellite"]: row for row in planet_order.passes(pictures, BOX)}
    whole = rows["2506"]
    assert whole["day"] == "2026-01-11"
    assert whole["weekday"] == "Sun"
    assert whole["time"] == "11:50"
    assert whole["cover"] == 1.0
    assert whole["clear"] == pytest.approx(95)
    # The two overlap over a fifth of the box, and the overlap is counted twice.
    box_km2 = planet_order.planet_search.box_area_km2(BOX)
    assert whole["km2"] == pytest.approx(1.2 * box_km2, rel=0.02)
    assert rows["24b7"]["cover"] == pytest.approx(0.6, abs=0.02)


def test_a_day_is_asked_for_in_utc():
    chosen = planet_order.day_filter(BOX, dt.date(2026, 1, 11))
    dates = next(part for part in chosen["config"] if part["type"] == "DateRangeFilter")
    # New Zealand is 13 hours ahead of UTC in January.
    assert dates["config"] == {"gte": "2026-01-10T11:00:00Z", "lt": "2026-01-11T11:00:00Z"}
    assert chosen["config"][-1] == {"type": "PermissionFilter", "config": ["assets:download"]}


def test_the_order_is_cut_to_the_box_and_has_no_delivery():
    body = planet_order.order_body("bay", ["one", "two"], BOX)
    assert body["products"] == [
        {
            "item_ids": ["one", "two"],
            "item_type": "PSScene",
            "product_bundle": "analytic_8b_sr_udm2",
        }
    ]
    assert body["tools"][0]["clip"]["aoi"]["coordinates"][0][0] == [174.0, -36.0]
    assert "delivery" not in body


def test_a_result_cannot_be_saved_outside_its_folder(tmp_path):
    assert planet_order.safe_path(tmp_path, "PSScene/a.tif") == tmp_path / "PSScene" / "a.tif"
    for name in ("../a.tif", "/etc/a.tif", "PSScene/../../a.tif", ""):
        with pytest.raises(ValueError, match="not a safe file name"):
            planet_order.safe_path(tmp_path, name)


def test_saved_files_are_checked_against_the_manifest(tmp_path, capsys):
    (tmp_path / "a.tif").write_bytes(b"picture")
    md5 = "1ae6ae0b7b2c9cbc87e2b2cdabd0e0a8"
    manifest = '{"files": [{"path": "a.tif", "size": 7, "digests": {"md5": "%s"}}]}'
    (tmp_path / "manifest.json").write_text(manifest % md5)
    assert planet_order.check(tmp_path, {}) == ["a.tif: wrong MD5 sum"]
    right = hashlib.md5(b"picture").hexdigest()
    (tmp_path / "manifest.json").write_text(manifest % right)
    assert planet_order.check(tmp_path, {}) == []
    assert "matches" in capsys.readouterr().out


def test_without_a_key_nothing_is_asked(monkeypatch, capsys):
    monkeypatch.delenv(planet_order.KEY_ENV, raising=False)
    assert planet_order.main(["days"]) == 2
    assert planet_order.KEY_ENV in capsys.readouterr().err
