"""The Planet search script: the parts that can be tested without asking Planet."""

import pytest

import planet_search


def test_the_filter_asks_for_the_box_since_a_date():
    chosen = planet_search.search_filter(planet_search.BOX, "2016-01-01")
    assert chosen["type"] == "AndFilter"
    geometry, dates = chosen["config"]
    ring = geometry["config"]["coordinates"][0]
    assert ring[0] == ring[-1] == [174.38, -36.12]
    assert [174.80, -35.78] in ring
    assert dates["config"] == {"gte": "2016-01-01T00:00:00Z"}


def test_clear_and_downloadable_are_added_only_when_asked():
    def kinds(chosen):
        return [part["type"] for part in chosen["config"]]

    box = planet_search.BOX
    assert kinds(planet_search.search_filter(box, "2020-01-01")) == [
        "GeometryFilter",
        "DateRangeFilter",
    ]
    both = planet_search.search_filter(box, "2020-01-01", cloud=0.2, downloadable=True)
    assert kinds(both)[2:] == ["RangeFilter", "PermissionFilter"]
    assert both["config"][2]["config"] == {"lte": 0.2}
    assert both["config"][3]["config"] == ["assets:download"]


def test_daily_counts_become_pictures_and_days_a_year():
    buckets = [
        {"start_time": "2023-12-30T00:00:00.000000Z", "count": 4},
        {"start_time": "2023-12-31T00:00:00.000000Z", "count": 0},
        {"start_time": "2024-01-01T00:00:00.000000Z", "count": 2},
        {"start_time": "2024-01-02T00:00:00.000000Z", "count": 3},
    ]
    assert planet_search.by_year(buckets) == {2023: (4, 1), 2024: (5, 2)}


def test_asset_names_are_read_from_either_place():
    permissions = ["assets.ortho_udm2:download", "assets.ortho_visual:download", "other"]
    assert planet_search.allowed_assets(permissions) == {"ortho_udm2", "ortho_visual"}
    assert planet_search.allowed_assets(None) == set()
    listing = {
        "ortho_visual": {"_permissions": ["download"]},
        "basic_udm2": {"_permissions": []},
    }
    assert planet_search.allowed_from_asset_list(listing) == {"ortho_visual"}


def test_times_are_shown_in_new_zealand():
    # 22:30 UTC on 14 January is 11:30 the next morning in New Zealand's summer.
    assert planet_search.clock(planet_search.local_hour("2025-01-14T22:30:00.000000Z")) == "11:30"
    assert planet_search.clock(planet_search.local_hour("2025-07-14T22:30:00Z")) == "10:30"


def test_the_box_is_about_the_size_it_looks():
    assert planet_search.box_area_km2(planet_search.BOX) == pytest.approx(1430, rel=0.02)


def test_the_plan_is_described_without_naming_the_account():
    plan = {
        "active_from": "2026-12-01T00:00:00+00:00",
        "active_to": "2028-11-30T23:59:59.999999+00:00",
        "organization": {"id": 1, "name": "someone@example.org"},
        "plan": {
            "name": "A plan",
            "meta": {"item_types": ["PSScene", "REScene"], "union_aoi": 511207893.4},
        },
        "quota_enabled": True,
        "quota_interval": "monthly",
        "quota_sqkm": 3000,
        "quota_used": 12.5,
        "scene_tile_quota": {"enabled": True, "current": 0, "limit": 100000},
        "state": "active",
    }
    lines = planet_search.plan_lines(plan)
    assert lines == [
        "A plan (active)",
        "runs from 2026-12-01 to 2028-11-30",
        "download quota: 12 km2 used of 3,000 km2, monthly",
        "kinds of picture in the plan: PSScene, REScene",
        "area the plan covers: the whole world",
        "map tiles of pictures: 0 used of 100,000",
    ]
    assert not any("example.org" in line for line in lines)
    plan["plan"]["meta"]["union_aoi"] = 1250.0
    assert "area the plan covers: about 1,250 km2" in planet_search.plan_lines(plan)
    assert planet_search.plan_lines({}) == [
        "unnamed plan (state not given)",
        "download quota: none set",
    ]


def test_without_a_key_it_says_so_and_asks_nobody(monkeypatch, capsys):
    monkeypatch.delenv(planet_search.KEY_ENV, raising=False)

    def no_calls(*args, **kwargs):
        raise AssertionError("asked Planet without a key")

    monkeypatch.setattr(planet_search, "call", no_calls)
    assert planet_search.main([]) == 2
    assert planet_search.KEY_ENV in capsys.readouterr().err


def test_the_key_is_sent_only_to_planet():
    with pytest.raises(ValueError, match="not a Planet address"):
        planet_search.call("https://example.com/data/v1/stats", "secret")
