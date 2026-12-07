from datetime import timezone

import pytest

from quakes import usgs
from quakes.mapping import GROUPS, level_for_magnitude, position_for_plate
from quakes.plates import all_codes, plate_at


def test_every_plate_has_exactly_one_group():
    grouped = [c for _, _, codes in GROUPS for c in codes]
    assert len(grouped) == len(set(grouped)), "a plate is in two groups"
    assert set(grouped) == all_codes()
    assert len(GROUPS) == 7


@pytest.mark.parametrize(
    ("lon", "lat", "code"),
    [
        (-155.5, 19.4, "PA"),  # Hawaii
        (-118.5, 33.84, "PA"),  # Manhattan Beach, west of the San Andreas
        (-104.9, 39.7, "NA"),  # Denver
        (-70.6, -33.4, "SA"),  # Santiago
        (2.35, 48.85, "EU"),  # Paris
        (3.4, 6.5, "AF"),  # Lagos
        (133.0, -25.0, "AU"),  # central Australia
        (77.2, 28.6, "IN"),  # Delhi
        (0.0, -85.0, "AN"),  # near the South Pole
        (-178.2, -32.3, "KE"),  # Kermadec
        (179.9, 51.5, "NA"),  # Aleutians just west of the antimeridian
        (-180.1, 51.5, "NA"),  # longitude out of range wraps
    ],
)
def test_plate_at_known_places(lon, lat, code):
    assert plate_at(lon, lat)[0] == code


@pytest.mark.parametrize(
    ("lon", "lat", "position"),
    [(-155.5, 19.4, 6), (139.7, 35.7, 0), (-178.2, -32.3, 4), (-71.0, -20.0, 2), (40.0, 9.0, 5)],
)
def test_positions(lon, lat, position):
    assert position_for_plate(plate_at(lon, lat)[0]) == position


def test_level_scale():
    assert level_for_magnitude(2.5, 2.5) == 30
    assert level_for_magnitude(7.0, 2.5) == 100
    assert level_for_magnitude(4.75, 2.5) == 65
    assert level_for_magnitude(1.0, 2.5) == 30  # clamped below
    assert level_for_magnitude(9.1, 2.5) == 100  # clamped above
    assert level_for_magnitude(-0.5, 0.0) == 30


def test_parse_feed():
    doc = {
        "features": [
            {
                "id": "b",
                "properties": {"mag": 4.6, "place": "Japan", "time": 2_000, "magType": "mb", "ids": ",b,x,", "tsunami": 0},
                "geometry": {"coordinates": [130.0, 29.3, 74.4]},
            },
            {
                "id": "a",
                "properties": {"mag": 2.6, "place": "Alaska", "time": 1_000, "magType": "ml", "ids": None},
                "geometry": {"coordinates": [-149.8, 62.3]},
            },
            {"id": "c", "properties": {"mag": None, "time": 3_000}, "geometry": {"coordinates": [0, 0, 0]}},
        ]
    }
    qs = usgs.parse(doc)
    assert [q.id for q in qs] == ["a", "b"]  # sorted by time, magnitude-less dropped
    assert qs[1].ids == {"b", "x"}
    assert qs[0].depth_km == 0.0
    assert qs[0].time.tzinfo is timezone.utc


def test_duration_scale():
    from quakes.mapping import duration_for_magnitude

    assert duration_for_magnitude(2.5, 2.5) == pytest.approx(0.8)
    assert duration_for_magnitude(8.0, 2.5) == pytest.approx(3.0)


def test_player_envelope_and_queue():
    from hepta_common import Player, Pulse, envelope

    assert envelope(-0.1, 1.0) == 0.0 and envelope(1.0, 1.0) == 0.0
    assert envelope(0.5, 1.0) == 1.0  # hold
    assert 0 < envelope(0.02, 1.0) < 1  # rising

    p = Player(speedup_per_queued=0.0)
    p.add(Pulse(2, 60, 1.0))
    p.add(Pulse(6, 90, 1.0))
    assert p.frame(0.0) == (0, 0, 0, 0, 0, 0, 0)  # starts at zero, rises
    assert p.frame(0.5) == (0, 0, 60, 0, 0, 0, 0)  # one position at a time
    assert p.frame(1.0)[6] == 0 and p.current.position == 6  # next one takes over
    assert p.frame(1.5) == (0, 0, 0, 0, 0, 0, 90)
    assert p.frame(2.0) == (0,) * 7 and p.current is None


def test_player_speeds_up_when_queue_is_long():
    from hepta_common import Player, Pulse

    p = Player(speedup_per_queued=0.5)
    for _ in range(5):
        p.add(Pulse(0, 50, 2.0))
    p.frame(0.0)
    assert p.current.duration_s == pytest.approx(2.0 / 3.0)  # 4 waiting -> 1 + 0.5*4


def test_web_serves_mapping_tables_and_files():
    import json

    from quakes import web

    cfg = json.loads(web.groups_json())
    assert [g["label"] for g in cfg["groups"]] == ["EU", "NA", "SA", "AN", "AU", "AF", "PA"]
    assert {c for g in cfg["groups"] for c in g["codes"]} == all_codes()
    assert cfg["feed_floor"]["4.5"] == 4.5 and cfg["level_min"] == 30
    for name in ("index.html", "style.css", "main.js", "model.js", "board.js", "view.js", "timeline.js", "theme.js", "countries.json"):
        assert web.STATIC.joinpath(name).is_file(), name
    countries = json.loads(web.STATIC.joinpath("countries.json").read_text(encoding="utf-8"))
    assert countries["japan"] == "JP" and countries["alaska"] == "US" and countries["fiji"] == "FJ"
    assert web.Handler.extensions_map[".js"].startswith("text/javascript")


def test_player_hold_until_next():
    from hepta_common import Player, Pulse

    p = Player(speedup_per_queued=0.0)
    p.add(Pulse(1, 50, 0.5, hold_s=8.0))
    p.frame(0.0)
    assert p.frame(5.0) == (0, 50, 0, 0, 0, 0, 0)  # still on long after duration_s
    p.add(Pulse(3, 70, 0.5, hold_s=8.0))
    assert p.frame(5.01)[1] == 0 and p.current.position == 3  # replaced at once, no fade
    assert p.frame(5.5)[3] == 70
    assert p.frame(13.01) == (0,) * 7  # nothing came: off after hold_s


def test_player_hold_respects_minimum():
    from hepta_common import Player, Pulse

    p = Player(speedup_per_queued=0.0)
    p.add(Pulse(1, 50, 0.5, hold_s=8.0))
    p.frame(0.0)
    p.add(Pulse(3, 70, 0.5, hold_s=8.0))
    assert p.current.position == 1 and p.frame(0.3)[1] == 50  # shown for at least duration_s
    p.frame(0.5)
    assert p.current.position == 3
