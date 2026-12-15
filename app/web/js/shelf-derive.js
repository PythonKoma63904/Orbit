// The Shelf's pure maths — focus, the visible window, wheel/flick → steps,
// keeping the focused game across a re-sort, scrubber ticks, pool slots.
// No DOM, no imports, so tests/js/shelf-derive.test.mjs can load it off disk
// (the same loader trick as looks.js and home-order.js). The engine and
// the styles call these; nothing here knows a style.

export const WHEEL_STEP_PX = 60;   // a mouse wheel's accumulated px per focus step
export const FLICK_MAX_STEPS = 10; // a flick never moves more than this
const FLICK_PX = 220;              // velocity → steps: -v·220 / stepPx

/** Focus index kept inside 0..count-1 (0 for an empty library or a junk value). */
export function clampFocus(index, count) {
  const n = Math.max(0, count | 0);
  if (n === 0) return 0;
  const i = Number.isFinite(index) ? Math.trunc(index) : 0;
  return Math.min(n - 1, Math.max(0, i));
}

/** The game indices that may be drawn: focus ± visible, clipped to the library. */
export function visibleWindow(focus, count, visible) {
  const n = Math.max(0, count | 0);
  if (n === 0) return [];
  const f = clampFocus(focus, n);
  const lo = Math.max(0, f - visible);
  const hi = Math.min(n - 1, f + visible);
  const out = [];
  for (let i = lo; i <= hi; i++) out.push(i);
  return out;
}

/** Accumulated wheel px → whole focus steps; the remainder carries on. */
export function wheelSteps(accum, deltaPx, stepPx = WHEEL_STEP_PX) {
  const total = accum + deltaPx;
  const steps = Math.trunc(total / stepPx);
  return { steps: steps || 0, rest: total - steps * stepPx || 0 };
}

/** A drag release's velocity (px/s, positive = dragged right) → focus steps. */
export function flickSteps(velocity, stepPx) {
  if (!(stepPx > 0)) return 0;   // no cover width, no step size: a still library
  const raw = Math.round((-velocity * FLICK_PX) / stepPx) || 0;   // `|| 0`: no -0 for a still release
  return Math.max(-FLICK_MAX_STEPS, Math.min(FLICK_MAX_STEPS, raw));
}

/**
 * After a re-sort, the focus stays on the SAME game (by id) when it is still
 * there; if it left the list, the old index is clamped into the new one.
 */
export function keepFocus(before, after, focus) {
  const id = before[clampFocus(focus, before.length)]?.id;
  const at = after.findIndex((g) => g.id === id);
  return at >= 0 ? at : clampFocus(focus, after.length);
}

/**
 * Scrubber ticks: one per pixel column at most. `col` is the column the game
 * sits in, on the SAME mapping the engine's click uses (index = round(f·(n−1)),
 * so the first game is the left edge and the last the right); the first game
 * to land in a column owns its tick.
 */
export function scrubberTicks(count, widthPx) {
  const n = Math.max(0, count | 0);
  const w = Math.max(1, Math.floor(widthPx));
  const seen = new Set();
  const ticks = [];
  for (let i = 0; i < n; i++) {
    const col = n < 2 ? 0 : Math.round((i * (w - 1)) / (n - 1));
    if (seen.has(col)) continue;
    seen.add(col);
    ticks.push({ index: i, col });
  }
  return ticks;
}

/**
 * Which pooled element draws game `index`. It depends on the index alone, so a
 * game keeps its element as focus moves; a window of 2·visible+1 consecutive
 * indices never shares a slot when the pool holds 2·visible+2.
 */
export function poolSlot(index, poolSize) {
  return ((index % poolSize) + poolSize) % poolSize;
}

// ---- which style, which library view (the settings' two readers) ---------

/** The three Shelf styles, in the order Settings lists them. Glide is first. */
export const SHELF_STYLES = ["glide", "orbit", "spines"];

/** Any value the reader does not know — junk, a typo, a hand-edited file — is Glide. */
export function shelfStyleOf(value) {
  return SHELF_STYLES.includes(value) ? value : "glide";
}

/** The desktop Library's view choice: the Wall, the List, or the Shelf. */
export const LIBRARY_VIEWS = ["grid", "list", "shelf"];

export function libraryViewOf(value) {
  return LIBRARY_VIEWS.includes(value) ? value : "grid";
}
