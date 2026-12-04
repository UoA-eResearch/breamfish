"""The aerial photo's archive: `breamfish aerial`, and how the hourly run reports it.

No network. The cluster's public store is a dict of addresses, each a body or an error
to raise; the archives are a few kilobytes that begin as a PMTiles archive does.
"""

import hashlib
import io
import json
import shutil
import urllib.error
from datetime import timedelta

import pytest
from conftest import NOW, WIND_FIELD, fake_get

from breamfish import aerial, cli, config, refresh

BASE = "https://store.example/v1/AUTH_x/results/aerial/"
ADDRESS = BASE + "aerial.json"
FIRST = aerial.MAGIC + b"the first build " * 500
SECOND = aerial.MAGIC + b"a second build, a little longer " * 500
THIRD = aerial.MAGIC + b"and a third " * 500


def manifest(tiles: bytes, **changes) -> dict:
    """What scripts/build_aerial.py writes beside an archive, cut to what is checked."""
    digest = hashlib.sha256(tiles).hexdigest()
    document = {
        "schema": 1,
        "built": "2026-12-04",
        "on_trial": True,
        "label": "Aerial photo",
        "flown": ["2023-11-12T11:00:00Z", "2025-03-24T11:00:00Z"],
        "credit": "Sourced from LINZ. CC BY 4.0",
        "credit_url": "https://www.linz.govt.nz/attributing",
        "licence": "CC-BY-4.0",
        "licensor": "National Institute of Water and Atmospheric Research",
        "note": "No one day, and not the water now.",
        "bounds": [174.37, -36.13, 174.81, -35.77],
        "pixel_m": 0.97,
        "archive": {
            "file": f"aerial_{digest[:12]}.pmtiles",
            "version": digest[:12],
            "sha256": digest,
            "bytes": len(tiles),
            "tiles": 12,
            "min_zoom": 9,
            "max_zoom": 17,
            "tile_px": 256,
            "format": "webp",
            "quality": 70,
        },
        "source": {"name": "Northland 0.3m Rural Aerial Photos (2023-2025)", "sheets": ["a"]},
        "method": {"km2": 1.0},
    }
    return document | changes


def body(tiles: bytes, **changes) -> bytes:
    return json.dumps(manifest(tiles, **changes)).encode()


def name_of(archive: bytes) -> str:
    return f"aerial_{hashlib.sha256(archive).hexdigest()[:12]}.pmtiles"


class Store:
    """The cluster's public store. Asking for what is not there is a 404."""

    def __init__(self, *archives: bytes):
        """Holds these archives; the manifest is for the last of them."""
        self.files = {BASE + name_of(archive): archive for archive in archives}
        self.files[ADDRESS] = body(archives[-1])
        self.asked = []

    def __call__(self, address):
        self.asked.append(address)
        if address not in self.files:
            raise urllib.error.HTTPError(address, 404, "Not Found", None, None)
        held = self.files[address]
        if isinstance(held, list):  # one answer for each time it is asked
            held = held.pop(0) if len(held) > 1 else held[0]
        if isinstance(held, Exception):
            raise held
        return io.BytesIO(held)


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv(config.AERIAL_ENV, ADDRESS)


def run(data_dir, store, now=NOW) -> int:
    return aerial.run(data_dir, opener=store, now=now, sleep=lambda seconds: None)


def published(data_dir) -> dict:
    return json.loads((data_dir / "published" / "aerial.json").read_text())


def archives(data_dir) -> list[str]:
    """Every file in the archive folder, part-fetched ones included."""
    return sorted(path.name for path in (data_dir / "aerial").iterdir())


# --- no address ---------------------------------------------------------------------------


