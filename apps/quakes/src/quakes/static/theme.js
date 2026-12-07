// Colours for the canvases, light and dark. Everything drawn reads from T, so switching
// theme is setTheme() plus a redraw (the map's cached layers must be rebuilt).
//
// The plate groups' colours come from a palette (chosen in the footer), each with a light
// and a dark set: lighter tones on white, deeper ones on black. "pastel" is the original
// set; the others are spaced evenly in OKLCH (equal lightness looks equally bright), with
// Antarctica as a pale ice tone in all of them.

// "#rrggbb" blend: t=0 -> a, t=1 -> b
export function mix(a, b, t) {
  const p = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const [x, y] = [p(a), p(b)];
  return `#${x.map((v, i) => Math.round(v + (y[i] - v) * t).toString(16).padStart(2, "0")).join("")}`;
}

// Dim <-> lit changes (lanes, plates) ramp instead of switching: approach() moves a
// 0..1 value towards its target over upS / downS seconds, ease() softens the ends.
export function approach(v, target, dt, upS = 0.18, downS = 0.3) {
  return target > v ? Math.min(target, v + dt / upS) : Math.max(target, v - dt / downS);
}
export const ease = (x) => x * x * (3 - 2 * x);

// by position 0..6: EU NA SA AN AU AF PA
export const PALETTES = {
  pastel: {
    label: "Pastel",
    light: ["#c9d7ec", "#f2d3c4", "#eee0b6", "#dde3ea", "#cde4d0", "#e4d2e8", "#c3e2e1"],
    dark: ["#4d6f9f", "#a65a3f", "#9c8435", "#8d969d", "#4f8a5c", "#86598f", "#368683"],
  },
  sorbet: {
    label: "Sorbet",
    light: ["#bed5ff", "#ffc5b3", "#ecd293", "#d2e4f0", "#ade5b7", "#febee1", "#8ee6ea"],
    dark: ["#6991dc", "#d0765a", "#b18d2a", "#89a3b2", "#56a76a", "#c673a3", "#02a6ad"],
  },
  earth: {
    label: "Earth",
    light: ["#b1c5e9", "#e5b9ab", "#d3c39c", "#c7d3da", "#accfb2", "#dfb6cc", "#9acfd2"],
    dark: ["#6981ab", "#a57262", "#927e4e", "#808f97", "#628c6a", "#9f6f8a", "#488d91"],
  },
  vivid: {
    label: "Vivid",
    light: ["#91b7fe", "#ff9878", "#dfb127", "#a9c9de", "#67d283", "#fa8ecd", "#07d0d8"],
    dark: ["#6496f4", "#e4734f", "#bc9205", "#8aaabd", "#45b164", "#d76fad", "#0dadb4"],
  },
};

const LIGHT = {
  name: "light",
  bg: "#ffffff",
  fg: "#111111",
  // magnets
  bezel: "#111111",
  bezelW: 8,
  fluid: "#111111",
  guide: "#eeeeee",
  // mirror film: the idle lane colour with a soft diagonal sheen (4 gradient stops)
  mirror: (c) => {
    const b = mix(c, "#ffffff", 0.72); // = laneBand
    return [mix(b, "#ffffff", 0.45), b, mix(b, "#ffffff", 0.25), mix(b, "#000000", 0.07)];
  },
  tagHover: (c) => mix(c, "#555555", 0.3),
  tagEdge: "#111111",
  tagText: "#111111",
  ripple: "17,17,17",
  // map
  mapBg: "#ffffff",
  mapLine: "#7a7a7a",
  mapHot: (c) => mix(c, "#555555", 0.12),
  mapFaded: (c) => mix(c, "#ffffff", 0.55),
  dot: "17,17,17",
  label: "#333333",
  labelHot: "#111111",
  labelFaded: "#777777",
  halo: "rgba(255,255,255,0.85)",
  // timeline
  laneBand: (c) => mix(c, "#ffffff", 0.72),
  laneActive: (c) => mix(c, "#ffffff", 0.15),
  spikePlayed: (c) => mix(c, "#222222", 0.55),
  spikeUnplayed: "#c8c8c8",
  spikeCurrent: "#111111",
  grid: "rgba(0,0,0,0.06)",
  gridStrong: "rgba(0,0,0,0.16)",
  axis: "#dddddd",
  text: "#111111",
  tick: "#999999",
  tickStrong: "#555555",
  pending: "rgba(255,255,255,0.6)",
  nowBehind: "#999999",
  tipBg: "rgba(255,255,255,0.96)",
  laneName: "rgba(17,17,17,0.2)",
  laneNameOn: "rgba(17,17,17,0.72)",
  spikeText: "#444444",
  spikeTextFaint: "#b0b0b0",
};

const DARK = {
  name: "dark",
  bg: "#141414",
  fg: "#e4e4e4",
  bezel: "#4a4a4a",
  bezelW: 5,
  fluid: "#ececec",
  guide: "#262626",
  mirror: (c) => {
    const b = mix(c, "#141414", 0.62); // = laneBand
    return [mix(b, "#ffffff", 0.1), b, mix(b, "#ffffff", 0.05), mix(b, "#000000", 0.25)];
  },
  tagHover: (c) => mix(c, "#ffffff", 0.25),
  tagEdge: "#bdbdbd",
  tagText: "#f2f2f2",
  ripple: "228,228,228",
  mapBg: "#141414",
  mapLine: "#8c8c8c",
  mapHot: (c) => mix(c, "#ffffff", 0.22),
  mapFaded: (c) => mix(c, "#141414", 0.6),
  dot: "240,240,240",
  label: "#e0e0e0",
  labelHot: "#ffffff",
  labelFaded: "#9a9a9a",
  halo: "rgba(20,20,20,0.85)",
  laneBand: (c) => mix(c, "#141414", 0.62),
  laneActive: (c) => c,
  spikePlayed: (c) => mix(c, "#ffffff", 0.45),
  spikeUnplayed: "#4a4a4a",
  spikeCurrent: "#ffffff",
  grid: "rgba(255,255,255,0.06)",
  gridStrong: "rgba(255,255,255,0.18)",
  axis: "#3a3a3a",
  text: "#e4e4e4",
  tick: "#808080",
  tickStrong: "#c8c8c8",
  pending: "rgba(20,20,20,0.55)",
  nowBehind: "#808080",
  tipBg: "rgba(30,30,30,0.96)",
  laneName: "rgba(255,255,255,0.2)",
  laneNameOn: "rgba(255,255,255,0.78)",
  spikeText: "#d0d0d0",
  spikeTextFaint: "#6a6a6a",
};

export const T = { ...LIGHT, groups: PALETTES.pastel.light, textScale: 1 };
let current = { theme: "light", palette: "pastel", textScale: 1 };

// setTheme({theme: "dark"}), setTheme({palette: "vivid"}), setTheme({textScale: 1.3}), or
// any mix. textScale multiplies the canvas text (timeline, map labels); the page's own
// text follows the CSS variable --text-scale.
export function setTheme(change) {
  current = { ...current, ...change };
  if (!PALETTES[current.palette]) current.palette = "pastel";
  const dark = current.theme === "dark";
  Object.assign(T, dark ? DARK : LIGHT, {
    groups: PALETTES[current.palette][dark ? "dark" : "light"],
    textScale: current.textScale,
  });
}
