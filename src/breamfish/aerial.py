"""The aerial photo's archive of map tiles, fetched from where the cluster publishes it. Optional.

The archive is far too large to commit, so it does not ride the release branch with
the rest of the map. scripts/build_aerial.py makes it once, on the cluster, and it is
published there beside a small manifest: what it is, how many bytes, its SHA-256.

`breamfish aerial`, on its own daily timer, reads that manifest from the address in the
environment. When it names an archive the server does not hold (the file itself is
looked at, by size and SHA-256), the archive is fetched beside the one in use, checked
against the manifest in the same way, and only then moved into place and the manifest
published for the page. Anything short of that leaves the last good archive and its
manifest exactly where they were.

With no address this source does not exist: nothing is fetched, nothing is written, and
the page hides the Aerial choice. The site never depends on it.

Standard library only: the server installs nothing for this.
"""

import hashlib
import http.client
import json
import math
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from breamfish import config
from breamfish.publish import iso_second, write_atomic, write_json

MANIFEST = "aerial.json"
STATE = "aerial.state.json"
# The first eight bytes of a PMTiles archive of the kind the map reads (version 3).
MAGIC = b"PMTiles\x03"
CHUNK = 1 << 20
_SHA256 = re.compile(r"[0-9a-f]{64}")
_INSTANT = "%Y-%m-%dT%H:%M:%SZ"


def log(text: str) -> None:
    print(text, file=sys.stderr)


def url() -> str | None:
    """Where the cluster publishes the manifest, or None if we have not been told."""
    return os.environ.get(config.AERIAL_ENV, "").strip() or None


# --- The manifest -------------------------------------------------------------------------


def _text(document: dict, key: str, limit: int = 400) -> str:
    value = document[key]
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{key} is not a short piece of text")
    return value


def _whole(document: dict, key: str, low: int, high: int) -> int:
    value = document[key]
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise ValueError(f"{key} is not a whole number from {low:,} to {high:,}")
    return value


def _number(value, what: str) -> float:
    good = isinstance(value, (int, float)) and not isinstance(value, bool)
    if not good or not math.isfinite(value):
        raise ValueError(f"{what} is not a number")
    return value


def parse(body: bytes) -> dict:
    """Check a manifest and return what is published of it, with the page's address added.

    It comes from a machine we run, but it is still read as something that may be
    half-written or simply wrong. Everything the page reads, and everything that decides
    what is fetched and where it is put, is checked here; anything unexpected raises
    ValueError. What is returned is built from the checked values, so nothing unchecked
    is passed on to the page.
    """
    try:
        document = json.loads(body)
        if not isinstance(document, dict) or document.get("schema") != 1:
            raise ValueError("not a schema 1 aerial manifest")
        archive = document["archive"]
        digest = archive["sha256"]
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise ValueError("the archive's SHA-256 is not one")
        # The name is made here from the checked digest, so it cannot point anywhere else.
        version = digest[:12]
        name = f"aerial_{version}.pmtiles"
        if archive["version"] != version or archive["file"] != name:
            raise ValueError("the archive's version or name does not come from its SHA-256")
        min_zoom = _whole(archive, "min_zoom", 0, 22)
        max_zoom = _whole(archive, "max_zoom", min_zoom, 22)
        if archive["tile_px"] not in (256, 512):
            raise ValueError("tile_px is not 256 or 512")
        if archive["format"] != "webp":
            raise ValueError("the tiles are not WebP")
        bounds = [_number(value, "a bound") for value in document["bounds"]]
        west, south, east, north = bounds
        if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
            raise ValueError("the bounds are not a box on the earth")
        flown = [datetime.strptime(day, _INSTANT) for day in document["flown"]]
        if len(flown) != 2 or flown[0] > flown[1]:
            raise ValueError("flown is not a first and a last day")
        if not isinstance(document["on_trial"], bool):
            raise ValueError("on_trial is not true or false")
        pixel_m = _number(document["pixel_m"], "pixel_m")
        if not 0 < pixel_m < 1000:
            raise ValueError("pixel_m is not a size on the ground")
        credit_url = _text(document, "credit_url")
        if not credit_url.startswith("https://"):
            raise ValueError("credit_url is not an https address")
        datetime.strptime(_text(document, "built", 10), "%Y-%m-%d")
        return {
            "schema": 1,
            "built": document["built"],
            "on_trial": document["on_trial"],
            "label": _text(document, "label", 60),
            "flown": [day.strftime(_INSTANT) for day in flown],
            "credit": _text(document, "credit", 120),
            "credit_url": credit_url,
            "licence": _text(document, "licence", 60),
            "licensor": _text(document, "licensor", 200),
            "note": _text(document, "note", 600),
            "bounds": bounds,
            "pixel_m": pixel_m,
            "archive": {
                "url": config.AERIAL_PATH + name,
                "file": name,
                "version": version,
                "sha256": digest,
                "bytes": _whole(archive, "bytes", len(MAGIC), config.AERIAL_MAX_BYTES),
                "tiles": _whole(archive, "tiles", 1, 10**7),
                "min_zoom": min_zoom,
                "max_zoom": max_zoom,
                "tile_px": archive["tile_px"],
                "format": archive["format"],
            },
            "source": {"name": _text(document["source"], "name", 200)},
        }
    except (KeyError, TypeError) as error:
        raise ValueError(f"the manifest is missing or misshapen at {error}") from error