def test_with_no_address_there_is_no_source_and_nothing_is_touched(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(config.AERIAL_ENV, raising=False)
    store = Store(FIRST)

    assert run(tmp_path, store) == 0

    assert store.asked == []
    assert list(tmp_path.iterdir()) == []
    assert aerial.status(tmp_path) is None
    assert "nothing to fetch" in capsys.readouterr().err


def test_an_empty_address_is_no_address(tmp_path, monkeypatch):
    monkeypatch.setenv(config.AERIAL_ENV, "  ")
    assert aerial.url() is None
    assert run(tmp_path, Store(FIRST)) == 0
    assert list(tmp_path.iterdir()) == []


# --- fetching -----------------------------------------------------------------------------


def test_the_archive_is_fetched_checked_and_published_under_its_version(tmp_path, configured):
    store = Store(FIRST)

    assert run(tmp_path, store) == 0

    assert archives(tmp_path) == [name_of(FIRST)]
    assert (tmp_path / "aerial" / name_of(FIRST)).read_bytes() == FIRST
    made = published(tmp_path)
    assert made["archive"]["url"] == f"/aerial/{name_of(FIRST)}"
    assert made["archive"]["sha256"] == hashlib.sha256(FIRST).hexdigest()
    assert made["credit"] == "Sourced from LINZ. CC BY 4.0"
    assert made["licensor"] == "National Institute of Water and Atmospheric Research"
    assert made["flown"] == ["2023-11-12T11:00:00Z", "2025-03-24T11:00:00Z"]
    # Only what was checked is passed on to the page.
    assert "method" not in made and made["source"] == {"name": manifest(FIRST)["source"]["name"]}
    # nginx reads these as another user.
    assert (tmp_path / "aerial" / name_of(FIRST)).stat().st_mode & 0o044 == 0o044


def test_an_archive_already_here_is_not_fetched_again(tmp_path, configured):
    run(tmp_path, Store(FIRST))
    before = (tmp_path / "published" / "aerial.json").stat().st_mtime_ns
    store = Store(FIRST)

    assert run(tmp_path, store, now=NOW + timedelta(days=1)) == 0

    assert store.asked == [ADDRESS]
    assert (tmp_path / "published" / "aerial.json").stat().st_mtime_ns == before
    assert aerial.status(tmp_path)["fetched_at"] == NOW.replace(microsecond=0)


def test_a_new_version_takes_over_and_only_the_one_before_is_kept(tmp_path, configured):
    run(tmp_path, Store(FIRST))
    assert run(tmp_path, Store(FIRST, SECOND)) == 0
    assert published(tmp_path)["archive"]["file"] == name_of(SECOND)
    # A page opened before the change still finds the tiles it was told of.
    assert archives(tmp_path) == sorted([name_of(FIRST), name_of(SECOND)])

    assert run(tmp_path, Store(SECOND, THIRD)) == 0
    assert published(tmp_path)["archive"]["file"] == name_of(THIRD)
    assert archives(tmp_path) == sorted([name_of(SECOND), name_of(THIRD)])


def test_going_back_to_the_one_before_fetches_nothing(tmp_path, configured):
    run(tmp_path, Store(FIRST))
    run(tmp_path, Store(FIRST, SECOND))
    back = Store(SECOND, FIRST)

    assert run(tmp_path, back) == 0

    assert back.asked == [ADDRESS]
    assert published(tmp_path)["archive"]["url"] == f"/aerial/{name_of(FIRST)}"
    assert archives(tmp_path) == sorted([name_of(FIRST), name_of(SECOND)])


@pytest.mark.parametrize("harm", ["removed", "cut short", "changed"])
def test_an_archive_that_has_gone_or_been_damaged_is_fetched_again(tmp_path, configured, harm):
    run(tmp_path, Store(FIRST))
    here = tmp_path / "aerial" / name_of(FIRST)
    if harm == "removed":
        here.unlink()
    elif harm == "cut short":
        here.write_bytes(FIRST[:-10])
    else:
        here.write_bytes(FIRST[:-10] + b"0123456789")
    store = Store(FIRST)

    assert run(tmp_path, store) == 0

    assert store.asked == [ADDRESS, BASE + name_of(FIRST)]
    assert here.read_bytes() == FIRST


def test_a_manifest_that_changes_without_the_archive_is_published_without_a_fetch(
    tmp_path, configured
):
    run(tmp_path, Store(FIRST))
    store = Store(FIRST)
    store.files[ADDRESS] = body(FIRST, note="Reworded.")

    assert run(tmp_path, store) == 0

    assert store.asked == [ADDRESS]
    assert published(tmp_path)["note"] == "Reworded."


# --- what keeps the last good one ---------------------------------------------------------


def good_then(tmp_path, store) -> tuple[int, bytes]:
    """Install FIRST, then run against a store that has gone wrong in some way."""
    assert run(tmp_path, Store(FIRST)) == 0
    before = (tmp_path / "published" / "aerial.json").read_bytes()
    return run(tmp_path, store, now=NOW + timedelta(days=1)), before


def assert_first_is_untouched(tmp_path, before: bytes) -> None:
    assert (tmp_path / "published" / "aerial.json").read_bytes() == before
    assert archives(tmp_path) == [name_of(FIRST)]  # and nothing part-fetched beside it
    assert (tmp_path / "aerial" / name_of(FIRST)).read_bytes() == FIRST


def test_a_wrong_hash_keeps_the_old_archive(tmp_path, configured, capsys):
    store = Store(FIRST, SECOND)
    # The right length, and not the bytes the manifest's SHA-256 is of.
    store.files[BASE + name_of(SECOND)] = SECOND[:-1] + b"?"

    code, before = good_then(tmp_path, store)

    assert code == 1
    assert_first_is_untouched(tmp_path, before)
    assert "SHA-256 is not the one in the manifest" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("served", "complaint"),
    [(SECOND[:-100], "not the"), (SECOND + b"more", "longer than")],
    ids=["short", "long"],
)
def test_a_wrong_size_keeps_the_old_archive(tmp_path, configured, capsys, served, complaint):
    store = Store(FIRST, SECOND)
    store.files[BASE + name_of(SECOND)] = served

    code, before = good_then(tmp_path, store)

    assert code == 1
    assert_first_is_untouched(tmp_path, before)
    assert complaint in capsys.readouterr().err


