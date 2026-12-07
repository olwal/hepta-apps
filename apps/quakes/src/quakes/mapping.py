"""Quake -> (position, level).

Position: the 7 major plates, laid out as a Pacific-centred world map seen on the hexagon
(Asia/Australia to the west of the Pacific, the Americas to the east):

         Eurasian      North American
    African      PACIFIC      South American
         Indo-Austr.   Antarctic

PB2002's 45 minor plates join the major plate next to them on that map, so a magnet
reads as a region (e.g. Japan's Okhotsk/Philippine Sea plates light Eurasian, Tonga
and Kermadec light Indo-Australian, Nazca lights South American).

Level: linear in magnitude, which is already a log scale (each step is ~32x the energy),
from 30 % at the feed's floor (where the fluid starts to move) to 100 % at M7+.
"""

from dataclasses import dataclass

GROUPS: tuple[tuple[str, str, frozenset[str]], ...] = (
    # (short label, name, PB2002 codes) -- index = board position 0..6
    ("EU", "Eurasian", frozenset("EU AM YA SU OK ON PS MA BU AS AT MS".split())),
    ("NA", "North American", frozenset("NA JF RI CO CA PM".split())),
    ("SA", "South American", frozenset("SA NZ ND AP SC SW SL".split())),
    ("AN", "Antarctic", frozenset("AN".split())),
    ("AU", "Indo-Australian", frozenset("AU IN BH BS TI MO WL SB SS NB MN NH CL CR KE TO NI FT BR".split())),
    ("AF", "African", frozenset("AF SO AR".split())),
    ("PA", "Pacific", frozenset("PA GP EA JZ".split())),
)
LABELS = tuple(g[0] for g in GROUPS)

_POSITION_OF = {code: pos for pos, (_, _, codes) in enumerate(GROUPS) for code in codes}

LEVEL_MIN, LEVEL_MAX = 30, 100
DURATION_MIN_S, DURATION_MAX_S = 0.8, 3.0
MAG_MAX = 7.0


def position_for_plate(code: str) -> int:
    return _POSITION_OF[code]


def _scale(mag: float, mag_min: float, mag_max: float) -> float:
    if mag_max <= mag_min:
        raise ValueError("mag_max must be above mag_min")
    return max(0.0, min(1.0, (mag - mag_min) / (mag_max - mag_min)))


def level_for_magnitude(mag: float, mag_min: float, mag_max: float = MAG_MAX) -> int:
    """mag_min -> 30, mag_max -> 100, linear between, clamped."""
    return round(LEVEL_MIN + _scale(mag, mag_min, mag_max) * (LEVEL_MAX - LEVEL_MIN))


def duration_for_magnitude(mag: float, mag_min: float, mag_max: float = MAG_MAX) -> float:
    """Bigger quakes hold longer as well as pull harder: 0.8 s at the floor, 3 s at M7+."""
    return DURATION_MIN_S + _scale(mag, mag_min, mag_max) * (DURATION_MAX_S - DURATION_MIN_S)


@dataclass(frozen=True)
class Assignment:
    """Where and how hard one quake drives the hexagon."""

    position: int
    level: int
    duration_s: float
    plate_code: str
    plate_name: str
