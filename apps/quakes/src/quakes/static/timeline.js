// A scrolling, zoomable timeline with one lane per magnet (plate group). Each quake is a
// spike in its lane, height = magnitude, labelled "5.1 JP" where there is room. The lane
// names sit inside the lanes as large faint text; the lane of the magnet that is on
// lights up and shows its level.
//
// - Follow mode (default) keeps the playhead near the right edge, so the timeline
//   scrolls with playback, and live it creeps along in real time.
// - Wheel zooms around the pointer; horizontal wheel or drag pans (and stops following).
// - A click (without dragging) moves the playhead there: onSeek(time).
// - Quakes ahead of the playhead are pale; the one playing is drawn strongest. A shaded
//   band between the playhead and "now" shows how far behind real time playback is.

import { T, approach, ease, mix } from "./theme.js";

const FONT = "Inter, -apple-system, 'Segoe UI', Roboto, Helvetica, sans-serif";
const MIN_SPAN = 10 * 60e3;
const MAX_SPAN = 35 * 86400e3;
const FOLLOW_AT = 0.85; // playhead position in follow mode, fraction of the width
const MAG_TOP = 8.0;
// sizes that follow the text scale (T.textScale, the sidebar's "Text size")
const px = (n) => n * (T.textScale || 1);
const AXIS_H = () => px(20);
const TOP_H = () => px(16); // marker labels
const STEPS = [5, 10, 15, 30, 60, 120, 180, 360, 720, 1440, 2880, 10080].map((m) => m * 60e3);

export class Timeline {
  constructor(canvas, followButton, names, { onSeek, codeOf }) {
    this.c = canvas;
    this.g = canvas.getContext("2d");
    this.followButton = followButton;
    this.names = names;
    this.onSeek = onSeek;
    this.codeOf = codeOf; // item -> "JP" or ""
    this.items = [];
    this.floor = 4.5;
    this.span = 8 * 3600e3;
    this.end = Date.now();
    this.follow = true;
    this.hover = null; // pointer {x, y}
    this.w = this.h = 0;
    this.lit = [0, 0, 0, 0, 0, 0, 0]; // each lane's dim -> lit ramp, 0..1
    this.lastDraw = performance.now();
    this.bind();
  }

  setData(items, floor, spanMs) {
    this.items = items;
    this.floor = floor;
    this.span = clamp(spanMs, MIN_SPAN, MAX_SPAN);
    this.setFollow(true);
  }

  setFollow(on) {
    this.follow = on;
    this.followButton.classList.toggle("hidden", on);
  }

  resize(dpr) {
    this.w = this.c.clientWidth;
    this.h = this.c.clientHeight;
    this.c.width = Math.round(this.w * dpr);
    this.c.height = Math.round(this.h * dpr);
    this.g.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  bind() {
    const c = this.c;
    c.addEventListener(
      "wheel",
      (e) => {
        e.preventDefault();
        const t = this.timeAt(e.offsetX);
        if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
          this.end += (e.deltaX / this.w) * this.span;
        } else {
          const span = clamp(this.span * Math.exp(e.deltaY * 0.0015), MIN_SPAN, MAX_SPAN);
          this.end = t + ((this.end - t) * span) / this.span; // keep the time under the pointer
          this.span = span;
        }
        this.setFollow(false);
      },
      { passive: false },
    );
    let drag = null;
    c.addEventListener("pointerdown", (e) => {
      drag = { x: e.clientX, end: this.end, moved: false };
      c.setPointerCapture(e.pointerId);
    });
    c.addEventListener("pointermove", (e) => {
      this.hover = { x: e.offsetX, y: e.offsetY };
      if (!drag) return;
      const dx = e.clientX - drag.x;
      if (Math.abs(dx) > 3) drag.moved = true;
      if (drag.moved) {
        this.end = drag.end - (dx / this.w) * this.span;
        this.setFollow(false);
      }
    });
    c.addEventListener("pointerup", (e) => {
      if (drag && !drag.moved) this.onSeek?.(this.timeAt(e.offsetX));
      drag = null;
    });
    c.addEventListener("pointercancel", () => (drag = null));
    c.addEventListener("pointerleave", () => (this.hover = null));
    this.followButton.addEventListener("click", () => this.setFollow(true));
  }

  x(t) {
    return ((t - (this.end - this.span)) / this.span) * this.w;
  }

  timeAt(x) {
    return this.end - this.span + (x / this.w) * this.span;
  }

  get laneH() {
    return (this.h - TOP_H() - AXIS_H()) / 7;
  }

  laneTop(pos) {
    return TOP_H() + pos * this.laneH;
  }

