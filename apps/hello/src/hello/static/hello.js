// Hello hepta: the smallest page that drives the magnets. Start here.
//
//   1. Board     connect to the board's HTTP API, send magnet levels, stop.
//   2. Pulser    turns "pulse magnet 3 at 70 %" into safe requests: one at a time, >= 1 s apart.
//   3. CSV       parse a file, guess its columns, map values linearly to a strength range.
//   4. Drawing   the magnet map (click to pulse) and the timeline.
//   5. Page      wires it together: random demo or CSV playback.
//
// Positions: 0-5 clockwise from the top-left of the hexagon, 6 the centre. Levels are
// whole percent, 0-100. The board's API is in docs/protocol.md at the repo root, and how
// to be gentle with it in its CLAUDE.md. Try it against tools/mockboard first.
//
// A plain script (no modules), so index.html also works opened straight from disk.

"use strict";

// ---- limits: everything sent goes through these ------------------------------------------
const LIMITS = {
  pulseGapMs: 1000, // at least this between two pulses (and so between two requests)
  pulseMs: 800, // how long a pulse stays on: sent as hold_ms, the board turns it off itself
  levelMax: 100, // % per magnet; only one magnet is on at a time, well under the coil limit
  timeoutMs: 5000, // a request that takes longer is given up
  backoffMaxMs: 30000, // after failures wait 1, 2, 4 ... up to 30 s
  maxFailures: 5, // then stop sending and show the error
  csvMaxBytes: 5e6,
  csvMaxRows: 100000,
  playMinS: 5,
  playMaxS: 3600,
};

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const safeLevel = (v) => (Number.isFinite(v) ? Math.round(clamp(v, 0, LIMITS.levelMax)) : 0);
const safePos = (p) => (Number.isInteger(p) && p >= 0 && p <= 6 ? p : null);

// ---- 1. Board ----------------------------------------------------------------------------
// GET /api (is it a Hepta?), POST /api/magnets {positions, hold_ms}, POST /api/stop.
// One request at a time, at most one per second: if a newer one comes while waiting,
// it replaces the older one. Every reply is read in full.

class Board {
  constructor(onChange) {
    this.onChange = onChange;
    this.host = "";
    this.state = "off"; // off | connecting | ok | error
    this.detail = "Not connected: preview only";
    this.token = null;
    this.pending = null;
    this.busy = false;
    this.lastSent = 0;
    this.failures = 0;
    this.session = 0; // bumped on connect / disconnect so an old send loop stops
  }

  set(state, detail) {
    Object.assign(this, { state, detail });
    this.onChange(this);
  }

