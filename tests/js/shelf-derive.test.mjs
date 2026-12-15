// Unit tests for app/web/js/shelf-derive.js (the Shelf's pure focus, window,
// input and scrubber maths). Run: `node tests/js/shelf-derive.test.mjs`, or via
// pytest (tests/test_shelf_derive_js.py). No DOM: the module is loaded off disk.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/shelf-derive.js"), "utf8");
const D = await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

t("focus_clamps_at_both_ends", () => {
  assert.equal(D.clampFocus(-5, 10), 0);
  assert.equal(D.clampFocus(99, 10), 9);
  assert.equal(D.clampFocus(4, 10), 4);
  assert.equal(D.clampFocus(3, 0), 0, "an empty library has focus 0");
  assert.equal(D.clampFocus(NaN, 10), 0, "a junk index lands on the first game");
});

t("visible_window_is_bounded_for_300_games", () => {
  const count = 300, visible = 6;
  for (const focus of [0, 1, 5, 150, 293, 299]) {
    const idx = D.visibleWindow(focus, count, visible);
    assert.ok(idx.length <= 2 * visible + 1, `focus ${focus}: ${idx.length} covers`);
    assert.ok(idx.includes(focus), `focus ${focus} is in its own window`);
    assert.ok(idx.every((i) => i >= 0 && i < count), `focus ${focus} stays in range`);
  }
});

t("wheel_accumulates_to_one_step_at_60px", () => {
  assert.deepEqual(D.wheelSteps(0, 59), { steps: 0, rest: 59 });
  assert.deepEqual(D.wheelSteps(59, 1), { steps: 1, rest: 0 });
  assert.deepEqual(D.wheelSteps(0, 130), { steps: 2, rest: 10 });
  assert.deepEqual(D.wheelSteps(0, -61), { steps: -1, rest: -1 }, "scrolling back is the same");
});

t("flick_velocity_is_clamped_to_ten_steps", () => {
  assert.equal(D.flickSteps(1e6, 100), -10, "a hard flick right moves ten, not more");
  assert.equal(D.flickSteps(-1e6, 100), 10);
  assert.equal(D.flickSteps(0, 100), 0);
  // a gentle flick: -v*220/stepPx
  assert.equal(D.flickSteps(-1, 110), 2);
});

t("keep_focus_survives_a_resort", () => {
  const before = [{ id: 1 }, { id: 2 }, { id: 3 }, { id: 4 }];
  const after = [{ id: 4 }, { id: 3 }, { id: 2 }, { id: 1 }];
  assert.equal(D.keepFocus(before, after, 1), 2, "game 2 is at index 2 after the sort");
  const gone = [{ id: 9 }, { id: 1 }];
  assert.equal(D.keepFocus(before, gone, 2), 1, "a focused game that left falls back to the clamped index");
});

t("scrubber_ticks_are_at_most_one_per_pixel_column", () => {
  for (const [count, width] of [[300, 400], [5000, 240], [3, 800]]) {
    const ticks = D.scrubberTicks(count, width);
    assert.ok(ticks.length <= width, `${count} games in ${width}px: ${ticks.length} ticks`);
    const cols = ticks.map((t) => t.col);
    assert.equal(new Set(cols).size, cols.length, "no two ticks share a column");
    assert.ok(ticks.every((t) => t.index >= 0 && t.index < count));
  }
  assert.equal(D.scrubberTicks(0, 400).length, 0);
});

t("pool_slot_for_index_is_stable_across_moves", () => {
  const visible = 6, pool = 2 * visible + 2;
  // the slot a game gets depends only on its index, never on where focus is
  assert.equal(D.poolSlot(40, pool), D.poolSlot(40, pool));
  for (const focus of [0, 10, 100, 250]) {
    const slots = D.visibleWindow(focus, 300, visible).map((i) => D.poolSlot(i, pool));
    assert.equal(new Set(slots).size, slots.length, `focus ${focus}: two covers share a slot`);
    for (const i of D.visibleWindow(focus, 300, visible)) {
      assert.equal(D.poolSlot(i, pool), ((i % pool) + pool) % pool);
    }
  }
});

// ---- the engine's old copies, now tested here once (they were the engine's own) ----

t("an empty library is focus 0 and an empty window", () => {
  assert.equal(D.clampFocus(5, 0), 0);
  assert.deepEqual(D.visibleWindow(0, 0, 4), []);
  assert.equal(D.clampFocus(-3, 10), 0);
  assert.equal(D.clampFocus(99, 10), 9);
});

t("the window is bounded by visible each side, clamped to the library", () => {
  assert.deepEqual(D.visibleWindow(2, 300, 2), [0, 1, 2, 3, 4]);
  assert.deepEqual(D.visibleWindow(0, 3, 4), [0, 1, 2]);
  const w = D.visibleWindow(150, 300, 4);
  assert.equal(w.length, 9);
  assert.equal(w[0], 146);
});

t("a wheel that scrolls back to nothing is 0, never -0", () => {
  const r = D.wheelSteps(0, -30);
  assert.ok(Object.is(r.steps, 0), "steps is +0");
  assert.deepEqual(r, { steps: 0, rest: -30 });
});

t("a still flick is 0, never -0, and a zero step width moves nothing", () => {
  assert.ok(Object.is(D.flickSteps(0, 80), 0));
  assert.ok(Object.is(D.flickSteps(0.001, 80), 0), "a tiny rightward drift rounds to -0 (the || 0 keeps it +0)");
  assert.equal(D.flickSteps(1, 0), 0);
  assert.equal(D.flickSteps(-1, -5), 0);
});

t("scrubber ticks use the click's mapping: first game at the left edge, last at the right", () => {
  const ticks = D.scrubberTicks(300, 400);
  assert.equal(ticks[0].col, 0);
  assert.equal(ticks[ticks.length - 1].col, 399);
  assert.equal(D.scrubberTicks(1, 400)[0].col, 0);
});

if (failed) {
  console.error(`\n${failed} shelf-derive test(s) failed`);
  process.exit(1);
}
console.log("\nall shelf-derive tests passed");
