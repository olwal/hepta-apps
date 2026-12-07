// Wiring: controls, the feed source, the player, the board, the canvases and the text panel.
// URL parameters (all optional): ?board=hepta.local&mag=4.5&replay=week&replay_s=120
//
// Time: the Source holds the quakes and a playhead that runs through the past window
// sped up, then follows the clock live. Pause, Start and Live move it; so does a click
// on the timeline. Each quake the playhead passes goes to the player, and from there to
// the drawing and the board.

import { Board } from "./board.js";
import { MAGNITUDES, Player, Source, WINDOWS, config, lengthS, levelRange, loadData, positionForPlate, setLevelRange, windowMs } from "./model.js";
import { shortcutFor, targetKind } from "./keys.js";
import { Timeline, ago } from "./timeline.js";
import { PALETTES, T, setTheme } from "./theme.js";
import { Blob, HEX_SIZE, Ripple, WorldMap, drawHex, hitTest } from "./view.js";

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const REPLAY_MIN_S = 0.5; // playback: least time a quake shows ...
const REPLAY_HOLD_S = 8; // ... and the longest it stays on waiting for the next (board thermal cap: 10 s)

// DOM helper: text only, never HTML (place names come from the network)
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
const clock = (d) => d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });

// Canvas text uses Inter: wait briefly for it, but never block on the network.
await Promise.race([
  Promise.all(["600 11px Inter", "500 10px Inter", "700 11px Inter"].map((f) => document.fonts.load(f))),
  new Promise((r) => setTimeout(r, 1500)),
]);

const [{ plates }, countries] = await Promise.all([
  loadData(),
  fetch("countries.json").then((r) => (r.ok ? r.json() : {})).catch(() => ({})),
]);
const cfg = config();
const names = cfg.groups.map((gr) => gr.name);

let source = null; // the running feed (replaced on Replay)

const state = {
  focus: null, // the latest quake played: shown until the next one
  ripples: [],
  blobs: [0, 1, 2, 3, 4, 5, 6].map((p) => new Blob(p)),
  floor: 4.5,
  hover: -1,
  miniHover: -1,
};

// ---- canvases ------------------------------------------------------------------------

const hex = $("hex");
const hexG = hex.getContext("2d");
const mapCanvas = $("map");
const mapG = mapCanvas.getContext("2d");
const world = new WorldMap(plates, positionForPlate, names);
const timeline = new Timeline($("timeline"), $("follow"), names, { onSeek: seek, codeOf: countryOf });
let hexK = 1; // hexagon units per screen pixel
// the compact magnet map under the timeline (no-sidebar view): the same drawing, same blobs
const mini = $("hex-mini");
const miniG = mini.getContext("2d");
let miniK = 1;

function fit() {
  const dpr = window.devicePixelRatio || 1;
  const hw = hex.clientWidth || 1;
  hexK = HEX_SIZE / hw;
  hex.width = hex.height = Math.round(hw * dpr);
  hexG.setTransform((hw * dpr) / HEX_SIZE, 0, 0, (hw * dpr) / HEX_SIZE, 0, 0);
  const mw = mapCanvas.clientWidth;
  const mh = mapCanvas.clientHeight;
  mapCanvas.width = Math.round(mw * dpr);
  mapCanvas.height = Math.round(mh * dpr);
  mapG.setTransform(dpr, 0, 0, dpr, 0, 0);
  world.resize(mw, mh, dpr);
  timeline.resize(dpr);
  const nw = mini.clientWidth;
  if (nw) {
    miniK = HEX_SIZE / nw;
    mini.width = mini.height = Math.round(nw * dpr);
    miniG.setTransform((nw * dpr) / HEX_SIZE, 0, 0, (nw * dpr) / HEX_SIZE, 0, 0);
  }
}
const resizer = new ResizeObserver(fit);
[document.body, hex, mapCanvas, $("timeline"), mini].forEach((e) => resizer.observe(e));
fit();

// ---- board ---------------------------------------------------------------------------