  async request(method, path, body) {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), LIMITS.timeoutMs);
    const headers = this.token ? { Authorization: `Bearer ${this.token}` } : {};
    try {
      // a string body goes as text/plain: no CORS preflight, one request instead of two
      const r = await fetch(`http://${this.host}${path}`, {
        method, headers, signal: ctl.signal, cache: "no-store",
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      const text = await r.text(); // always read the whole reply
      const data = text ? JSON.parse(text) : {};
      if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
      return data;
    } catch (e) {
      if (e.name === "AbortError") throw new Error(`no answer from ${this.host} in ${LIMITS.timeoutMs / 1000} s`);
      if (e instanceof TypeError) throw new Error(`can't reach ${this.host}`);
      throw e;
    } finally {
      clearTimeout(timer);
    }
  }

  async connect(host) {
    host = host.trim().replace(/^https?:\/\//, "").replace(/\/.*$/, "");
    if (!host) return;
    const session = ++this.session;
    this.host = host;
    this.failures = 0;
    this.set("connecting", `looking for ${host}…`);
    try {
      const api = await this.request("GET", "/api");
      if (api.product !== "Hepta") throw new Error(`${host} is not a Hepta board`);
      const auth = await this.request("GET", "/api/auth");
      if (auth.api_required) {
        const password = prompt(`${host} needs its API password`);
        if (password === null) throw new Error("no password given");
        const r = await this.request("POST", "/api/login", { username: auth.api_user || "api", password });
        this.token = r.token;
      }
      if (session === this.session) this.set("ok", `Connected to ${host} (firmware ${api.version ?? "?"})`);
    } catch (e) {
      if (session === this.session) this.set("error", e.message);
    }
  }

  disconnect() {
    if (this.state === "ok") this.stop();
    this.session++;
    this.pending = null;
    this.set("off", "Not connected: preview only");
  }

  // levels: 7 percents by position; the board keeps them for holdMs, then turns them off
  send(levels, holdMs) {
    if (this.state !== "ok") return;
    this.pending = { levels: levels.map(safeLevel), holdMs: clamp(Math.round(holdMs), 100, 2000) };
    if (!this.busy) this.flush(this.session);
  }

  async flush(session) {
    this.busy = true;
    try {
      while (this.pending && session === this.session) {
        const backoff = this.failures ? Math.min(LIMITS.backoffMaxMs, 1000 * 2 ** (this.failures - 1)) : 0;
        const wait = this.lastSent + Math.max(LIMITS.pulseGapMs, backoff) - Date.now();
        if (wait > 0) {
          await new Promise((r) => setTimeout(r, wait));
          continue; // a newer update may have replaced this one meanwhile
        }
        const { levels, holdMs } = this.pending;
        this.pending = null;
        this.lastSent = Date.now();
        try {
          const positions = Object.fromEntries(levels.map((v, i) => [String(i), v / 100]));
          await this.request("POST", "/api/magnets", { positions, hold_ms: holdMs });
          this.failures = 0;
        } catch (e) {
          if (session !== this.session) return;
          this.failures++;
          console.warn(`hepta: ${e.message} (failure ${this.failures})`);
          if (this.failures >= LIMITS.maxFailures) return this.set("error", `${e.message}; press Connect to try again`);
        }
      }
    } finally {
      this.busy = false;
    }
  }

  async stop() {
    this.pending = null;
    try {
      await this.request("POST", "/api/stop", {});
    } catch {
      /* best effort: the coils go off by themselves after hold_ms */
    }
  }

  // the tab is closing: a request that outlives the page
  stopOnExit() {
    if (this.state !== "ok") return;
    const url = `http://${this.host}/api/stop`;
    if (!this.token) navigator.sendBeacon?.(url, "{}");
    else fetch(url, { method: "POST", body: "{}", headers: { Authorization: `Bearer ${this.token}` }, keepalive: true });
  }
}

// ---- 2. Pulser ---------------------------------------------------------------------------
// request(pos, level) asks for a pulse; tick(now) starts it as soon as the last one is at
// least pulseGapMs old (asked again meanwhile: the newest wins). frame(now) gives the 7
// levels for the preview; the board gets each pulse once, with hold_ms = pulseMs.

class Pulser {
  constructor(send) {
    this.send = send; // (levels[7], holdMs) => void
    this.pending = null;
    this.current = null; // {pos, level, start}
    this.lastStart = -Infinity;
  }

  request(pos, level) {
    pos = safePos(pos);
    level = safeLevel(level);
    if (pos === null || level <= 0) return;
    this.pending = { pos, level };
  }

  clear() {
    this.pending = null;
  }

  tick(now) {
    if (!this.pending || now - this.lastStart < LIMITS.pulseGapMs) return null;
    const p = { ...this.pending, start: now };
    this.pending = null;
    this.current = p;
    this.lastStart = now;
    const levels = [0, 0, 0, 0, 0, 0, 0];
    levels[p.pos] = p.level;
    this.send(levels, LIMITS.pulseMs);
    return p;
  }

  frame(now) {
    const levels = [0, 0, 0, 0, 0, 0, 0];
    const p = this.current;
    if (p) {
      const t = now - p.start;
      const env = t < 0 || t > LIMITS.pulseMs ? 0 : Math.min(1, t / 80, (LIMITS.pulseMs - t) / 250);
      levels[p.pos] = Math.round(p.level * env);
    }
    return levels;
  }
}

// ---- 3. CSV ------------------------------------------------------------------------------

// Text -> {header: [...], rows: [[...], ...]}. Comma, semicolon or tab; "quoted, fields".
function parseCSV(text) {
  text = text.replace(/^﻿/, "");
  const first = text.slice(0, text.indexOf("\n") + 1 || undefined);
  const delim = [",", ";", "\t"].reduce((a, b) => (first.split(b).length > first.split(a).length ? b : a));
  const rows = [];
  let row = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') (cell += '"'), i++;
      else if (c === '"') quoted = false;
      else cell += c;
    } else if (c === '"') quoted = true;
    else if (c === delim) row.push(cell.trim()), (cell = "");
    else if (c === "\n" || c === "\r") {
      if (c === "\r" && text[i + 1] === "\n") i++;
      row.push(cell.trim());
      if (row.some((v) => v !== "")) rows.push(row);
      if (rows.length > LIMITS.csvMaxRows) throw new Error(`more than ${LIMITS.csvMaxRows.toLocaleString()} rows`);
      (row = []), (cell = "");
    } else cell += c;
  }
  row.push(cell.trim());
  if (row.some((v) => v !== "")) rows.push(row);
  if (!rows.length) throw new Error("the file is empty");
  // a header row is one where most cells aren't numbers
  const hasHeader = rows[0].filter((v) => !isNum(v)).length > rows[0].length / 2;
  const width = Math.max(...rows.map((r) => r.length));
  const header = hasHeader ? rows.shift().map((h, i) => h || `column ${i + 1}`) : [];
  for (let i = header.length; i < width; i++) header.push(`column ${i + 1}`);
  return { header, rows };
}