def test_something_that_is_not_a_tile_archive_is_refused_even_with_the_right_hash(
    tmp_path, configured, capsys
):
    page = b"<html>503 Service Unavailable</html>" * 50

    code, before = good_then(tmp_path, Store(FIRST, page))

    assert code == 1
    assert_first_is_untouched(tmp_path, before)
    assert "not a PMTiles archive" in capsys.readouterr().err


def test_a_missing_archive_keeps_the_old_one_and_is_not_asked_for_twice(tmp_path, configured):
    store = Store(FIRST, SECOND)
    del store.files[BASE + name_of(SECOND)]

    code, before = good_then(tmp_path, store)

    assert code == 1
    assert_first_is_untouched(tmp_path, before)
    assert store.asked == [ADDRESS, BASE + name_of(SECOND)]  # a 404 will not improve


def test_a_dropped_connection_is_tried_again(tmp_path, configured):
    store = Store(FIRST)
    store.files[ADDRESS] = [ConnectionResetError("reset by peer"), body(FIRST)]
    store.files[BASE + name_of(FIRST)] = [TimeoutError("timed out"), FIRST]

    assert run(tmp_path, store) == 0
    assert archives(tmp_path) == [name_of(FIRST)]


def test_the_store_being_down_keeps_the_old_archive(tmp_path, configured):
    store = Store(FIRST)
    store.files[ADDRESS] = ConnectionRefusedError("connection refused")

    code, before = good_then(tmp_path, store)

    assert code == 1
    assert_first_is_untouched(tmp_path, before)
    assert store.asked == [ADDRESS] * 3  # twice more after a pause, then no more


def test_a_full_disk_refuses_the_fetch_before_it_starts(tmp_path, configured, monkeypatch):
    store = Store(FIRST, SECOND)
    usage = shutil.disk_usage(tmp_path)
    monkeypatch.setattr(
        shutil, "disk_usage", lambda path: usage._replace(free=config.AERIAL_KEEP_FREE_BYTES)
    )

    assert run(tmp_path, Store(FIRST)) == 1  # not even the first archive: no room
    assert archives(tmp_path) == []
    assert run(tmp_path, store) == 1
    assert BASE + name_of(SECOND) not in store.asked


@pytest.mark.parametrize(
    ("changes", "complaint"),
    [
        ({"schema": 2}, "schema 1"),
        ({"archive": manifest(FIRST)["archive"] | {"file": "../published/status.json"}}, "name"),
        ({"archive": manifest(FIRST)["archive"] | {"version": "0" * 12}}, "version"),
        ({"archive": manifest(FIRST)["archive"] | {"sha256": "not a hash"}}, "SHA-256"),
        ({"archive": manifest(FIRST)["archive"] | {"bytes": 2 * 1024**3}}, "bytes"),
        ({"archive": manifest(FIRST)["archive"] | {"bytes": True}}, "bytes"),
        ({"archive": manifest(FIRST)["archive"] | {"max_zoom": 8}}, "max_zoom"),
        ({"archive": manifest(FIRST)["archive"] | {"format": "exe"}}, "WebP"),
        ({"archive": ["a", "list"]}, "misshapen"),
        ({"bounds": [174.81, -36.13, 174.37, -35.77]}, "box on the earth"),
        ({"bounds": [174.37, -36.13, 174.81, float("nan")]}, "not a number"),
        ({"flown": ["2025-03-24T11:00:00Z", "2023-11-12T11:00:00Z"]}, "first and a last"),
        ({"credit": ""}, "credit"),
        ({"credit_url": "javascript:alert(1)"}, "https"),
        ({"licensor": 7}, "licensor"),
        ({"on_trial": "yes"}, "on_trial"),
    ],
)
def test_a_manifest_that_is_wrong_is_refused_before_anything_is_fetched(
    tmp_path, configured, changes, complaint
):
    with pytest.raises(ValueError, match=complaint):
        aerial.parse(body(FIRST, **changes))

    store = Store(FIRST, SECOND)
    store.files[ADDRESS] = body(SECOND, **changes)
    code, before = good_then(tmp_path, store)

    assert code == 1
    assert_first_is_untouched(tmp_path, before)
    assert store.asked == [ADDRESS]


