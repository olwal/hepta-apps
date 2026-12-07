"""The page's logic (hello.js) run in V8 via mini-racer, plus the static files being there.

Only the pure parts are covered: CSV parsing and guessing, value mapping, the safety
limits of the Pulser and the Board's send(). Drawing and the DOM are not.
"""

import json
from importlib.resources import files

import pytest

STATIC = files("hello").joinpath("static")


def test_static_files():
    for name in ["index.html", "hello.js", "sample.csv"]:
        assert STATIC.joinpath(name).is_file(), name
    html = STATIC.joinpath("index.html").read_text(encoding="utf-8")
    assert '<script src="hello.js">' in html  # a plain script: the page works from disk too


py_mini_racer = pytest.importorskip("py_mini_racer")


@pytest.fixture
def v8():
    ctx = py_mini_racer.MiniRacer()
    ctx.eval(STATIC.joinpath("hello.js").read_text(encoding="utf-8").replace('"use strict";', ""))
    return ctx


def run(ctx, js):
    return json.loads(ctx.eval(f"JSON.stringify((() => {{ {js} }})())"))


def test_parse_csv_delimiters_quotes_header(v8):
    text = 'when;"site, name";val\r\n2024-01-01 10:00;"a ""b""";1,5\n\n2024-01-01 11:00;c;2\n'
    r = run(v8, f"return {{ a: parseCSV({json.dumps(text)}), b: parseCSV({json.dumps('1,2' + chr(10) + '3,4')}) }};")
    assert r["a"]["header"] == ["when", "site, name", "val"]
    assert r["a"]["rows"] == [["2024-01-01 10:00", 'a "b"', "1,5"], ["2024-01-01 11:00", "c", "2"]]
    assert r["b"] == {"header": ["column 1", "column 2"], "rows": [["1", "2"], ["3", "4"]]}


def test_guess_columns(v8):
    sample = STATIC.joinpath("sample.csv").read_text(encoding="utf-8")
    r = run(
        v8,
        f"""
  return [
    guessColumns(parseCSV({json.dumps(sample)})),
    guessColumns(parseCSV("id,reading,t_s\\n9,0.5,0\\n3,0.7,1.5\\n5,0.1,3\\n")),   // time by name, value by content
    guessColumns(parseCSV("4,10\\n5,30\\n6,20\\n")),                              // no header: rising = time
    guessColumns(parseCSV("magnet,magnitude\\n3,5.1\\n9,4.2\\n")),                // 9 isn't a magnet
  ];
""",
    )
    assert r[0] == {"time": 0, "value": 2, "magnet": 1}
    assert r[1] == {"time": 2, "value": 0, "magnet": -1}
    assert r[2] == {"time": 0, "value": 1, "magnet": -1}
    assert r[3]["magnet"] == -1 and r[3]["value"] == 1


def test_build_spikes_maps_and_skips(v8):
    r = run(
        v8,
        """
  const table = parseCSV("t,v,m\\n3,10,1\\n1,0,2\\n2,5,6\\nx,5,1\\n4,,1\\n5,1e9,7\\n6,-50,0\\n");
  const { spikes, skipped } = buildSpikes(table, { time: 0, value: 1, magnet: 2 }, { inMin: 0, inMax: 10, outMin: 30, outMax: 100 });
  const rot = buildSpikes(table, { time: -1, value: 1, magnet: -1 }, { inMin: 0, inMax: 10, outMin: 30, outMax: 100 });
  const wild = buildSpikes(table, { time: 0, value: 1, magnet: -1 }, { inMin: 0, inMax: 10, outMin: -40, outMax: 900 });
  return { spikes, skipped, rotPos: rot.spikes.map((s) => s.pos), wild: wild.spikes.map((s) => s.level) };
""",
    )
    assert [(s["t"], s["pos"], s["level"]) for s in r["spikes"]] == [(1, 2, 30), (2, 6, 65), (3, 1, 100), (6, 0, 30)]
    assert r["skipped"] == 3  # bad time, empty value, magnet 7
    assert r["rotPos"] == [0, 1, 2, 3, 4, 5]  # row number as time, magnets in turn
    assert all(0 <= v <= 100 for v in r["wild"])  # strength range clamped to 0..100


def test_pulser_gap_and_limits(v8):
    r = run(
        v8,
        """
  const sent = [];
  const p = new Pulser((levels, hold) => sent.push([levels, hold]));
  p.request(2, 250); p.tick(0);          // level capped at 100
  p.request(3, 50); p.tick(500);         // too soon: waits
  p.request(4, 60); p.tick(999);         // still too soon; replaces the waiting one
  p.tick(1000);                          // now
  p.request(9, 50); p.request(1, NaN); p.tick(5000);   // no such magnet, no level: nothing
  return { sent, peak: p.frame(1400), after: p.frame(1900) };
""",
    )
    assert r["sent"] == [[[0, 0, 100, 0, 0, 0, 0], 800], [[0, 0, 0, 0, 60, 0, 0], 800]]
    assert r["peak"] == [0, 0, 0, 0, 60, 0, 0]
    assert r["after"] == [0] * 7


def test_board_send_clamps(v8):
    r = run(
        v8,
        """
  const b = new Board(() => {});
  b.state = "ok"; b.busy = true;          // keep flush() from running: only look at what it would send
  b.send([150, -3, NaN, 40.4, 0, 0, 0], 99999);
  return b.pending;
""",
    )
    assert r == {"levels": [100, 0, 0, 40, 0, 0, 0], "holdMs": 2000}
