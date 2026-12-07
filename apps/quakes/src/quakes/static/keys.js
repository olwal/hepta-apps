// Keyboard shortcuts for the browser view, as a pure mapping so it can be tested.
//
//   Space  play / pause          End     skip to live
//   Home   back to the start     ← / →   seek 10 s of playback back / forward (10 s at
//                                        live speed, 4 h at 1,440×)
//   0–6    test that magnet
//
// Nothing while typing (input, textarea, select, contenteditable). On a focused button
// or link, Space keeps its normal meaning (activating it). Ctrl/Alt/Meta
// combinations are left to the browser.

export const STEP_MS = 10e3;

// target: "typing" | "control" (button, link) | "other"
export function shortcutFor(key, { ctrl = false, alt = false, meta = false } = {}, target = "other") {
  if (ctrl || alt || meta || target === "typing") return null;
  if (target === "control" && key === " ") return null;
  switch (key) {
    case " ":
      return { action: "playpause" };
    case "End":
      return { action: "live" };
    case "Home":
      return { action: "start" };
    case "ArrowLeft":
      return { action: "step", ms: -STEP_MS };
    case "ArrowRight":
      return { action: "step", ms: STEP_MS };
  }
  if (/^[0-6]$/.test(key)) return { action: "test", position: Number(key) };
  return null;
}

export function targetKind(el) {
  if (!el?.matches) return "other";
  if (el.isContentEditable || el.matches("input, textarea, select")) return "typing";
  if (el.matches("button, a[href], summary")) return "control";
  return "other";
}