def current(data_dir: Path) -> dict | None:
    """The manifest now published, if it is a good one and its archive is in place."""
    try:
        document = parse((data_dir / "published" / MANIFEST).read_bytes())
        in_place = data_dir / "aerial" / document["archive"]["file"]
        return document if in_place.stat().st_size == document["archive"]["bytes"] else None
    except (OSError, ValueError):
        return None


# --- Fetching -----------------------------------------------------------------------------


def open_url(address: str):
    """Open an address for reading: https, or file for a build on this machine."""
    if urlsplit(address).scheme not in ("https", "file"):
        raise ValueError(f"not an https or file address: {address}")
    request = urllib.request.Request(address, headers={"User-Agent": config.USER_AGENT})
    return urllib.request.urlopen(request, timeout=config.AERIAL_TIMEOUT_S)


def retrying(action, sleep):
    """Run action, again after a pause if the network let it down. A 404 will not improve."""
    waits = list(config.HTTP_BACKOFF_S)
    while True:
        try:
            return action()
        except (OSError, http.client.HTTPException) as error:
            code = error.code if isinstance(error, urllib.error.HTTPError) else None
            will_not_improve = code is not None and code < 500 and code != 429
            if will_not_improve or not waits:
                raise
            sleep(waits.pop(0))


def read_manifest(opener, address: str) -> dict:
    with opener(address) as response:
        body = response.read(config.AERIAL_MANIFEST_MAX_BYTES + 1)
    if len(body) > config.AERIAL_MANIFEST_MAX_BYTES:
        raise ValueError("the manifest is too long to be one")
    return parse(body)


def download(opener, address: str, part: Path, expected: int) -> str:
    """Fetch an address into a file and return its SHA-256. Stops, and raises
    ValueError, as soon as more arrives than was promised, or if less does."""
    digest = hashlib.sha256()
    size = 0
    # Opened the ordinary way so that it gets the usual permissions: nginx reads it.
    with opener(address) as response, open(part, "wb") as out:
        while chunk := response.read(CHUNK):
            size += len(chunk)
            if size > expected:
                raise ValueError(f"the archive is longer than the {expected:,} bytes promised")
            digest.update(chunk)
            out.write(chunk)
        out.flush()
        os.fsync(out.fileno())
    if size != expected:
        raise ValueError(f"the archive is {size:,} bytes, not the {expected:,} promised")
    return digest.hexdigest()


def held(path: Path, archive: dict) -> bool:
    """Whether the file at path is the archive a manifest describes, by size and SHA-256."""
    digest = hashlib.sha256()
    try:
        if path.stat().st_size != archive["bytes"]:
            return False
        with open(path, "rb") as handle:
            while chunk := handle.read(CHUNK):
                digest.update(chunk)
    except OSError:
        return False
    return digest.hexdigest() == archive["sha256"]


