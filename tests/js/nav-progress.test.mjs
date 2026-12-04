// Unit tests for app/web/js/nav-progress.js (the top progress-bar controller).
// Run directly: `node tests/js/nav-progress.test.mjs`, or via pytest
// (test_nav_progress_js.py). The controller is driven through a fake bar element
// (just .style + .classList) so it needs no DOM. nav-progress.js has no imports.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/nav-progress.js"), "utf8");
const { createNavProgress } =
  await import("data:text/javascript," + encodeURIComponent(src));

function fakeBar() {
  const cls = new Set();
  return {
    style: {},
    classList: {
      add: (c) => cls.add(c),
      remove: (c) => cls.delete(c),
      contains: (c) => cls.has(c),
    },
    has: (c) => cls.has(c),
  };
}

let failed = 0;
// `async` because a case below awaits a timer. Passed an async body, the old
// synchronous version returned before the assertion ran: the log printed
// "ok - the bar actually hides" AND "all nav-progress tests passed", and the
// file only went red because Node's default --unhandled-rejections=throw
// killed the process afterwards. A harness that reports success and exits
// non-zero is worse than one that simply fails (round 23).
async function t(name, fn) {
  try { await fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

await t("start() shows the bar and gives it a starting width", () => {
  const bar = fakeBar();
  const np = createNavProgress(bar);
  np.start();
  assert.equal(np.active, 1);
  assert.ok(bar.has("on"));
  assert.equal(bar.style.width, "8%");
});

await t("done() at zero finishes to 100% (removal is deferred)", () => {
  const bar = fakeBar();
  const np = createNavProgress(bar);
  np.start();
  np.done();
  assert.equal(np.active, 0);
  assert.equal(bar.style.width, "100%");
  // still 'on' synchronously — it hides on a timer
  assert.ok(bar.has("on"));
});

await t("reference-counted: nested loads don't finish the bar early", () => {
  const bar = fakeBar();
  const np = createNavProgress(bar);
  np.start();              // 1
  np.start();              // 2
  assert.equal(np.active, 2);
  np.done();               // back to 1 — must NOT complete
  assert.equal(np.active, 1);
  assert.notEqual(bar.style.width, "100%");
  assert.ok(bar.has("on"));
  np.done();               // back to 0 — now it completes
  assert.equal(np.active, 0);
  assert.equal(bar.style.width, "100%");
});

await t("an extra done() never drives active below zero", () => {
  const bar = fakeBar();
  const np = createNavProgress(bar);
  np.done();
  assert.equal(np.active, 0);
});

await t("the bar actually hides after the finish timer", async () => {
  const bar = fakeBar();
  const np = createNavProgress(bar);
  np.start();
  np.done();
  await new Promise((r) => setTimeout(r, 320));
  assert.ok(!bar.has("on"));
  assert.equal(bar.style.width, "0%");
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall nav-progress tests passed");