const isNum = (v) => v !== "" && Number.isFinite(Number(v));
const num = (v) => (isNum(v) ? Number(v) : NaN);
// a time cell: a number as is, otherwise a date ("2024-05-01 12:00", ISO, ...) in ms
const timeOf = (v) => (isNum(v) ? Number(v) : v ? Date.parse(v.replace(" ", "T")) : NaN);

// Pick time, value and magnet columns by name, then by content. -1: none.
function guessColumns({ header, rows }) {
  const sample = rows.slice(0, 200);
  const col = (i) => sample.map((r) => r[i] ?? "");
  const share = (i, ok) => col(i).filter(ok).length / Math.max(1, sample.length);
  const named = (re) => header.findIndex((h) => re.test(h.trim()));
  const ids = header.map((_, i) => i);

  let time = named(/^(time|date|datetime|timestamp|ts|t|when|seconds?|sec|s)$|time|date/i);
  if (time < 0) time = ids.find((i) => share(i, (v) => !isNum(v) && Number.isFinite(timeOf(v))) > 0.9) ?? -1;
  if (time < 0) {
    // numbers that only go up
    time = ids.find((i) => {
      const v = col(i).map(num);
      return v.every(Number.isFinite) && v.length > 1 && v.every((x, k) => k === 0 || x >= v[k - 1]);
    }) ?? -1;
  }
  const isMagnet = (i) => share(i, (v) => /^[0-6]$/.test(v)) === 1;
  let magnet = named(/^(magnet|lane|pos|position|channel|coil)$/i);
  if (magnet >= 0 && !isMagnet(magnet)) magnet = -1;
  let value = named(/value|^mag(nitude)?$|level|amount|count|intensity|strength|^y$/i);
  if ([time, magnet].includes(value)) value = -1;
  if (value < 0) value = ids.find((i) => i !== time && i !== magnet && share(i, isNum) > 0.9) ?? -1;
  return { time, value, magnet };
}

// The rows as spikes {t, v, pos, level}, sorted by time, plus what was skipped.
// time -1: row number; magnet -1: positions 0-6 in turn. Values are mapped linearly
// from [inMin, inMax] to [outMin, outMax] %, clamped at both ends.
function buildSpikes({ rows }, { time, value, magnet }, range) {
  const spikes = [];
  let skipped = 0;
  rows.forEach((r, i) => {
    const t = time < 0 ? i : timeOf(r[time] ?? "");
    const v = num(r[value] ?? "");
    const pos = magnet < 0 ? spikes.length % 7 : safePos(num(r[magnet] ?? ""));
    if (!Number.isFinite(t) || !Number.isFinite(v) || pos === null) return skipped++;
    spikes.push({ t, v, pos, level: 0 });
  });
  spikes.sort((a, b) => a.t - b.t);
  mapLevels(spikes, range);
  return { spikes, skipped };
}

function valueRange(spikes) {
  let lo = Infinity;
  let hi = -Infinity;
  for (const s of spikes) [lo, hi] = [Math.min(lo, s.v), Math.max(hi, s.v)];
  return spikes.length ? { lo, hi } : { lo: 0, hi: 1 };
}

