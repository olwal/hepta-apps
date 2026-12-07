// Canvas drawing in the HYBRIDSURFACE look. The magnets are drawn like the installation:
// a plain bezel around a plain mirror; the fluid behind it shows
// only while a magnet pulls it up. Colours come from theme.js (light or dark). The
// hexagon uses a fixed 640x640 space scaled to the canvas; text follows the screen size.

import { T, ease } from "./theme.js";

export const HEX_SIZE = 640;
const FONT = "Inter, -apple-system, 'Segoe UI', Roboto, Helvetica, sans-serif";

const HEX_C = [320, 296];
const HEX_R = 200; // the smallest at which labels stay clear of the neighbours at every size
const COIL_R = 52;
const BLOB_R = 18;
const SPIKES = 15;
const SPIKE_LEN = 33;
const MAP_CENTRE_LON = 150; // Pacific-centred, like the hexagon

// Where each group's name sits on the map (lon, lat), in the open middle of its plates.
const MAP_LABEL_AT = [
  [95, 58], // Eurasian: Siberia
  [-102, 47], // North American
  [-58, -12], // South American
  [150, -76], // Antarctic: bottom centre
  [130, -25], // Indo-Australian: Australia
  [18, 4], // African
  [-160, 14], // Pacific
];

export function magnetXY(pos) {
  if (pos === 6) return HEX_C;
  const a = ((240 + 60 * pos) * Math.PI) / 180; // y points down, so increasing angle is clockwise
  return [HEX_C[0] + HEX_R * Math.cos(a), HEX_C[1] + HEX_R * Math.sin(a)];
}

// ---- hexagon -------------------------------------------------------------------------

// The label: a square number tag on the bottom of the bezel (clickable: test pulse) and
// the name below it, two-word names on two lines. Sizes follow the screen (k = hexagon
// units per screen pixel) but are capped, so on a narrow canvas they shrink with it
// instead of running into the neighbours.
function nameLines(name) {
  const n = name.toUpperCase();
  if (n.includes(" ")) return n.split(" ");
  if (n.includes("-")) return [n.slice(0, n.indexOf("-") + 1), n.slice(n.indexOf("-") + 1)];
  return [n];
}

function labelBox(pos, name, g, k) {
  const [x, y] = magnetXY(pos);
  const font = Math.min(10.5 * k, 20);
  const tag = Math.min(16 * k, 30);
  const lineH = font * 1.25;
  const lines = nameLines(name);
  g.font = `600 ${font}px ${FONT}`;
  if ("letterSpacing" in g) g.letterSpacing = `${0.1 * font}px`;
  const tw = Math.max(...lines.map((l) => g.measureText(l).width));
  if ("letterSpacing" in g) g.letterSpacing = "0px";
  const tagTop = y + COIL_R - tag / 2;
  const nameTop = tagTop + tag + font * 0.35;
  return { x, tag, tagTop, font, lineH, lines, nameTop, w: Math.max(tw, tag), bottom: nameTop + lines.length * lineH };
}

export function hitTest(lx, ly, names, g, k) {
  for (let pos = 0; pos < 7; pos++) {
    const [x, y] = magnetXY(pos);
    if (Math.hypot(lx - x, ly - y) <= COIL_R + 5) return pos;
    const b = labelBox(pos, names[pos], g, k);
    if (Math.abs(lx - b.x) <= b.w / 2 && ly >= b.tagTop && ly <= b.bottom) return pos;
  }
  return -1;
}

export class Blob {
  constructor(pos) {
    this.pos = pos;
    this.level = 0; // 0..1, smoothed
  }

  update(target, dt) {
    const tau = target > this.level ? 0.1 : 0.3; // rises faster than it falls, like the fluid
    this.level += (target - this.level) * (1 - Math.exp(-dt / tau));
  }