const board = new Board((b) => {
  $("board-dot").className = `dot ${b.state}`;
  let detail = b.state === "off" ? "Not connected, preview only" : b.detail;
  if (b.state === "ok") detail = `${b.detail}${b.rttMs != null ? ` · ${Math.round(b.rttMs)} ms` : ""} · ${b.sent} sent`;
  $("board-detail").textContent = detail;
  $("board-detail").title = detail;
  $("password").classList.toggle("hidden", b.state !== "auth");
  if (b.state === "auth") $("password").focus();
  const on = b.state === "ok" || b.state === "connecting";
  $("connect").textContent = on ? "Disconnect" : "Connect";
  $("stop").disabled = b.state !== "ok";
});

$("host").value = params.get("board") || Board.remembered();
$("board-form").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.target.matches("input")) connect();
});
function connect() {
  const pw = $("password").classList.contains("hidden") ? null : $("password").value;
  $("password").value = "";
  board.connect($("host").value, pw);
}
$("connect").addEventListener("click", () => {
  if (board.state === "ok" || board.state === "connecting") board.disconnect();
  else connect();
});
$("stop").addEventListener("click", () => board.stop());

// ---- view: magnets sidebar, dark mode, timeline height (all remembered) -------------------

const ui = (k, v) => (v === undefined ? localStorage.getItem(`hepta.ui.${k}`) : localStorage.setItem(`hepta.ui.${k}`, v));
function showMagnets(on) {
  document.querySelector(".container").classList.toggle("wide", !on);
  document.body.classList.toggle("wide", !on);
  $("toggle-magnets").setAttribute("aria-pressed", String(on));
  ui("magnets", on ? "1" : "0");
}
function setDark(on) {
  document.documentElement.classList.toggle("dark", on);
  setTheme({ theme: on ? "dark" : "light" });
  world.invalidate();
  $("toggle-theme").title = on ? "Light mode" : "Dark mode";
  ui("theme", on ? "dark" : "light");
  if (source) renderNow(); // its tag colours follow the theme
}
function setPalette(name) {
  if (!PALETTES[name]) name = "pastel";
  setTheme({ palette: name });
  world.invalidate();
  $("palette").value = name;
  ui("palette", name);
  if (source) renderNow();
}
for (const [k, p] of Object.entries(PALETTES)) $("palette").add(new Option(p.label, k));
$("palette").addEventListener("change", () => setPalette($("palette").value));
setPalette(params.get("palette") || ui("palette") || "pastel");
showMagnets(ui("magnets") !== "0");
setDark(ui("theme") ? ui("theme") === "dark" : matchMedia("(prefers-color-scheme: dark)").matches);
$("toggle-magnets").addEventListener("click", () => showMagnets($("toggle-magnets").getAttribute("aria-pressed") !== "true"));
$("toggle-theme").addEventListener("click", () => setDark(!document.documentElement.classList.contains("dark")));

// text size (sidebar "Display"): the page's rem sizes and the canvas text together
const TEXT_SCALES = [...$("text-scale").options].map((o) => Number(o.value));
function setTextScale(v) {
  v = TEXT_SCALES.includes(v) ? v : 1;
  document.documentElement.style.setProperty("--text-scale", String(v));
  setTheme({ textScale: v });
  world.invalidate(); // map labels are in the cached layers
  $("text-scale").value = String(v);
  ui("textscale", String(v));
  fit();
}
setTextScale(Number(params.get("text") || ui("textscale") || 1));
$("text-scale").addEventListener("change", () => setTextScale(Number($("text-scale").value)));

const qBody = $("quakes-body");
const flipped = () => qBody.classList.contains("flipped");
function setFlip(on) {
  qBody.classList.toggle("flipped", on);
  $("flip").setAttribute("aria-pressed", String(on));
  ui("flip", on ? "1" : "0");
}
setFlip(ui("flip") === "1");
$("flip").addEventListener("click", () => setFlip(!flipped()));