function mapLevels(spikes, { inMin, inMax, outMin, outMax }) {
  outMin = safeLevel(outMin);
  outMax = Math.max(outMin, safeLevel(outMax));
  for (const s of spikes) {
    const f = inMax > inMin ? clamp((s.v - inMin) / (inMax - inMin), 0, 1) : 1;
    s.level = Math.round(outMin + f * (outMax - outMin));
  }
}

// ---- 4. Drawing --------------------------------------------------------------------------

const FONT = "Inter, -apple-system, 'Segoe UI', Roboto, Helvetica, sans-serif";
const COLORS = ["#c9d7ec", "#f2d3c4", "#eee0b6", "#dde3ea", "#cde4d0", "#e4d2e8", "#c3e2e1"]; // by position
function mix(a, b, t) {
  const p = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const [x, y] = [p(a), p(b)];
  return `#${x.map((v, i) => Math.round(v + (y[i] - v) * t).toString(16).padStart(2, "0")).join("")}`;
}
const idle = (c) => mix(c, "#ffffff", 0.6);
const lit = (c) => mix(c, "#222222", 0.35);
const spike = (c) => mix(c, "#222222", 0.55);

// magnet centres in a 1x1 square: a flat-top hexagon, 0 top-left, clockwise, 6 centre
function magnetXY(pos) {
  if (pos === 6) return [0.5, 0.5];
  const a = ((240 + 60 * pos) * Math.PI) / 180;
  return [0.5 + 0.33 * Math.cos(a), 0.5 + 0.33 * Math.sin(a)];
}
const MAGNET_R = 0.105;

function fitCanvas(c) {
  const dpr = devicePixelRatio || 1;
  const w = c.clientWidth;
  const h = c.clientHeight;
  if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) {
    c.width = Math.round(w * dpr);
    c.height = Math.round(h * dpr);
  }
  const g = c.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { g, w, h };
}

function drawMagnets(c, levels) {
  const { g, w } = fitCanvas(c);
  g.clearRect(0, 0, w, w);
  for (let p = 0; p < 7; p++) {
    const [x, y] = magnetXY(p).map((v) => v * w);
    const r = MAGNET_R * w;
    g.beginPath();
    g.arc(x, y, r, 0, 2 * Math.PI);
    g.fillStyle = idle(COLORS[p]);
    g.fill();
    if (levels[p] > 0) {
      g.beginPath();
      g.arc(x, y, r * (0.35 + 0.65 * (levels[p] / 100)), 0, 2 * Math.PI);
      g.fillStyle = lit(COLORS[p]);
      g.fill();
    }
    g.beginPath();
    g.arc(x, y, r, 0, 2 * Math.PI);
    g.lineWidth = 2;
    g.strokeStyle = "#111";
    g.stroke();
    g.fillStyle = "#111";
    g.font = `700 ${Math.round(r * 0.55)}px ${FONT}`;
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.fillText(String(p), x, y + 1);
  }
}

function magnetAt(c, ex, ey) {
  const w = c.clientWidth;
  for (let p = 0; p < 7; p++) {
    const [x, y] = magnetXY(p);
    if (Math.hypot(ex / w - x, ey / w - y) <= MAGNET_R * 1.1) return p;
  }
  return -1;
}

// 7 lanes; spikes as lines (height = level), the playhead as a vertical line.
// view: {from, to, at, label(t)}; levels: what's on now (lights the lane).
const AXIS_H = 20;
function drawTimeline(c, spikes, view, levels) {
  const { g, w, h } = fitCanvas(c);
  g.clearRect(0, 0, w, h);
  const lh = (h - AXIS_H) / 7;
  const x = (t) => ((t - view.from) / (view.to - view.from || 1)) * w;
  g.textBaseline = "middle";
  g.textAlign = "left";
  for (let p = 0; p < 7; p++) {
    g.fillStyle = levels[p] > 0 ? lit(COLORS[p]) : idle(COLORS[p]);
    g.fillRect(0, p * lh + 1, w, lh - 2);
    g.fillStyle = "rgba(17,17,17,0.25)";
    g.font = `700 ${Math.round(clamp(lh * 0.45, 11, 26))}px ${FONT}`;
    g.fillText(String(p), 10, p * lh + lh / 2);
  }
  for (const s of spikes) {
    const sx = x(s.t);
    if (sx < -2 || sx > w + 2) continue;
    const y0 = (s.pos + 1) * lh - 2;
    g.strokeStyle = s.t <= view.at ? spike(COLORS[s.pos]) : "#c8c8c8";
    g.lineWidth = 1.5;
    g.beginPath();
    g.moveTo(sx, y0);
    g.lineTo(sx, y0 - (s.level / 100) * (lh - 6));
    g.stroke();
  }
  const px = Math.round(x(view.at)) + 0.5;
  g.fillStyle = "#111";
  g.fillRect(px - 0.5, 0, 1, h - AXIS_H);
  g.fillStyle = "#ddd";
  g.fillRect(0, h - AXIS_H, w, 1);
  g.fillStyle = "#555";
  g.font = `500 11px ${FONT}`;
  g.textBaseline = "top";
  g.fillText(view.label(view.from), 0, h - AXIS_H + 5);
  g.textAlign = "right";
  g.fillText(view.label(view.to), w, h - AXIS_H + 5);
}

