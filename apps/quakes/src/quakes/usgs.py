"""USGS real-time earthquake GeoJSON feeds.

https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php -- free, no key, regenerated
about once a minute. Feeds are named <magnitude>_<window>.geojson.
"""

import json
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone

BASE = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary"
MAGNITUDES = ("significant", "4.5", "2.5", "1.0", "all")
WINDOWS = ("hour", "day", "week", "month")
USER_AGENT = "hepta-quakes/0.1"

# The lowest magnitude each feed contains, used as the 30 % end of the level scale.
# "significant" is chosen by impact, not magnitude; 4.5 is a practical floor.
FEED_FLOOR = {"significant": 4.5, "4.5": 4.5, "2.5": 2.5, "1.0": 1.0, "all": 0.0}


@dataclass(frozen=True)
class Quake:
    id: str
    ids: frozenset[str]  # USGS merges events from several networks; any of these may reappear
    time: datetime
    mag: float
    mag_type: str
    place: str
    lon: float
    lat: float
    depth_km: float
    url: str
    tsunami: bool


def feed_url(magnitude: str, window: str) -> str:
    if magnitude not in MAGNITUDES or window not in WINDOWS:
        raise ValueError(f"no feed {magnitude}_{window}")
    return f"{BASE}/{magnitude}_{window}.geojson"


def parse(doc: dict) -> list[Quake]:
    """Quakes in a feed document, oldest first. Events without a magnitude are skipped."""
    quakes = []
    for f in doc["features"]:
        p = f["properties"]
        if p.get("mag") is None or f.get("geometry") is None:
            continue
        lon, lat, depth = (f["geometry"]["coordinates"] + [0.0])[:3]
        ids = frozenset(i for i in (p.get("ids") or "").split(",") if i) | {f["id"]}
        quakes.append(
            Quake(
                id=f["id"],
                ids=ids,
                time=datetime.fromtimestamp(p["time"] / 1000, tz=timezone.utc),
                mag=float(p["mag"]),
                mag_type=p.get("magType") or "",
                place=p.get("place") or "",
                lon=float(lon),
                lat=float(lat),
                depth_km=float(depth or 0.0),
                url=p.get("url") or "",
                tsunami=bool(p.get("tsunami")),
            )
        )
    quakes.sort(key=lambda q: q.time)
    return quakes


def fetch(magnitude: str, window: str, timeout: float = 20.0) -> list[Quake]:
    req = urllib.request.Request(feed_url(magnitude, window), headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return parse(json.load(resp))