// stacked: the grip under the map sets its largest width (2:1, so dragging down by d widens by 2d)
const setMapMax = (px) => qBody.style.setProperty("--map-max", `${Math.round(px)}px`);
if (ui("mapmax")) setMapMax(Math.max(320, Number(ui("mapmax"))));
$("map-grip").addEventListener("pointerdown", (e) => {
  const grip = e.currentTarget;
  grip.setPointerCapture(e.pointerId);
  const y0 = e.clientY;
  const w0 = mapCanvas.getBoundingClientRect().width;
  const full = qBody.getBoundingClientRect().width;
  const width = (ev) => Math.min(full, Math.max(320, w0 + 2 * (ev.clientY - y0)));
  const move = (ev) => setMapMax(width(ev));
  const up = (ev) => {
    grip.removeEventListener("pointermove", move);
    grip.removeEventListener("pointerup", up);
    const w = width(ev);
    if (w >= full - 1) {
      qBody.style.removeProperty("--map-max"); // back to full width: follow the window again
      localStorage.removeItem("hepta.ui.mapmax");
    } else ui("mapmax", String(Math.round(w)));
  };
  grip.addEventListener("pointermove", move);
  grip.addEventListener("pointerup", up);
});
$("map-grip").addEventListener("dblclick", () => {
  qBody.style.removeProperty("--map-max");
  localStorage.removeItem("hepta.ui.mapmax");
});
const setMapShare = (f) => qBody.style.setProperty("--map-w", `${(Math.min(0.75, Math.max(0.3, f)) * 100).toFixed(1)}%`);
if (ui("mapw")) setMapShare(Number(ui("mapw")));
$("split").addEventListener("pointerdown", (e) => {
  const split = e.currentTarget;
  split.setPointerCapture(e.pointerId);
  const share = (ev) => {
    const r = qBody.getBoundingClientRect();
    return (flipped() ? r.right - ev.clientX : ev.clientX - r.left) / r.width; // the map's share
  };
  const move = (ev) => setMapShare(share(ev));
  const up = (ev) => {
    split.removeEventListener("pointermove", move);
    split.removeEventListener("pointerup", up);
    ui("mapw", share(ev).toFixed(3));
  };
  split.addEventListener("pointermove", move);
  split.addEventListener("pointerup", up);
});
$("split").addEventListener("dblclick", () => {
  qBody.style.removeProperty("--map-w");
  localStorage.removeItem("hepta.ui.mapw");
});

const tlBox = $("timeline-box");
if (ui("timeline")) tlBox.style.height = `${ui("timeline")}px`;
$("timeline-grip").addEventListener("pointerdown", (e) => {
  const grip = e.currentTarget;
  const y0 = e.clientY;
  const h0 = tlBox.getBoundingClientRect().height;
  grip.setPointerCapture(e.pointerId);
  const move = (ev) => (tlBox.style.height = `${Math.round(Math.min(1200, Math.max(160, h0 + ev.clientY - y0)))}px`);
  const up = () => {
    grip.removeEventListener("pointermove", move);
    grip.removeEventListener("pointerup", up);
    ui("timeline", String(Math.round(tlBox.getBoundingClientRect().height)));
  };
  grip.addEventListener("pointermove", move);
  grip.addEventListener("pointerup", up);
});

// ---- player ----------------------------------------------------------------------------

const player = new Player();
player.onStart = (pulse) => {
  state.ripples.push(new Ripple(pulse.position, pulse.level / 100, performance.now() / 1000));
  if (pulse.tag?.quake) {
    state.focus = pulse.tag;
    renderNow();
  }
  const levels = [0, 0, 0, 0, 0, 0, 0];
  levels[pulse.position] = pulse.level;
  board.pulse(levels, lengthS(pulse) * 1000); // the board turns it off after hold_ms
};
const testPulse = (pos) => player.add({ position: pos, level: 80, durationS: 1.5, tag: "test" });

// both magnet maps: hover a magnet or its label, click to test it
function clickableHex(canvas, g, k, hoverKey) {
  const at = (e) => hitTest(e.offsetX * k(), e.offsetY * k(), names, g, k());
  canvas.addEventListener("mousemove", (e) => {
    state[hoverKey] = at(e);
    canvas.style.cursor = state[hoverKey] >= 0 ? "pointer" : "";
  });
  canvas.addEventListener("mouseleave", () => (state[hoverKey] = -1));
  canvas.addEventListener("click", (e) => {
    const pos = at(e);
    if (pos >= 0) testPulse(pos);
  });
}
clickableHex(hex, hexG, () => hexK, "hover");
clickableHex(mini, miniG, () => miniK, "miniHover");
// keyboard (keys.js): Space play/pause, End live, Home start, ← → step, 0–6 test; they
// work anywhere on the page except while typing in a text field. Escape lets go of any
// focused field, so the shortcuts work again.
addEventListener("keydown", (e) => {
  if (e.key === "Escape" && document.activeElement !== document.body) {
    document.activeElement?.blur();
    return;
  }
  const s = shortcutFor(e.key, { ctrl: e.ctrlKey, alt: e.altKey, meta: e.metaKey }, targetKind(e.target));
  if (!s) return;
  e.preventDefault(); // no page scroll on Space or the arrows
  if (s.action === "playpause") togglePause();
  else if (s.action === "live") goLive();
  else if (s.action === "start") seek(-Infinity);
  else if (s.action === "step") step(s.ms);
  else if (s.action === "test") testPulse(s.position);
});