// ---- 5. Page -----------------------------------------------------------------------------

function main() {
  const $ = (id) => document.getElementById(id);
  const RANDOM_WINDOW_MS = 30e3; // the random demo's timeline shows the last 30 s

  const board = new Board((b) => {
    $("state").textContent = b.detail;
    $("state").className = `row muted ${b.state}`;
    $("connect").textContent = b.state === "ok" || b.state === "connecting" ? "Disconnect" : "Connect";
  });
  addEventListener("pagehide", () => board.stopOnExit());
  $("host").value = localStorage.getItem("hello.host") || "hepta.local";
  $("connect").onclick = () => {
    if (board.state === "ok" || board.state === "connecting") return board.disconnect();
    localStorage.setItem("hello.host", $("host").value.trim());
    board.connect($("host").value);
  };
  $("host").onkeydown = (e) => e.key === "Enter" && $("connect").click();

  const pulser = new Pulser((levels, holdMs) => board.send(levels, holdMs));
  $("stop").onclick = () => {
    setPlaying(false);
    pulser.clear();
    pulser.current = null;
    if (board.state === "ok") board.stop();
  };

  // manual: click a magnet
  const mag = $("magnets");
  mag.onclick = (e) => {
    const p = magnetAt(mag, e.offsetX, e.offsetY);
    if (p >= 0) pulser.request(p, 70);
  };

  // ---- modes
  let mode = "random";
  let playing = false;
  const random = { spikes: [], next: 0 };
  const csv = { table: null, spikes: [], span: { from: 0, to: 1 }, pos: 0, dates: false };

  function setPlaying(on) {
    playing = on;
    $("play").textContent = on ? "Pause" : "Play";
    if (!on) pulser.clear();
  }
  $("play").onclick = () => {
    if (mode === "csv" && !csv.spikes.length) return;
    setPlaying(!playing);
  };
  for (const r of document.querySelectorAll("input[name=mode]")) {
    r.onchange = () => {
      mode = r.value;
      setPlaying(false);
      $("csv-opts").classList.toggle("hidden", mode !== "csv");
      $("random-opts").classList.toggle("hidden", mode !== "random");
    };
  }

  // ---- CSV
  const colSelects = ["col-time", "col-value", "col-magnet"].map($);
  function readCols() {
    const [time, value, magnet] = colSelects.map((s) => Number(s.value));
    return { time, value, magnet };
  }
  function range() {
    const n = (id, d) => (Number.isFinite(Number($(id).value)) && $(id).value !== "" ? Number($(id).value) : d);
    const outMin = clamp(n("out-min", 30), 0, 100);
    const outMax = clamp(n("out-max", 100), outMin, 100);
    $("out-min").value = outMin;
    $("out-max").value = outMax;
    return { inMin: n("in-min", 0), inMax: n("in-max", 1), outMin, outMax };
  }
  function rebuild(resetRange) {
    if (!csv.table) return;
    const cols = readCols();
    if (cols.value < 0) {
      csv.spikes = [];
      $("csv-info").textContent = "Pick the column with the values.";
      return;
    }
    const { spikes, skipped } = buildSpikes(csv.table, cols, range());
    if (resetRange) {
      const { lo, hi } = valueRange(spikes);
      $("in-min").value = lo;
      $("in-max").value = hi;
      mapLevels(spikes, range());
    }
    csv.spikes = spikes;
    csv.dates = cols.time >= 0 && !isNum(csv.table.rows[0]?.[cols.time] ?? "");
    csv.span = spikes.length ? { from: spikes[0].t, to: spikes.at(-1).t } : { from: 0, to: 1 };
    if (csv.span.to <= csv.span.from) csv.span.to = csv.span.from + 1;
    csv.pos = csv.span.from;
    $("csv-info").textContent =
      `${spikes.length.toLocaleString()} spikes` +
      (skipped ? `, ${skipped} rows skipped (no usable time, value or magnet)` : "") +
      ". Spikes less than 1 s apart in playback: the newest of them plays.";
  }
  $("file").onchange = async () => {
    const f = $("file").files[0];
    if (!f) return;
    setPlaying(false);
    try {
      if (f.size > LIMITS.csvMaxBytes) throw new Error(`the file is over ${LIMITS.csvMaxBytes / 1e6} MB`);
      csv.table = parseCSV(await f.text());
      const guess = guessColumns(csv.table);
      const opts = (none) => [new Option(none, "-1"), ...csv.table.header.map((h, i) => new Option(h, String(i)))];
      colSelects[0].replaceChildren(...opts("(row number)"));
      colSelects[1].replaceChildren(...opts("(pick one)"));
      colSelects[2].replaceChildren(...opts("(0 to 6 in turn)"));
      colSelects[0].value = guess.time;
      colSelects[1].value = guess.value;
      colSelects[2].value = guess.magnet;
      rebuild(true);
    } catch (e) {
      csv.table = null;
      csv.spikes = [];
      $("csv-info").textContent = `Can't use this file: ${e.message}`;
    }
  };
  colSelects.forEach((s) => (s.onchange = () => rebuild(s !== colSelects[2])));
  ["in-min", "in-max", "out-min", "out-max"].forEach((id) => ($(id).onchange = () => mapLevels(csv.spikes, range())));
  let playS = 60; // the whole file plays in this many seconds
  $("play-s").onchange = () => {
    playS = clamp(Number($("play-s").value) || 60, LIMITS.playMinS, LIMITS.playMaxS);
    $("play-s").value = playS;
  };

  // click on the timeline (CSV): move the playhead there
  const tl = $("timeline");
  tl.onclick = (e) => {
    if (mode !== "csv" || !csv.spikes.length) return;
    csv.pos = csv.span.from + (e.offsetX / tl.clientWidth) * (csv.span.to - csv.span.from);
    pulser.clear();
  };

  // ---- every frame
  let last = performance.now();
  function frame() {
    const now = performance.now();
    const dt = Math.min(0.1, (now - last) / 1000);
    last = now;

    if (playing && mode === "random" && now >= random.next) {
      const s = { t: now, pos: Math.floor(Math.random() * 7), level: 30 + Math.round(Math.random() * 70) };
      random.spikes.push(s);
      pulser.request(s.pos, s.level);
      random.next = now + LIMITS.pulseGapMs + Math.random() * 1500; // 1 to 2.5 s apart
    }
    random.spikes = random.spikes.filter((s) => s.t > now - RANDOM_WINDOW_MS);

    if (playing && mode === "csv" && csv.spikes.length) {
      const span = csv.span.to - csv.span.from;
      const prev = csv.pos;
      csv.pos += (dt / playS) * span;
      for (const s of csv.spikes) if (s.t > prev && s.t <= csv.pos) pulser.request(s.pos, s.level);
      if (csv.pos >= csv.span.to) {
        if ($("loop").checked) csv.pos = csv.span.from - 1e-9; // the first spike plays again
        else setPlaying(false);
      }
    }

    pulser.tick(now);
    const levels = pulser.frame(now);
    drawMagnets(mag, levels);
    if (mode === "random") {
      drawTimeline(tl, random.spikes, { from: now - RANDOM_WINDOW_MS, to: now, at: now, label: (t) => (t === now ? "now" : "−30 s") }, levels);
    } else {
      const label = (t) => (csv.dates ? new Date(t).toLocaleString() : String(+t.toPrecision(6)));
      drawTimeline(tl, csv.spikes, { ...csv.span, at: csv.pos, label }, levels);
    }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
}

if (typeof document !== "undefined") main();
