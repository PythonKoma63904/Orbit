// Unit tests for the pure parts of app/web/js/shelf/engine.js that are NOT in
// shelf-derive.js: the window plan, the key → intent map and the timers that obey
// idle. The focus / window / wheel / flick / scrubber maths is tested ONCE, in
// tests/js/shelf-derive.test.mjs. The DOM half is tests/test_ui_shelf_engine.py.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
// The engine imports ../idle.js, ../shelf-derive.js and ../theme.js (stubbed: no DOM). Neither has a top-level
// DOM use, so both load from data: URLs once their relative imports are rewritten.
const load = (rel) => readFileSync(join(here, "../../app/web/js", rel), "utf8");
const dataUrl = (src) => "data:text/javascript," + encodeURIComponent(src);
const idleUrl = dataUrl(load("idle.js"));
const deriveUrl = dataUrl(load("shelf-derive.js"));
const engineSrc = load("shelf/engine.js")
  .replace('"../idle.js"', JSON.stringify(idleUrl))
  .replace('"../shelf-derive.js"', JSON.stringify(deriveUrl))
  .replace('"../theme.js"', JSON.stringify(dataUrl("export function motionReduced() { return false; }")));   // no DOM here
const E = await import(dataUrl(engineSrc));
const D = await import(deriveUrl);

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

t("the engine's window plan uses the derive's window (one implementation)", () => {
  const before = D.visibleWindow(150, 300, 4);
  const after = D.visibleWindow(151, 300, 4);
  assert.equal(before.length, 9);
  const plan = E.planWindow(before, after);
  assert.deepEqual(plan.enter, [155]);
  assert.deepEqual(plan.leave, [146]);
  assert.equal(plan.keep.length, 8);
});

t("a pool element stays with its index across moves (planWindow keeps the overlap)", () => {
  const plan = E.planWindow([1, 2, 3], [2, 3, 4]);
  assert.deepEqual(plan.keep, [2, 3]);
  assert.deepEqual(plan.enter, [4]);
  assert.deepEqual(plan.leave, [1]);
});

t("keys map to intents: arrows step, paging steps 8, Home/End jump", () => {
  assert.deepEqual(E.intentForKey("ArrowLeft"), { step: -1 });
  assert.deepEqual(E.intentForKey("ArrowRight"), { step: 1 });
  assert.deepEqual(E.intentForKey("PageDown"), { step: 8 });
  assert.deepEqual(E.intentForKey("PageUp"), { step: -8 });
  assert.deepEqual(E.intentForKey("Home"), { to: "first" });
  assert.deepEqual(E.intentForKey("End"), { to: "last" });
});

t("Enter is an act, never a play: the engine decides what it opens", () => {
  assert.deepEqual(E.intentForKey("Enter"), { act: true });
  assert.equal(E.intentForKey("p"), null);
});

t("timers refuse to start while asleep and cancel when they fall asleep", () => {
  const fired = [];
  const cleared = [];
  let asleep = true;
  let next = 1;
  const timers = E.makeTimers({
    isAsleep: () => asleep,
    setTimeout: (f) => { const id = next++; fired.push({ id, f }); return id; },
    clearTimeout: (id) => cleared.push(id),
  });
  assert.equal(timers.schedule(() => {}, 100), 0, "asleep: nothing is scheduled");
  assert.equal(fired.length, 0);
  asleep = false;
  timers.schedule(() => {}, 100);
  timers.schedule(() => {}, 100);
  assert.equal(timers.pending, 2);
  timers.cancel();
  assert.deepEqual(cleared.sort(), [1, 2], "sleeping cancels every pending timer");
  assert.equal(timers.pending, 0);
});

t("a timer that fires leaves the pending set", () => {
  const pending = [];
  const timers = E.makeTimers({
    isAsleep: () => false,
    setTimeout: (f) => { pending.push(f); return pending.length; },
    clearTimeout: () => {},
  });
  let ran = 0;
  timers.schedule(() => ran++, 10);
  assert.equal(timers.pending, 1);
  pending[0]();
  assert.equal(ran, 1);
  assert.equal(timers.pending, 0);
});

if (failed) {
  console.error(`\n${failed} shelf-engine test(s) failed`);
  process.exit(1);
}
console.log("\nall shelf-engine tests passed");