def test_a_manifest_missing_a_field_or_far_too_long_is_refused():
    short = manifest(FIRST)
    del short["licensor"]
    with pytest.raises(ValueError, match="licensor"):
        aerial.parse(json.dumps(short).encode())
    with pytest.raises(ValueError):
        aerial.parse(b"<html>not json</html>")

    store = Store(FIRST)
    store.files[ADDRESS] = body(FIRST, note="x" * 300) + b" " * config.AERIAL_MANIFEST_MAX_BYTES
    with pytest.raises(ValueError, match="too long"):
        aerial.read_manifest(store, ADDRESS)


# --- real addresses -----------------------------------------------------------------------


def test_a_file_address_works_for_a_build_on_this_machine(tmp_path, monkeypatch):
    build = tmp_path / "build"
    build.mkdir()
    (build / name_of(FIRST)).write_bytes(FIRST)
    (build / "aerial.json").write_bytes(body(FIRST))
    monkeypatch.setenv(config.AERIAL_ENV, (build / "aerial.json").as_uri())
    data = tmp_path / "data"

    assert aerial.run(data, now=NOW) == 0  # the real opener

    assert (data / "aerial" / name_of(FIRST)).read_bytes() == FIRST
    assert published(data)["archive"]["version"] == name_of(FIRST)[7:19]


@pytest.mark.parametrize("address", ["http://store.example/a.json", "ftp://x/y", "/etc/passwd"])
def test_only_https_and_file_addresses_are_opened(address):
    with pytest.raises(ValueError, match="https or file"):
        aerial.open_url(address)


def test_the_command_line_runs_it_with_the_data_dir(tmp_path, monkeypatch):
    seen = {}

    def fake_run(data_dir):
        seen["data_dir"] = data_dir
        return 1

    monkeypatch.setattr(aerial, "run", fake_run)

    assert cli.main(["aerial", "--data-dir", str(tmp_path)]) == 1
    assert seen["data_dir"] == tmp_path


# --- how the hourly run reports it --------------------------------------------------------


@pytest.fixture
def responses(forecast_json, marine_json, tide_csv, wind_field_json) -> dict:
    return {
        WIND_FIELD: wind_field_json,
        "/v1/forecast": forecast_json,
        "/v1/marine": marine_json,
        "tide-tables": tide_csv,
    }


def status_after_refresh(data_dir, responses) -> dict:
    assert refresh.run(data_dir, fake_get(responses), now=NOW) == 0
    return json.loads((data_dir / "published" / "status.json").read_text())


def test_with_no_address_status_says_nothing_of_it(tmp_path, responses, monkeypatch):
    monkeypatch.delenv(config.AERIAL_ENV, raising=False)

    status = status_after_refresh(tmp_path, responses)

    assert "cluster_aerial" not in [source["id"] for source in status["sources"]]
    assert not (tmp_path / "aerial").exists()


def test_status_reports_the_archive_as_optional(tmp_path, responses, configured):
    # Before the first fetch: not there, and not the site's trouble.
    status = status_after_refresh(tmp_path, responses)
    last = status["sources"][-1]
    assert (last["id"], last["ok"], last["optional"]) == ("cluster_aerial", False, True)
    assert last["message"] == "no archive has been fetched yet"
    assert status["ok"] is True

    run(tmp_path, Store(FIRST))
    last = status_after_refresh(tmp_path, responses)["sources"][-1]
    assert (last["ok"], last["stale"], last["message"]) == (True, False, "")
    assert last["fetched_at"] == "2026-11-26T04:05Z"

    # A later check that fails: the archive is still good, and the trouble is said.
    down = Store(FIRST)
    down.files[ADDRESS] = ConnectionRefusedError("connection refused")
    run(tmp_path, down, now=NOW + timedelta(days=1))
    status = status_after_refresh(tmp_path, responses)
    last = status["sources"][-1]
    assert (last["ok"], last["stale"]) == (True, True)
    assert "connection refused" in last["message"]
    assert last["fetched_at"] == "2026-11-26T04:05Z"
    assert status["ok"] is True


def test_status_does_without_the_commands_note(tmp_path, configured):
    run(tmp_path, Store(FIRST))
    (tmp_path / "cache" / "aerial.state.json").unlink()

    result = aerial.status(tmp_path)

    assert result["data"]["archive"]["file"] == name_of(FIRST)
    assert result["fetched_at"] is not None and result["stale"] is False
