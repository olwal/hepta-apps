// Data side of the web version: USGS feed, plate lookup, mapping, pulse player, timing.
// Mirrors the Python modules (usgs.py, plates.py, mapping.py, source.py, hepta_common.player).
// Tables (plate groups, scales) come from the Python side via /groups.json, not copied here.

export const MAGNITUDES = ["significant", "4.5", "2.5", "1.0", "all"];
export const WINDOWS = ["hour", "day", "week", "month"];

let CONFIG = null; // /groups.json
let PLATES = []; // {code, name, rings: [[[lon, lat], ...], ...], bbox}
const POSITION_OF = new Map();

export async function loadData() {
  const [cfg, plates] = await Promise.all([
    fetch("groups.json").then((r) => r.json()),
    fetch("plates.json").then((r) => r.json()),
  ]);
  CONFIG = cfg;
  cfg.groups.forEach((g, pos) => g.codes.forEach((c) => POSITION_OF.set(c, pos)));
  PLATES = [];
  for (const f of plates.features) {
    const g = f.geometry;
    const polys = g.type === "Polygon" ? [g.coordinates] : g.coordinates;
    for (const rings of polys) {
      const lons = rings[0].map((p) => p[0]);
      const lats = rings[0].map((p) => p[1]);
      PLATES.push({
        code: f.properties.Code,
        name: f.properties.PlateName,
        rings,
        bbox: [Math.min(...lons), Math.min(...lats), Math.max(...lons), Math.max(...lats)],
      });
    }
  }
  return { config: cfg, plates: PLATES };
}

export const config = () => CONFIG;

// The magnets' strength range, in %: the weakest quake shown pulls at min, mag_max and
// above at max (the sidebar's Magnets setting; null: the Python side's level_min/max).
let LEVELS = null;
export function setLevelRange(min, max) {
  LEVELS = { min, max };
}
export const levelRange = () => LEVELS ?? { min: CONFIG.level_min, max: CONFIG.level_max };
export const levelFor = (t) => {
  const { min, max } = levelRange();
  return Math.round(min + t * (max - min));
};
export const positionForPlate = (code) => POSITION_OF.get(code);

// ---- plates ---------------------------------------------------------------

function inside(lon, lat, rings) {
  let inside = false; // even-odd over all rings, so holes count as outside
  for (const ring of rings) {
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [x1, y1] = ring[j];
      const [x2, y2] = ring[i];
      if (y1 > lat !== y2 > lat && lon < x1 + ((lat - y1) * (x2 - x1)) / (y2 - y1)) inside = !inside;
    }
  }
  return inside;
}

function distanceDeg(lon1, lat1, lon2, lat2) {
  const r = Math.PI / 180;
  const c =
    Math.sin(lat1 * r) * Math.sin(lat2 * r) + Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.cos((lon2 - lon1) * r);
  return Math.acos(Math.max(-1, Math.min(1, c))) / r;
}

export function plateAt(lon, lat) {
  lon = ((((lon + 180) % 360) + 360) % 360) - 180;
  for (const p of PLATES) {
    const [x0, y0, x1, y1] = p.bbox;
    if (x0 <= lon && lon <= x1 && y0 <= lat && lat <= y1 && inside(lon, lat, p.rings)) return p;
  }
  let best = null;
  let bestD = Infinity;
  for (const p of PLATES) {
    for (const [x, y] of p.rings[0]) {
      const d = distanceDeg(lon, lat, x, y);
      if (d < bestD) [best, bestD] = [p, d];
    }
  }
  return best;
}

// ---- mapping ----------------------------------------------------------------

function scale(mag, floor) {
  const t = (mag - floor) / (CONFIG.mag_max - floor);
  return Math.max(0, Math.min(1, t));
}

export function assign(quake, floor) {
  const plate = plateAt(quake.lon, quake.lat);
  const t = scale(quake.mag, floor);
  return {
    position: positionForPlate(plate.code),
    strength: t, // 0..1 within the magnitude range
    get level() {
      return levelFor(this.strength); // follows the strength setting, also for quakes already loaded
    },
    durationS: CONFIG.duration_min_s + t * (CONFIG.duration_max_s - CONFIG.duration_min_s),
    plateCode: plate.code,
    plateName: plate.name,
  };
}