// ---- transport: pause / play, back to the start, live; click on the timeline to seek ----

function quiet() {
  player.clear();
  if (board.state === "ok") board.pulse([0, 0, 0, 0, 0, 0, 0], 100);
}
function seek(t) {
  if (!source || source.phase === "starting") return;
  quiet();
  source.seek(t);
  state.focus = source.lastBefore();
  renderNow();
  renderTransport();
}
function step(ms) {
  if (!source || !source.step(ms)) return;
  quiet();
  state.focus = source.lastBefore();
  renderNow();
  renderTransport();
}
function togglePause() {
  if (!source || source.phase === "starting") return;
  source.setPaused(!source.paused);
  if (source.paused) quiet();
  renderTransport();
}
function goLive() {
  if (!source || source.phase === "starting") return;
  quiet();
  source.goLive();
  state.focus = source.lastBefore();
  renderNow();
  renderTransport();
}
function renderTransport() {
  const paused = !!source?.paused;
  $("t-play").querySelector(".i-play").classList.toggle("hidden", !paused);
  $("t-play").querySelector(".i-pause").classList.toggle("hidden", paused);
  $("t-play").title = paused ? "Play (Space)" : "Pause (Space)";
  $("t-live").setAttribute("aria-pressed", String(source?.phase === "live" && !paused));
}
// Buttons never take focus from a mouse click (only from Tab), and a select
// (number fields: on Enter) lets go once changed, so the keys stay shortcuts after any click.
document.addEventListener("mousedown", (e) => {
  if (e.button === 0 && e.target.closest("button")) e.preventDefault();
});
document.addEventListener("change", (e) => {
  if (e.target.matches("select")) e.target.blur();
});
const clicked = (fn) => () => fn();
$("t-play").addEventListener("click", clicked(togglePause));
$("t-start").addEventListener("click", clicked(() => seek(-Infinity)));
$("t-live").addEventListener("click", clicked(goLive));
// (i): the timeline's how-to, hidden until asked for
$("t-info").addEventListener("click", () => {
  const open = $("t-help").classList.toggle("hidden") === false;
  $("t-info").setAttribute("aria-expanded", String(open));
});

// the compact magnet map under the timeline: off by default, remembered
function showMini(on) {
  qBody.classList.toggle("mini", on);
  $("toggle-mini").setAttribute("aria-pressed", String(on));
  ui("mini", on ? "1" : "0");
  fit();
}
showMini(ui("mini") === "1");
$("toggle-mini").addEventListener("click", clicked(() => showMini(!qBody.classList.contains("mini"))));
// its size: the grip under it (drag down = bigger), remembered; double-click for the default
const setMiniSide = (px) => qBody.style.setProperty("--mini-side", `${Math.round(px)}px`);
if (ui("minisize")) setMiniSide(Math.max(160, Number(ui("minisize"))));
$("mini-grip").addEventListener("pointerdown", (e) => {
  const grip = e.currentTarget;
  grip.setPointerCapture(e.pointerId);
  const y0 = e.clientY;
  const s0 = mini.getBoundingClientRect().width;
  const most = Math.min(1600, mini.parentElement.getBoundingClientRect().width);
  const side = (ev) => Math.min(most, Math.max(160, s0 + ev.clientY - y0));
  const move = (ev) => setMiniSide(side(ev));
  const up = (ev) => {
    grip.removeEventListener("pointermove", move);
    grip.removeEventListener("pointerup", up);
    ui("minisize", String(Math.round(side(ev))));
  };
  grip.addEventListener("pointermove", move);
  grip.addEventListener("pointerup", up);
});
$("mini-grip").addEventListener("dblclick", () => {
  qBody.style.removeProperty("--mini-side");
  localStorage.removeItem("hepta.ui.minisize");
});

