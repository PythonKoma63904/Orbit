// The PC's own battery beside the couch clock: GET /api/battery
// → what chrome.js paints. Only on a PC that has one; red at 15 % and under.
// Pure. Node suite: tests/js/battery-derive.test.mjs.

export const LOW_AT = 15;

/** {present, percent, charging} (or nothing yet) → {show, text, low, charging}. */
export function batteryView(status) {
  const pct = Number(status?.percent);
  if (!status?.present || status.percent == null || !Number.isFinite(pct))
    return { show: false, text: "", low: false, charging: false };
  const n = Math.round(Math.min(100, Math.max(0, pct)));
  return { show: true, text: `${n} %`, low: n <= LOW_AT, charging: !!status.charging };
}