// ---- USGS -------------------------------------------------------------------

const FEED_BASE = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary";

export async function fetchFeed(magnitude, window) {
  const r = await fetch(`${FEED_BASE}/${magnitude}_${window}.geojson`, { cache: "no-store" });
  if (!r.ok) throw new Error(`USGS ${r.status}`);
  const doc = await r.json();
  const quakes = [];
  for (const f of doc.features) {
    const p = f.properties;
    if (p.mag == null || !f.geometry) continue;
    const [lon, lat, depth] = f.geometry.coordinates;
    const ids = new Set((p.ids || "").split(",").filter(Boolean));
    ids.add(f.id);
    quakes.push({
      id: f.id,
      ids,
      time: new Date(p.time),
      mag: p.mag,
      magType: p.magType || "",
      place: p.place || "",
      lon,
      lat,
      depthKm: depth || 0,
      url: p.url || "",
      tsunami: !!p.tsunami,
    });
  }
  quakes.sort((a, b) => a.time - b.time);
  return quakes;
}

// ---- player (hepta_common.player) --------------------------------------------
// A pulse: {position, level, durationS, holdS?, tag}. With holdS it stays on after
// durationS until the next pulse arrives (switching at once) or holdS has passed.

const ATTACK_S = 0.08;
const RELEASE_S = 0.35;
const MIN_DURATION_S = 0.3;

export function envelope(t, duration) {
  if (t < 0 || t >= duration) return 0;
  const attack = Math.min(ATTACK_S, duration / 4);
  const release = Math.min(RELEASE_S, duration / 3);
  if (t < attack) return t / attack;
  if (t > duration - release) return (duration - t) / release;
  return 1;
}

export const lengthS = (p) => (p.holdS == null ? p.durationS : Math.max(p.holdS, p.durationS));

export class Player {
  constructor(speedup = 0.5) {
    this.queue = [];
    this.current = null;
    this.speedup = speedup;
    this.onStart = null; // called with each pulse as it starts (e.g. to send it to the board)
  }

  add(pulse) {
    this.queue.push(pulse);
  }

  clear() {
    this.queue = [];
    this.current = null;
  }

  frame(now) {
    let cur = this.current;
    if (cur) {
      const t = now - cur.start;
      if (t >= lengthS(cur) || (this.queue.length && t >= cur.durationS)) cur = this.current = null;
    }
    if (!cur && this.queue.length) {
      cur = this.current = this.queue.shift();
      cur.durationS = Math.max(MIN_DURATION_S, cur.durationS / (1 + this.speedup * this.queue.length));
      cur.start = now;
      this.onStart?.(cur);
    }
    const levels = [0, 0, 0, 0, 0, 0, 0];
    if (cur) levels[cur.position] = Math.round(cur.level * envelope(now - cur.start, lengthS(cur)));
    return levels;
  }
}

// ---- timing (source.py) ----------------------------------------------------------

const WINDOW_MS = { hour: 3600e3, day: 86400e3, week: 7 * 86400e3, month: 30 * 86400e3 };
export const windowMs = (w) => WINDOW_MS[w] ?? 6 * 3600e3;

export class Source {
  // The quakes and a playhead over them.
  //
  // On start it loads the past window (if any) and puts the playhead at its start; from
  // then on it polls the hour feed every pollS for new quakes, also during playback.
  // The playhead moves at `rate` times real time until it reaches now; from there it
  // follows the clock (live). It can be paused, and seek() moves it anywhere between the
  // first quake and now. update() is called every frame and hands each quake the
  // playhead passes to onItem(item, live).
  //
  // State for the UI: phase (starting | replay | live), paused, count, rate, lastPoll,
  // nextPollAt, error, items (sorted by time).
  constructor({ minMag, replay, replaySeconds, pollS }, { onItem }) {
    Object.assign(this, { minMag, replay, pollS, onItem });
    this.floor = CONFIG.feed_floor[minMag];
    this.rate = (replay === "none" ? 86400e3 : windowMs(replay)) / 1000 / replaySeconds;
    this.items = [];
    this.seen = new Set();
    this.alive = true;
    this.phase = "starting";
    this.paused = false;
    this.pos = Date.now(); // the playhead, ms since epoch
    this.start = this.pos; // earliest place to seek to
    this.lastPoll = null;
    this.nextPollAt = null;
    this.error = null;
  }