def fetch(data_dir: Path, address: str, opener, sleep) -> tuple[dict, bool]:
    """Bring the server's copy in step with the manifest at address.

    Returns (the manifest now published, whether a new archive was fetched). Raises if
    anything is not as it should be, having changed nothing the page reads.
    """
    store, published = data_dir / "aerial", data_dir / "published"
    wanted = retrying(lambda: read_manifest(opener, address), sleep)
    archive = wanted["archive"]
    final = store / archive["file"]
    have = current(data_dir)
    fetched = False
    # The file itself is looked at, not what was published last: one that has gone or been
    # damaged is fetched again, and one still here from before is used as it is.
    if not held(final, archive):
        room = shutil.disk_usage(store).free - archive["bytes"]
        if room < config.AERIAL_KEEP_FREE_BYTES:
            raise OSError(f"not enough room on the disk for {archive['bytes']:,} bytes more")
        part = store / f".{archive['file']}.part"
        try:
            source = urljoin(address, archive["file"])
            digest = retrying(lambda: download(opener, source, part, archive["bytes"]), sleep)
            if digest != archive["sha256"]:
                raise ValueError("the archive's SHA-256 is not the one in the manifest")
            with open(part, "rb") as handle:
                if handle.read(len(MAGIC)) != MAGIC:
                    raise ValueError("the archive is not a PMTiles archive")
            os.replace(part, final)
            fetched = True
        finally:
            part.unlink(missing_ok=True)
    # The manifest goes last: the page is never told of an archive that is not there.
    if wanted != have:
        write_json(published / MANIFEST, wanted)
    # Keep the one before as well, for a page opened before the change, and no others.
    keep = {final.name} | ({have["archive"]["file"]} if have else set())
    for other in store.glob("aerial_*.pmtiles"):
        if other.name not in keep:
            other.unlink(missing_ok=True)
    return wanted, fetched


def _state(data_dir: Path) -> dict:
    try:
        state = json.loads((data_dir / "cache" / STATE).read_text())
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def run(data_dir: Path, opener=open_url, now=None, sleep=time.sleep) -> int:
    """The `breamfish aerial` command. Returns the process exit code.

    0 when the server's copy is the one the cluster publishes, or when no address is
    configured; 1 when the check or the fetch failed and things were left as they were.
    """
    address = url()
    if address is None:
        log(f"aerial: {config.AERIAL_ENV} is not set, so there is nothing to fetch")
        return 0
    now = now or datetime.now(UTC)
    for folder in ("aerial", "published", "cache"):
        (data_dir / folder).mkdir(parents=True, exist_ok=True)
    state = _state(data_dir)
    try:
        manifest, fetched = fetch(data_dir, address, opener, sleep)
    except Exception as error:  # whatever went wrong, the answer is the same: keep the last good
        first_line = (str(error).splitlines() or [""])[0]
        message = f"fetch failed ({type(error).__name__}: {first_line})"[:200]
        log(f"aerial: {message}; the last good archive, if any, is left as it was")
        code = 1
    else:
        archive = manifest["archive"]
        if fetched or state.get("version") != archive["version"]:
            state = {"version": archive["version"], "fetched_at": iso_second(now)}
        what = "fetched" if fetched else "already here"
        log(f"aerial: ok, {archive['file']} ({archive['bytes']:,} bytes) {what}")
        message, code = "", 0
    state = state | {"checked_at": iso_second(now), "message": message}
    write_atomic(data_dir / "cache" / STATE, (json.dumps(state) + "\n").encode())
    return code


def status(data_dir: Path) -> dict | None:
    """For status.json, in the shape of a fetch result; None when no address is configured.

    The hourly refresh reads what the daily command left. A good archive whose last
    check failed is reported as stale; no archive at all as not ok.
    """
    if url() is None:
        return None
    state = _state(data_dir)
    have = current(data_dir)
    message = str(state.get("message") or "")
    if have is None:
        message = message or "no archive has been fetched yet"
        return {"data": None, "fetched_at": None, "stale": False, "message": message}
    try:
        fetched_at = datetime.fromisoformat(state["fetched_at"])
    except (KeyError, TypeError, ValueError):
        # No note of it: the archive's own date will do.
        in_place = data_dir / "aerial" / have["archive"]["file"]
        fetched_at = datetime.fromtimestamp(in_place.stat().st_mtime, UTC)
    return {"data": have, "fetched_at": fetched_at, "stale": bool(message), "message": message}