// "…, Japan" -> JP: the end of the USGS place name, looked up in countries.json
const US_STATE = /^[A-Z]{2}$/;
function countryOf(it) {
  if (it.code !== undefined) return it.code;
  let p = (it.quake.place || "").split(",").pop().trim();
  let code = "";
  if (US_STATE.test(p)) code = p === "MX" ? "MX" : "US";
  else {
    // "south of the Fiji Islands", "off the west coast of northern Sumatra", "Fiji region"
    const full = p.toLowerCase().replace(/ region$/, "");
    const tail = full
      .replace(/^.*\b(?:of|near|off)\s+/, "")
      .replace(/^the /, "")
      .replace(/^(?:(?:north|south|east|west)(?:ern)?|central)\s+/, "")
      .replace(/^(?:(?:north|south|east|west)(?:ern)?|central)\s+/, "");
    code = countries[full] ?? countries[tail] ?? countries[tail.replace(/ islands?$/, "")] ?? "";
  }
  return (it.code = code);
}

// ---- text panel ------------------------------------------------------------------------

function renderNow() {
  const box = $("now");
  box.replaceChildren();
  const it = state.focus;
  if (!it) {
    const msg = source?.phase === "starting" ? "Loading…" : "Waiting for the first quake…";
    box.append(el("div", "idle", msg));
    return;
  }
  const { quake: q, assignment: a } = it;
  const playing = player.current?.tag === it;
  const live = source?.phase === "live" && !source.paused;
  box.append(el("span", "label kicker", playing ? "Now" : live ? `Last quake, ${ago(q.time)}` : "Last quake"));
  const head = el("div", "head");
  head.append(el("div", "mag", `M${q.mag.toFixed(1)}`));
  const txt = el("div");
  txt.append(el("div", "place", q.place || "Unnamed location"));
  const when = `${q.time.toLocaleDateString(undefined, { month: "short", day: "numeric" })}, ${clock(q.time)}`;
  let meta = `${playing ? `${when} · ${ago(q.time)}` : when} · ${Math.round(q.depthKm)} km deep`;
  if (q.tsunami) meta += " · tsunami flag";
  txt.append(el("div", "meta", meta));
  head.append(txt);
  const route = el("div", "route");
  const tag = el("span", "tag", `${a.position}`);
  tag.style.background = T.groups[a.position];
  tag.style.color = T.tagText;
  route.append(tag, document.createTextNode(` ${a.plateName} plate → ${names[a.position]} magnet, ${a.level} %`));
  box.append(head, route);
}

function renderStatus() {
  const s = source;
  if (!s) return;
  const span = $("replay").selectedOptions[0]?.textContent ?? "";
  let text = "";
  const at = (t) => `${new Date(t).toLocaleDateString(undefined, { month: "short", day: "numeric" })}, ${clock(new Date(t))}`;
  if (s.phase === "starting") text = `Loading ${span}…`;
  else if (s.paused) text = `Paused at ${at(s.playhead())} · ${s.count} quakes`;
  else if (s.phase === "replay") {
    text = `Playback from ${at(s.playhead())}: ${s.count} quakes, ${Math.round(s.speed()).toLocaleString()}× real time`;
  } else {
    const next = Math.max(0, Math.ceil((s.nextPollAt - Date.now()) / 1000));
    text = s.lastPoll ? `Live · checked ${clock(s.lastPoll)} · next in ${next} s` : "Live · checking…";
  }
  const st = $("feed-status");
  st.replaceChildren(document.createTextNode(text));
  if (s.error) st.append(document.createTextNode(" · "), el("span", "error", s.error));
  $("poll").classList.toggle("hidden", s.phase !== "live" || s.paused);
}

// ---- magnet strength (sidebar "Magnets"): min..max %, 30..100 by default -------------------

function renderAbout() {
  const { min, max } = levelRange();
  $("about-pull").textContent =
    min === max
      ? `Every quake from M${state.floor} up pulls it at ${max} %.`
      : `The stronger the quake, the stronger the pull: M${state.floor} moves the fluid at ${min} %, M${cfg.mag_max} and above at ${max} %.`;
}
function setLevels(min, max, from = null) {
  const ok = (v) => Math.min(100, Math.max(10, Math.round(Number(v) / 5) * 5 || 100));
  [min, max] = [ok(min), ok(max)];
  if (min > max) from === "max" ? (min = max) : (max = min); // the one not being edited gives way
  setLevelRange(min, max);
  $("level-min").value = min;
  $("level-max").value = max;
  ui("levels", `${min},${max}`);
  renderAbout();
  if (source) renderNow(); // "→ … magnet, N %"
}
setLevels(...(ui("levels") || "30,100").split(","));
$("level-min").addEventListener("change", () => setLevels($("level-min").value, $("level-max").value, "min"));
$("level-max").addEventListener("change", () => setLevels($("level-min").value, $("level-max").value, "max"));