  spikeH(m) {
    const lo = this.floor - 0.5;
    return ((clamp(m, lo, MAG_TOP) - lo) / (MAG_TOP - lo)) * (this.laneH - 6);
  }

  // playhead, now: ms since epoch; current: the item playing (or null);
  // mode: {live, paused, speed}; frame: the 7 levels being sent, in %
  draw(playhead, now, current, mode, frame) {
    const { g, w, h } = this;
    if (!w || !h) return;
    if (this.follow) this.end = playhead + this.span * (1 - FOLLOW_AT);
    const base = h - AXIS_H();
    const lh = this.laneH;
    g.clearRect(0, 0, w, h);

    // lanes: a band in the group's colour, stronger while its magnet is on (ramped)
    const tNow = performance.now();
    const dt = Math.min(0.1, (tNow - this.lastDraw) / 1000);
    this.lastDraw = tNow;
    const lit = this.lit.map((v, p) => (this.lit[p] = approach(v, frame[p] > 0 ? 1 : 0, dt))).map(ease);
    for (let p = 0; p < 7; p++) {
      const c = T.groups[p];
      g.fillStyle = lit[p] > 0 ? mix(T.laneBand(c), T.laneActive(c), lit[p]) : T.laneBand(c);
      g.fillRect(0, this.laneTop(p) + 1, w, lh - 2);
    }

    // lane names, large and faint, fixed behind the spikes
    const nameSize = Math.min(lh * 0.62, clamp(lh * 0.42 * px(1), px(11), px(28)));
    g.textBaseline = "middle";
    g.textAlign = "left";
    if ("letterSpacing" in g) g.letterSpacing = `${nameSize * 0.06}px`;
    for (let p = 0; p < 7; p++) {
      const mid = this.laneTop(p) + lh / 2;
      g.font = `700 ${nameSize}px ${FONT}`;
      g.fillStyle = T.laneName;
      const label = `${p}  ${this.names[p].toUpperCase()}`;
      g.fillText(label, 10, mid + 1);
      if (lit[p] > 0) {
        g.globalAlpha = lit[p]; // the strong name fades in over the faint one
        g.fillStyle = T.laneNameOn;
        g.fillText(label, 10, mid + 1);
        if (frame[p] > 0) {
          const x = 10 + g.measureText(label).width + nameSize * 0.6;
          g.font = `600 ${nameSize * 0.75}px ${FONT}`;
          g.fillText(`${frame[p]}%`, x, mid + 1);
        }
        g.globalAlpha = 1;
      }
    }
    if ("letterSpacing" in g) g.letterSpacing = "0px";

    // not yet played: playhead .. now
    if (now - playhead > 1000) {
      const x0 = Math.max(0, this.x(playhead));
      const x1 = Math.min(w, this.x(now));
      if (x1 > x0) {
        g.fillStyle = T.pending;
        g.fillRect(x0, TOP_H(), x1 - x0, base - TOP_H());
      }
    }

    // time axis
    const step = STEPS.find((s) => w / (this.span / s) >= 70) ?? STEPS.at(-1);
    const start = this.end - this.span;
    const d = new Date(start);
    d.setHours(0, 0, 0, 0);
    let t = d.getTime();
    while (t < start) t += step;
    g.textAlign = "center";
    g.textBaseline = "top";
    for (; t <= this.end; t += step) {
      const x = Math.round(this.x(t)) + 0.5;
      const dt = new Date(t);
      const midnight = dt.getHours() === 0 && dt.getMinutes() === 0;
      g.fillStyle = midnight ? T.gridStrong : T.grid;
      g.fillRect(x, TOP_H(), 1, base - TOP_H());
      g.fillStyle = midnight ? T.tickStrong : T.tick;
      g.font = `${midnight ? 600 : 500} ${px(10)}px ${FONT}`;
      const lab =
        midnight || step >= 86400e3
          ? dt.toLocaleDateString(undefined, { month: "short", day: "numeric" })
          : dt.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
      g.fillText(lab, x, base + px(5));
    }
    g.fillStyle = T.axis;
    g.fillRect(0, base, w, 1);

    // spikes
    let hover = null;
    let hoverD = 7;
    const hoverLane = this.hover ? Math.floor((this.hover.y - TOP_H()) / lh) : -1;
    const visible = [];
    for (const it of this.items) {
      const q = it.quake;
      const x = this.x(q.time);
      if (x < -5 || x > w + 5) continue;
      const pos = it.assignment.position;
      const y0 = this.laneTop(pos) + lh - 2;
      const y = y0 - this.spikeH(q.mag);
      const isCur = it === current;
      const played = q.time <= playhead;
      g.strokeStyle = g.fillStyle = isCur ? T.spikeCurrent : played ? T.spikePlayed(T.groups[pos]) : T.spikeUnplayed;
      g.lineWidth = isCur ? 2 : 1.25;
      g.beginPath();
      g.moveTo(x, y0);
      g.lineTo(x, y);
      g.stroke();
      g.beginPath();
      g.arc(x, y, isCur ? 3 : 1.8, 0, 2 * Math.PI);
      g.fill();
      visible.push({ it, x, y, pos, isCur, played });
      if (this.hover && pos === hoverLane && Math.abs(x - this.hover.x) < hoverD) {
        [hover, hoverD] = [it, Math.abs(x - this.hover.x)];
      }
    }
    this.spikeLabels(visible);

    // markers: now, and the playhead when it isn't now
    const behind = now - playhead > 1500;
    this.marker(now, behind ? T.nowBehind : T.fg, mode.live && !mode.paused ? "LIVE" : "NOW", behind);
    if (behind || mode.paused) {
      const text = mode.paused ? "PAUSED" : `PLAYBACK ×${Math.round(mode.speed).toLocaleString()}`;
      this.marker(playhead, T.fg, text, false);
    }

    if (hover) this.tooltip(hover, now);
  }

