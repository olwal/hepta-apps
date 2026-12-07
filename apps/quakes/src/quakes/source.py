"""Quakes in time: replay a past window compressed, then follow the live feed.

A blocking generator (it sleeps between items), shared by the console and the screen
version; the screen runs it on a background thread.
"""

import time
import urllib.error
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from quakes import usgs
from quakes.mapping import Assignment, duration_for_magnitude, level_for_magnitude, position_for_plate
from quakes.plates import plate_at


@dataclass(frozen=True)
class Item:
    quake: usgs.Quake
    assignment: Assignment
    replayed: bool  # from the startup backlog, not new since we started


def assign(quake: usgs.Quake, mag_floor: float) -> Assignment:
    code, name = plate_at(quake.lon, quake.lat)
    return Assignment(
        position_for_plate(code),
        level_for_magnitude(quake.mag, mag_floor),
        duration_for_magnitude(quake.mag, mag_floor),
        code,
        name,
    )


def stream(
    min_mag: str,
    replay: str,
    replay_seconds: float,
    poll_s: float,
    status: Callable[[str], None] = print,
    sleep: Callable[[float], None] = time.sleep,
) -> Iterator[Item]:
    floor = usgs.FEED_FLOOR[min_mag]
    seen: set[str] = set()

    if replay != "none":
        backlog = usgs.fetch(min_mag, replay)  # fail loudly: likely no network at all
        for q in backlog:
            seen |= q.ids
        status(f"replaying past {replay}: {len(backlog)} quakes in {replay_seconds:g} s")
        if backlog:
            t0 = backlog[0].time
            span = max((backlog[-1].time - t0).total_seconds(), 1.0)
            start = time.monotonic()
            for q in backlog:
                due = start + (q.time - t0).total_seconds() / span * replay_seconds
                sleep(max(0.0, due - time.monotonic()))
                yield Item(q, assign(q, floor), replayed=True)

    status(f"live: polling every {poll_s:g} s")
    while True:
        try:
            fresh = [q for q in usgs.fetch(min_mag, "hour") if not (q.ids & seen)]
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            status(f"fetch failed: {e}; retrying")
            fresh = []
        for q in fresh:
            seen |= q.ids
            yield Item(q, assign(q, floor), replayed=False)
        sleep(poll_s)
