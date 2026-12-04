"""Command line: `breamfish refresh`, `breamfish aerial` (each with `--data-dir DIR`) and
`breamfish version`."""

import argparse
import os
from functools import partial
from pathlib import Path

from breamfish import __version__, aerial, refresh
from breamfish.sources import fetch


def data_dir_from(option: Path | None) -> Path:
    """--data-dir wins, then $BREAMFISH_DATA_DIR, then ./data."""
    return option or Path(os.environ.get("BREAMFISH_DATA_DIR") or "data")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="breamfish", description="Fishing-conditions data pipeline for Bream Bay."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    refresh_parser = commands.add_parser(
        "refresh", help="fetch the sources and publish conditions.json and status.json"
    )
    refresh_parser.add_argument(
        "--data-dir", type=Path, help="where cache/ and published/ live (default: ./data)"
    )
    aerial_parser = commands.add_parser(
        "aerial", help="fetch the aerial photo's tile archive if the cluster has a newer one"
    )
    aerial_parser.add_argument(
        "--data-dir", type=Path, help="where aerial/, cache/ and published/ live (default: ./data)"
    )
    commands.add_parser("version", help="print the version")
    args = parser.parse_args(argv)

    if args.command == "version":
        print(__version__)
        return 0
    if args.command == "aerial":
        return aerial.run(data_dir_from(args.data_dir))

    with fetch.make_client() as client:
        return refresh.run(data_dir_from(args.data_dir), partial(fetch.http_get, client))