  // "5.1 JP" above spikes where there is room; bigger quakes get their label first.
  spikeLabels(visible) {
    const g = this.g;
    g.textBaseline = "middle";
    g.textAlign = "left";
    const taken = Array.from({ length: 7 }, () => []);
    visible.sort((a, b) => (b.isCur - a.isCur) || b.it.quake.mag - a.it.quake.mag);
    for (const v of visible) {
      const code = this.codeOf(v.it);
      const s = `${v.it.quake.mag.toFixed(1)}${code ? ` ${code}` : ""}`;
      g.font = `${v.isCur ? 700 : 500} ${px(10)}px ${FONT}`;
      const tw = g.measureText(s).width;
      const x0 = v.x + 4;
      const x1 = x0 + tw + 4;
      if (x1 > this.w) continue;
      const lane = taken[v.pos];
      if (!v.isCur && lane.some(([a, b]) => x0 < b && a < x1)) continue;
      lane.push([x0, x1]);
      const top = this.laneTop(v.pos);
      g.fillStyle = v.isCur ? T.fg : v.played ? T.spikeText : T.spikeTextFaint;
      g.fillText(s, x0, Math.max(v.y, top + px(7)));
    }
  }

  marker(tm, color, text, dash) {
    const { g, w } = this;
    const x = Math.round(this.x(tm)) + 0.5;
    if (x < 0 || x > w) return;
    g.strokeStyle = color;
    g.lineWidth = 1;
    g.setLineDash(dash ? [3, 3] : []);
    g.beginPath();
    g.moveTo(x, TOP_H() - 3);
    g.lineTo(x, this.h - AXIS_H());
    g.stroke();
    g.setLineDash([]);
    g.font = `600 ${px(10)}px ${FONT}`;
    if ("letterSpacing" in g) g.letterSpacing = "1px";
    g.fillStyle = color;
    g.textBaseline = "top";
    const right = x > w - px(110);
    g.textAlign = right ? "right" : "left";
    g.fillText(text, x + (right ? -4 : 4), 1);
    if ("letterSpacing" in g) g.letterSpacing = "0px";
  }

  tooltip(it, now) {
    const { g, w } = this;
    const q = it.quake;
    const when = q.time.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
    const s = `M${q.mag.toFixed(1)} · ${q.place} · ${when}, ${ago(q.time, now)}`;
    g.font = `500 ${px(11)}px ${FONT}`;
    const tw = Math.min(g.measureText(s).width, w - 16);
    const x = clamp(this.x(q.time) - tw / 2 - 6, 0, w - tw - 14);
    const lane = this.laneTop(it.assignment.position);
    const bh = Math.round(px(20));
    const y = lane > this.h / 2 ? lane - bh - 4 : lane + this.laneH + 2;
    g.fillStyle = T.tipBg;
    g.fillRect(x, y, tw + 12, bh);
    g.strokeStyle = T.fg;
    g.lineWidth = 1;
    g.strokeRect(x + 0.5, y + 0.5, tw + 11, bh - 1);
    g.fillStyle = T.fg;
    g.textAlign = "left";
    g.textBaseline = "middle";
    g.fillText(s, x + 6, y + bh / 2 + 0.5, tw);
  }
}

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

export function ago(date, now = Date.now()) {
  const s = Math.max(0, (now - date) / 1000);
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${(s / 3600).toFixed(1)} h ago`;
  return `${(s / 86400).toFixed(1)} d ago`;
}