  get count() {
    return this.items.length;
  }

  stop() {
    this.alive = false;
  }

  setPoll(s) {
    this.pollS = s;
    if (this.lastPoll) this.nextPollAt = this.lastPoll.getTime() + s * 1000;
  }

  playhead() {
    return this.pos;
  }

  // How much faster than real time the playhead moves now.
  speed() {
    return this.phase === "replay" ? this.rate : 1;
  }

  setPaused(on) {
    this.paused = on;
  }

  // Move the playhead; nothing between the old and the new place is played.
  seek(t) {
    if (this.phase === "starting") return;
    this.pos = Math.max(this.start, Math.min(Date.now(), t));
    this.phase = this.pos >= Date.now() - 500 ? "live" : "replay";
  }

  // Move the playhead by ms of playback time (keyboard ← / →): ms × the playback rate
  // while behind real time (10 s at 1,440× is 4 h), ms at live. Clamped to [start, now];
  // forward at live does nothing; back from live leaves live mode, like a click on the
  // timeline. Returns whether it moved.
  step(ms) {
    if (this.phase === "starting") return false;
    if (ms > 0 && this.pos >= Date.now() - 500) return false;
    this.seek(this.pos + ms * (this.phase === "replay" ? this.rate : 1));
    return true;
  }

  goLive() {
    this.paused = false;
    this.seek(Date.now());
  }

  // The latest quake at or before the playhead.
  lastBefore(t = this.pos) {
    let found = null;
    for (const it of this.items) {
      if (it.quake.time > t) break;
      found = it;
    }
    return found;
  }

  update(dtS) {
    if (this.phase === "starting") return;
    const now = Date.now();
    const prev = this.pos;
    if (!this.paused) {
      if (this.phase === "live") this.pos = now;
      else {
        this.pos = Math.min(now, this.pos + dtS * 1000 * this.rate);
        if (this.pos >= now) this.phase = "live";
      }
    }
    if (this.pos > prev) {
      for (const it of this.items) {
        const t = it.quake.time.getTime();
        if (t > this.pos) break;
        if (t > prev) this.onItem(it, false);
      }
    }
  }

  add(quakes, replayed) {
    const fresh = [];
    for (const q of quakes) {
      if ([...q.ids].some((id) => this.seen.has(id))) continue;
      q.ids.forEach((id) => this.seen.add(id));
      fresh.push({ quake: q, assignment: assign(q, this.floor), replayed });
    }
    if (!fresh.length) return;
    this.items.push(...fresh);
    this.items.sort((a, b) => a.quake.time - b.quake.time);
    // Quakes reported late land behind the playhead: live, they play on arrival.
    if (this.phase === "live" && !this.paused) {
      for (const it of fresh) if (it.quake.time <= this.pos) this.onItem(it, true);
    }
  }

  async sleep(s) {
    await new Promise((r) => setTimeout(r, Math.max(0, s * 1000)));
    return this.alive;
  }

  async run() {
    if (this.replay !== "none") {
      try {
        const backlog = await fetchFeed(this.minMag, this.replay);
        if (!this.alive) return;
        this.add(backlog, true);
      } catch (e) {
        this.error = `USGS fetch failed: ${e.message}`;
      }
      if (!this.alive) return;
      this.start = Date.now() - windowMs(this.replay);
      this.pos = this.start;
      this.phase = this.items.length ? "replay" : "live";
      if (!this.items.length) this.pos = Date.now();
    } else {
      this.phase = "live";
    }

    this.nextPollAt = Date.now() + (this.replay === "none" ? 0 : this.pollS * 1000);
    while (this.alive) {
      if (Date.now() >= this.nextPollAt) {
        try {
          const fresh = await fetchFeed(this.minMag, "hour");
          if (!this.alive) return;
          this.error = null;
          this.add(fresh, false);
        } catch (e) {
          this.error = `USGS fetch failed: ${e.message}`;
        }
        this.lastPoll = new Date();
        this.nextPollAt = Date.now() + this.pollS * 1000;
      }
      if (!(await this.sleep(0.25))) return;
    }
  }
}