  // tint: draw the fluid in the group's lit colour (its lane on the timeline while the
  // magnet is on) instead of black/white
  draw(g, t, name, k, hover, tint = false) {
    const [x, y] = magnetXY(this.pos);
    const lv = this.level;
    const color = T.groups[this.pos];
    const inner = COIL_R - T.bezelW / 2;

    // mirror film with a soft diagonal sheen, tinted like the group's idle lane on the
    // timeline (T.laneBand), so magnet, lane and plate read as one colour
    const stops = T.mirror(color);
    const m = g.createLinearGradient(x - inner, y - inner, x + inner, y + inner);
    [0, 0.45, 0.55, 1].forEach((o, i) => m.addColorStop(o, stops[i]));
    g.beginPath();
    g.arc(x, y, inner, 0, 2 * Math.PI);
    g.fillStyle = m;
    g.fill();

    // fluid behind the mirror: only visible while pulled up
    if (lv > 0.01) {
      const grow = Math.min(1, lv / 0.3) ** 0.7; // appears as the magnet starts to pull
      const spike = Math.max(0, (lv - 0.25) / 0.75);
      const base = BLOB_R * grow * (1 + 0.15 * lv);
      g.save();
      g.beginPath();
      g.arc(x, y, inner, 0, 2 * Math.PI);
      g.clip();
      g.beginPath();
      const n = 180;
      for (let i = 0; i < n; i++) {
        const a = (2 * Math.PI * i) / n;
        const phase = ((((SPIKES * a) / (2 * Math.PI) + 0.05 * Math.sin(t * 0.7)) % 1) + 1) % 1;
        const ridge = Math.max(0, 1 - Math.abs(phase - 0.5) * 3.2) ** 1.4;
        const wobble = 1 + 0.08 * Math.sin(t * 9 + a * 5) * spike;
        const r = base + SPIKE_LEN * spike * ridge * wobble;
        const px = x + r * Math.cos(a);
        const py = y + r * Math.sin(a);
        i ? g.lineTo(px, py) : g.moveTo(px, py);
      }
      g.closePath();
      g.globalAlpha = Math.min(1, lv / 0.15);
      g.fillStyle = tint ? T.laneActive(color) : T.fluid;
      g.fill();
      g.globalAlpha = 1;
      g.restore();
    }

    // plain bezel
    g.beginPath();
    g.arc(x, y, COIL_R, 0, 2 * Math.PI);
    g.lineWidth = T.bezelW;
    g.strokeStyle = T.bezel;
    g.stroke();

    // label: number tag on the bezel, name below
    const b = labelBox(this.pos, name, g, k);
    const tx = x - b.tag / 2;
    g.fillStyle = hover ? T.tagHover(color) : color;
    g.fillRect(tx, b.tagTop, b.tag, b.tag);
    const lw = Math.min(k, 2);
    g.lineWidth = lw;
    g.strokeStyle = T.tagEdge;
    g.strokeRect(tx + lw / 2, b.tagTop + lw / 2, b.tag - lw, b.tag - lw);
    g.fillStyle = T.tagText;
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.font = `700 ${b.font * 1.05}px ${FONT}`;
    g.fillText(String(this.pos), x, b.tagTop + b.tag / 2 + b.font * 0.05);
    g.fillStyle = T.fg;
    g.font = `600 ${b.font}px ${FONT}`;
    if ("letterSpacing" in g) g.letterSpacing = `${0.1 * b.font}px`;
    g.textBaseline = "top";
    b.lines.forEach((line, i) => g.fillText(line, x + 0.05 * b.font, b.nameTop + i * b.lineH));
    if ("letterSpacing" in g) g.letterSpacing = "0px";
  }
}

export class Ripple {
  constructor(pos, strength, t0) {
    Object.assign(this, { pos, strength, t0 });
  }

  draw(g, t) {
    const age = t - this.t0;
    if (age > 1.4) return false;
    const [x, y] = magnetXY(this.pos);
    const k = age / 1.4;
    g.beginPath();
    g.arc(x, y, COIL_R + 6 + (1 - (1 - k) ** 3) * 50 * (0.4 + this.strength), 0, 2 * Math.PI);
    g.lineWidth = 1.5;
    g.strokeStyle = `rgba(${T.ripple},${0.5 * (1 - k) ** 1.5})`;
    g.stroke();
    return true;
  }
}

export function drawHex(g, now, blobs, ripples, names, k, hover, tint = false) {
  g.clearRect(0, 0, HEX_SIZE, HEX_SIZE);
  const ring = [0, 1, 2, 3, 4, 5].map(magnetXY);
  g.lineWidth = k;
  g.strokeStyle = T.guide;
  g.beginPath();
  ring.forEach((p, i) => (i ? g.lineTo(...p) : g.moveTo(...p)));
  g.closePath();
  for (const p of ring) {
    g.moveTo(...HEX_C);
    g.lineTo(...p);
  }
  g.stroke();
  ripples.splice(0, ripples.length, ...ripples.filter((r) => r.draw(g, now)));
  blobs.forEach((b) => b.draw(g, now, names[b.pos], k, hover === b.pos, tint));
}

// ---- map -------------------------------------------------------------------------------

export class WorldMap {
  // Plates in their group's colour with grey boundaries and a label per group, faded
  // back; the group of the latest quake played is shown strong (none before the first). One pre-rendered
  // layer per highlighted group (7 + none), rebuilt on resize and theme change.
  constructor(plates, positionForPlate, names) {
    this.plates = plates;
    this.posOf = positionForPlate;
    this.names = names;
    this.layers = new Map();
    this.w = this.h = 0;
    this.hot = -1; // the group shown lit; on a change it fades in over the previous one
    this.prevHot = -1;
    this.hotSince = -Infinity;
  }

  resize(w, h, dpr) {
    if (w === this.w && h === this.h && dpr === this.dpr) return;
    Object.assign(this, { w, h, dpr });
    this.layers.clear();
  }

  invalidate() {
    this.layers.clear();
  }

