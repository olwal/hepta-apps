"""Which tectonic plate a point is on, using Peter Bird's PB2002 model (52 plates).

Data: data/pb2002_plates.json from https://github.com/fraxen/tectonicplates
(ODC-By 1.0; credit Hugo Ahlenius, Nordpil and Peter Bird). Polygons crossing the
antimeridian are already split there, so plain lon/lat point-in-polygon works.

Pure Python: ~54 polygons and a few lookups a minute don't need shapely.
"""

import json
import math
from dataclasses import dataclass
from functools import cache
from importlib.resources import files


@dataclass(frozen=True)
class Plate:
    code: str
    name: str
    rings: tuple[tuple[tuple[float, float], ...], ...]  # exterior + holes, as (lon, lat)
    bbox: tuple[float, float, float, float]  # min lon, min lat, max lon, max lat


def _polygons(geometry: dict) -> list[list]:
    if geometry["type"] == "Polygon":
        return [geometry["coordinates"]]
    if geometry["type"] == "MultiPolygon":
        return geometry["coordinates"]
    raise ValueError(f"unexpected geometry {geometry['type']}")


@cache
def _load() -> tuple[Plate, ...]:
    raw = json.loads(files("quakes").joinpath("data/pb2002_plates.json").read_text("utf-8"))
    plates = []
    for feature in raw["features"]:
        props = feature["properties"]
        for polygon in _polygons(feature["geometry"]):
            rings = tuple(tuple((float(p[0]), float(p[1])) for p in ring) for ring in polygon)
            lons = [p[0] for p in rings[0]]
            lats = [p[1] for p in rings[0]]
            plates.append(
                Plate(props["Code"], props["PlateName"], rings, (min(lons), min(lats), max(lons), max(lats)))
            )
    return tuple(plates)


def _inside(lon: float, lat: float, rings) -> bool:
    """Even-odd ray cast over all rings, so holes count as outside."""
    inside = False
    for ring in rings:
        n = len(ring)
        for i in range(n):
            x1, y1 = ring[i]
            x2, y2 = ring[(i + 1) % n]
            if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
                inside = not inside
    return inside


def _distance_deg(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Great-circle angle in degrees."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    c = math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def plate_at(lon: float, lat: float) -> tuple[str, str]:
    """(code, name) of the plate containing the point.

    Points exactly on a boundary or in a sliver gap fall back to the plate with the
    nearest boundary vertex.
    """
    lon = ((lon + 180.0) % 360.0) - 180.0
    plates = _load()
    for plate in plates:
        x0, y0, x1, y1 = plate.bbox
        if x0 <= lon <= x1 and y0 <= lat <= y1 and _inside(lon, lat, plate.rings):
            return plate.code, plate.name
    nearest = min(
        plates,
        key=lambda pl: min(_distance_deg(lon, lat, x, y) for x, y in pl.rings[0]),
    )
    return nearest.code, nearest.name


def all_plates() -> tuple[Plate, ...]:
    """Every plate polygon (a plate split at the antimeridian appears twice)."""
    return _load()


def all_codes() -> set[str]:
    return {p.code for p in _load()}
