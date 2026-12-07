"""The page's JavaScript logic, run in V8 (mini-racer): seeking, shortcuts, the player.

The modules are loaded as plain scripts (import/export lines removed), with the few
browser globals they touch stubbed. Drawing and DOM code is not covered here.
"""

import json
import re
from importlib.resources import files

import pytest

py_mini_racer = pytest.importorskip("py_mini_racer")

STATIC = files("quakes").joinpath("static")


def script(name: str) -> str:
    src = STATIC.joinpath(name).read_text(encoding="utf-8")
    src = re.sub(r"^import .*?;\s*$", "", src, flags=re.M | re.S)
    return re.sub(r"^export ", "", src, flags=re.M)


@pytest.fixture
def v8():
    ctx = py_mini_racer.MiniRacer()
    ctx.eval("var NOW = 1e12; Date.now = () => NOW; var CONFIG = { feed_floor: { '4.5': 4.5 } };")
    ctx.eval(script("model.js").replace("let CONFIG", "var CONFIG_UNUSED"))
    ctx.eval(script("keys.js"))
    ctx.eval("assign = (q) => ({ position: q.pos || 0, level: 50, durationS: 1 });")
    return ctx


def run(ctx, js):
    return json.loads(ctx.eval(f"JSON.stringify((() => {{ {js} }})())"))


SETUP = """
  const H = 3600e3;
  const Q = (id, t) => ({ id, ids: new Set([id]), time: new Date(t), mag: 5 });
  const got = [];
  const s = new Source({ minMag: "4.5", replay: "day", replaySeconds: 60, pollS: 60 }, { onItem: (it) => got.push(it.quake.id) });
  s.add([Q("a", NOW - 20 * H), Q("b", NOW - 2 * H)], true);
  s.start = NOW - 24 * H; s.pos = s.start; s.phase = "replay";
"""


def test_step_clamps_to_start_and_live(v8):
    r = run(
        v8,
        SETUP
        + """
  const out = {};
  out.backAtStart = [s.step(-10e3), s.pos === s.start];        // ← at the start: stays at the start
  s.seek(s.start + 4e3); s.step(-10e3); out.nearStart = s.pos === s.start;  // ← near the start: to the start
  s.seek(NOW - 10 * H); s.step(10e3); out.forward = s.pos === NOW - 6 * H;  // 10 s at 1440x = 4 h
  s.goLive(); out.fwdAtLive = s.step(10e3);                       // → at live: nothing
  out.liveBefore = s.phase;
  s.step(-10e3); out.afterBack = [s.phase, s.pos === NOW - 10e3]; // ← from live: 10 s, leaves live
  s.seek(NOW - H); s.step(10e3); out.clampLive = [s.pos === NOW, s.phase];  // 4 h forward: stops at live
  return out;
""",
    )
    assert r["backAtStart"] == [True, True]
    assert r["nearStart"] and r["forward"]
    assert r["fwdAtLive"] is False and r["liveBefore"] == "live"
    assert r["afterBack"] == ["replay", True]
    assert r["clampLive"] == [True, "live"]


def test_playback_seek_and_pause(v8):
    r = run(
        v8,
        SETUP
        + """
  const out = {};
  out.rate = s.rate;
  s.update(9); out.early = [...got];                 // 9 s at 1440x: 3.6 h, before a
  s.update(1); out.a = [...got];                     // reaches a (-20 h)
  s.setPaused(true); const p = s.pos; s.update(5); out.paused = s.pos === p;
  s.setPaused(false); s.seek(NOW - H); out.skipped = [...got];   // seeking plays nothing in between
  out.focus = s.lastBefore().quake.id;
  s.seek(-Infinity); s.update(100); out.rewound = [...got]; out.phase = s.phase;
  return out;
""",
    )
    assert r["rate"] == 1440
    assert r["early"] == [] and r["a"] == ["a"]
    assert r["paused"] and r["skipped"] == ["a"] and r["focus"] == "b"
    assert r["rewound"] == ["a", "a", "b"] and r["phase"] == "live"


@pytest.mark.parametrize(
    ("key", "mods", "target", "expected"),
    [
        (" ", {}, "other", {"action": "playpause"}),
        ("Enter", {}, "other", None),
        ("End", {}, "other", {"action": "live"}),
        ("Home", {}, "other", {"action": "start"}),
        ("ArrowLeft", {}, "other", {"action": "step", "ms": -10000}),
        ("ArrowRight", {}, "control", {"action": "step", "ms": 10000}),
        ("3", {}, "other", {"action": "test", "position": 3}),
        ("7", {}, "other", None),
        (" ", {}, "typing", None),  # typing in a field
        ("ArrowLeft", {}, "typing", None),
        (" ", {}, "control", None),  # a focused button keeps Space and Enter
        ("End", {}, "control", {"action": "live"}),
        ("ArrowLeft", {"alt": True}, "other", None),  # browser back
        ("Home", {"ctrl": True}, "other", None),
        ("ArrowRight", {"meta": True}, "other", None),
    ],
)
def test_shortcuts(v8, key, mods, target, expected):
    assert run(v8, f"return shortcutFor({json.dumps(key)}, {json.dumps(mods)}, {json.dumps(target)});") == expected


def test_player_holds_until_next(v8):
    r = run(
        v8,
        """
  const p = new Player(0);
  p.add({ position: 1, level: 50, durationS: 0.5, holdS: 8 }); p.frame(0);
  const held = p.frame(5);
  p.add({ position: 3, level: 70, durationS: 0.5, holdS: 8 });
  const switched = p.frame(5.01)[1];
  return { held, switched, next: p.current.position, off: p.frame(13.6) };
""",
    )
    assert r["held"] == [0, 50, 0, 0, 0, 0, 0]
    assert r["switched"] == 0 and r["next"] == 3
    assert r["off"] == [0, 0, 0, 0, 0, 0, 0]


def test_level_range(v8):
    r = run(
        v8,
        """
  CONFIG.level_min = 30; CONFIG.level_max = 100;
  const out = { def: [levelFor(0), levelFor(1)] };    // unset: the Python side's 30..100
  setLevelRange(100, 100); out.flat = [levelFor(0), levelFor(0.5), levelFor(1)];
  setLevelRange(40, 80); out.ranged = [levelFor(0), levelFor(0.5), levelFor(1)];
  return out;
""",
    )
    assert r["def"] == [30, 100]
    assert r["flat"] == [100, 100, 100]
    assert r["ranged"] == [40, 60, 80]