  xy(lon, lat) {
    const x = (((lon - MAP_CENTRE_LON + 180) % 360) + 360) % 360;
    return [(x / 360) * this.w, ((90 - lat) / 180) * this.h];
  }

  layer(group) {
    if (this.layers.has(group)) return this.layers.get(group);
    const c = document.createElement("canvas");
    c.width = Math.round(this.w * this.dpr);
    c.height = Math.round(this.h * this.dpr);
    const g = c.getContext("2d");
    g.scale(this.dpr, this.dpr);
    g.fillStyle = T.mapBg;
    g.fillRect(0, 0, this.w, this.h);
    const sx = this.w / 360;
    const sy = this.h / 180;
    // Polygons drawn unwrapped twice, 360 degrees apart; the canvas clips them at the seam.
    for (const outline of [false, true]) {
      for (const p of this.plates) {
        const ring = p.rings[0];
        const pos = this.posOf(p.code);
        const color = T.groups[pos];
        for (const shift of [0, 360]) {
          const pt = ([lo, la]) => [(lo - MAP_CENTRE_LON + 180 + shift) * sx, (90 - la) * sy];
          g.beginPath();
          if (outline) {
            for (let i = 0; i < ring.length; i++) {
              const a = ring[i === 0 ? ring.length - 1 : i - 1];
              const b = ring[i];
              if (Math.abs(a[0]) >= 179.99 && Math.abs(b[0]) >= 179.99) continue; // dataset's antimeridian cut
              g.moveTo(...pt(a));
              g.lineTo(...pt(b));
            }
            g.lineWidth = 0.9;
            g.strokeStyle = T.mapLine;
            g.stroke();
          } else {
            ring.forEach((q, i) => (i ? g.lineTo(...pt(q)) : g.moveTo(...pt(q))));
            g.closePath();
            g.fillStyle = pos === group ? T.mapHot(color) : T.mapFaded(color); // nothing played yet: all off
            g.fill();
          }
        }
      }
    }
    this.drawLabels(g, group);
    this.layers.set(group, c);
    return c;
  }

  drawLabels(g, group) {
    const size = Math.max(9, Math.min(11, this.w / 48)) * (T.textScale || 1);
    g.textBaseline = "middle";
    g.textAlign = "center";
    g.lineJoin = "round";
    if ("letterSpacing" in g) g.letterSpacing = "0.1em";
    MAP_LABEL_AT.forEach(([lon, lat], pos) => {
      const hot = pos === group;
      const s = `${pos}  ${this.names[pos].toUpperCase()}`;
      g.font = `${hot ? 700 : 600} ${size}px ${FONT}`;
      const tw = g.measureText(s).width;
      let [x, y] = this.xy(lon, lat);
      x = Math.min(Math.max(x, tw / 2 + 4), this.w - tw / 2 - 4); // keep inside the map
      g.lineWidth = 3 * (T.textScale || 1);
      g.strokeStyle = T.halo;
      g.strokeText(s, x, y);
      g.fillStyle = hot ? T.labelHot : group < 0 ? T.label : T.labelFaded;
      g.fillText(s, x, y);
    });
    if ("letterSpacing" in g) g.letterSpacing = "0px";
  }

  // items: all quakes, sorted by time; those up to the playhead are dotted, fading with
  // age; focus: the latest one played (marked until the next); playing: its pulse is on.
  draw(g, now, playhead, items, focus, playing, floor) {
    if (!this.w || !this.h) return; // not laid out yet: a 0-size layer can't be drawn
    const group = focus ? focus.assignment.position : -1;
    if (group !== this.hot) [this.prevHot, this.hot, this.hotSince] = [this.hot, group, now];
    const a = ease(Math.min(1, Math.max(0, (now - this.hotSince) / 0.25)));
    if (a < 1) g.drawImage(this.layer(this.prevHot), 0, 0, this.w, this.h);
    g.globalAlpha = a;
    g.drawImage(this.layer(group), 0, 0, this.w, this.h);
    g.globalAlpha = 1;
    for (const it of items) {
      const q = it.quake;
      if (q.time > playhead) break;
      const fade = Math.max(0.35, 1 - (playhead - q.time) / 1000 / (6 * 3600));
      const [x, y] = this.xy(q.lon, q.lat);
      g.beginPath();
      g.arc(x, y, Math.max(1.5, (q.mag - floor + 1) * 1.5), 0, 2 * Math.PI);
      g.fillStyle = `rgba(${T.dot},${fade})`;
      g.fill();
    }
    if (focus) {
      const [x, y] = this.xy(focus.quake.lon, focus.quake.lat);
      g.beginPath();
      g.arc(x, y, playing ? 7 + 5 * (0.5 + 0.5 * Math.sin(now * 6)) : 7, 0, 2 * Math.PI);
      g.lineWidth = 1.25;
      g.strokeStyle = T.fg;
      g.stroke();
    }
  }
}