// ---- feed ------------------------------------------------------------------------------

for (const m of MAGNITUDES) $("min-mag").add(new Option(m === "significant" ? "Significant" : `M${m} and up`, m));
for (const w of ["none", ...WINDOWS]) $("replay").add(new Option(w === "none" ? "live only" : `the past ${w}`, w));
$("min-mag").value = params.get("mag") || "4.5";
$("replay").value = params.get("replay") || "day";
$("replay-s").value = params.get("replay_s") || "60";

function restart() {
  source?.stop();
  quiet();
  const minMag = $("min-mag").value;
  const replay = $("replay").value;
  state.floor = cfg.feed_floor[minMag];
  state.focus = null;
  renderAbout();
  source = new Source(
    {
      minMag,
      replay,
      replaySeconds: Math.max(5, Number($("replay-s").value) || 60),
      pollS: pollSeconds(),
    },
    {
      // behind real time: short, held until the next; live: the full duration
      onItem: (item, arrived) => {
        const a = item.assignment;
        if (source.phase === "live" || arrived) {
          player.add({ position: a.position, level: a.level, durationS: a.durationS, tag: item });
        } else {
          player.add({ position: a.position, level: a.level, durationS: REPLAY_MIN_S, holdS: REPLAY_HOLD_S, tag: item });
        }
      },
    },
  );
  timeline.setData(source.items, state.floor, windowMs(replay) / 3);
  source.run();
  renderNow();
  renderTransport();
}
$("restart").addEventListener("click", restart);
["min-mag", "replay", "replay-s"].forEach((id) => $(id).addEventListener("change", restart));

function pollSeconds() {
  const v = Math.round(Number($("poll-s").value));
  const s = Number.isFinite(v) ? Math.min(3600, Math.max(10, v)) : 60;
  $("poll-s").value = s;
  return s;
}
$("poll-s").addEventListener("change", () => source?.setPoll(pollSeconds())); // fires on Enter and on blur
$("poll-s").addEventListener("keydown", (e) => e.key === "Enter" && e.target.blur());

// ---- loop ------------------------------------------------------------------------------

let tPrev = performance.now() / 1000;
let wasPlaying = null;
let nextSlow = 0;
function tick() {
  const now = performance.now() / 1000;
  const dt = Math.min(0.1, now - tPrev);
  tPrev = now;
  const wall = Date.now();

  source?.update(dt);
  const frame = player.frame(now);
  state.blobs.forEach((b, i) => b.update(frame[i] / 100, dt));
  state.ripples.splice(0, Infinity, ...state.ripples.filter((r) => now - r.t0 <= 1.4)); // even when no hexagon is shown
  if (hex.offsetParent) drawHex(hexG, now, state.blobs, state.ripples, names, hexK, state.hover);
  if (mini.offsetParent) drawHex(miniG, now, state.blobs, state.ripples, names, miniK, state.miniHover, true);
  const cur = player.current;
  const head = source ? source.playhead() : wall;
  world.draw(mapG, now, head, source?.items ?? [], state.focus, cur?.tag === state.focus && !!cur, state.floor);
  const mode = { live: source?.phase === "live", paused: !!source?.paused, speed: source ? source.speed() : 1 };
  timeline.draw(head, wall, cur?.tag?.quake ? cur.tag : null, mode, frame);

  if (cur !== wasPlaying) {
    wasPlaying = cur;
    renderNow(); // "Now" ↔ "Last quake"
  }
  if (now >= nextSlow) {
    nextSlow = now + 0.25;
    renderStatus();
    renderTransport();
  }
  requestAnimationFrame(tick);
}
setInterval(renderNow, 15000); // keep "x min ago" fresh

restart();
// Never connect by itself: opening or reloading the page must not touch the board
// (see ../../CLAUDE.md). Only the Connect button does.
requestAnimationFrame(tick);
