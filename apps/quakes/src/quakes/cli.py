"""Print live earthquakes and the 7-level frame each one becomes.

    uv run quakes                       # replay the past day in 60 s, then follow live
    uv run quakes --min-mag 4.5 --replay week --replay-seconds 120
    uv run quakes --replay none         # live only
"""

import argparse
import sys
from datetime import datetime, timezone

from hepta_common import format_frame, format_header, single

from quakes import source, usgs
from quakes.mapping import GROUPS, LABELS, Assignment

INDENT = " " * 6


def add_feed_args(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--min-mag", choices=usgs.MAGNITUDES, default="2.5", help="USGS feed (default 2.5)")
    ap.add_argument("--replay", choices=("none", *usgs.WINDOWS), default="day", help="backlog to replay first (default day)")
    ap.add_argument("--replay-seconds", type=float, default=60.0, help="replay duration (default 60)")
    ap.add_argument("--poll", type=float, default=60.0, help="seconds between live polls (default 60; USGS updates ~1/min)")


def ago(t: datetime) -> str:
    s = (datetime.now(timezone.utc) - t).total_seconds()
    if s < 3600:
        return f"{s / 60:.0f} min ago"
    if s < 86400:
        return f"{s / 3600:.1f} h ago"
    return f"{s / 86400:.1f} d ago"


def print_event(quake: usgs.Quake, a: Assignment) -> None:
    flags = "  TSUNAMI" if quake.tsunami else ""
    print(
        f"{quake.time:%Y-%m-%d %H:%M:%S}Z ({ago(quake.time)})  "
        f"M{quake.mag:.1f} {quake.mag_type:<3} {quake.depth_km:5.0f} km deep  "
        f"{quake.place}  [{quake.lat:.2f}, {quake.lon:.2f}]{flags}"
    )
    group = GROUPS[a.position]
    print(
        f"{INDENT}{format_frame(single(a.position, a.level))}    "
        f"pos {a.position} {group[0]} {group[1]}  <- {a.plate_code} {a.plate_name} plate  ({a.duration_s:.1f} s)"
    )


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="quakes", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_feed_args(ap)
    args = ap.parse_args(argv)

    # Place names are UTF-8: don't die on a cp1252 pipe. Flush per line so piped output is live.
    sys.stdout.reconfigure(errors="replace", line_buffering=True)
    print(f"USGS M{args.min_mag} feed; M{usgs.FEED_FLOOR[args.min_mag]:g} -> 30 %, M7+ -> 100 %")
    print(f"{INDENT}{format_header(LABELS)}    (positions 0..6, level %)")
    try:
        for item in source.stream(args.min_mag, args.replay, args.replay_seconds, args.poll,
                                  status=lambda s: print(f"-- {s}")):
            print_event(item.quake, item.assignment)
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()
