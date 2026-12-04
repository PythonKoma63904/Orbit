// Unit tests for app/web/js/scroll-trail.js (the router's "where was I?" memory).
// Run directly: `node tests/js/scroll-trail.test.mjs`, or via pytest
// (test_scroll_trail_js.py). scroll-trail.js has no imports and no DOM.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/scroll-trail.js"), "utf8");
const { makeScrollTrail } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

t("the first page of a session has nothing to restore", () => {
  const trail = makeScrollTrail();
  assert.equal(trail.go(null, 0, "library"), null);
});

t("a fresh page starts at the top", () => {
  const trail = makeScrollTrail();
  assert.equal(trail.go("library", 640, "game/1"), null);
});

t("back returns to the exact spot", () => {
  const trail = makeScrollTrail();
  trail.go("library", 640, "game/1");
  assert.equal(trail.go("game/1", 90, "library"), 640);
});

t("back works three pages deep", () => {
  const trail = makeScrollTrail();
  trail.go("a", 10, "b");
  trail.go("b", 20, "c");
  trail.go("c", 30, "d");
  assert.equal(trail.go("d", 1, "c"), 30);
  assert.equal(trail.go("c", 31, "b"), 20);
  assert.equal(trail.go("b", 21, "a"), 10);
});

t("anything older than three pages starts fresh", () => {
  const trail = makeScrollTrail();
  trail.go("a", 10, "b");
  trail.go("b", 20, "c");
  trail.go("c", 30, "d");
  trail.go("d", 40, "e");                       // `a` has fallen off the end
  assert.equal(trail.go("e", 1, "d"), 40);
  assert.equal(trail.go("d", 41, "c"), 30);
  assert.equal(trail.go("c", 31, "b"), 20);
  assert.equal(trail.go("b", 21, "a"), null);
});

t("a link to an older page that is NOT the previous one starts at the top", () => {
  // This is the finding: it used to restore ANY of the last three pages, so
  // opening Library from Settings, three pages after leaving it scrolled, put
  // the user halfway down a wall they had not asked to return to.
  const trail = makeScrollTrail();
  trail.go("library", 900, "game/1");
  trail.go("game/1", 0, "settings");
  assert.equal(trail.go("settings", 0, "library"), null);
});

t("forward after back restores the page you came back from", () => {
  const trail = makeScrollTrail();
  trail.go("a", 10, "b");
  assert.equal(trail.go("b", 77, "a"), 10);     // back
  assert.equal(trail.go("a", 12, "b"), 77);     // forward
});

t("a new page forgets the forward history", () => {
  const trail = makeScrollTrail();
  trail.go("a", 10, "b");
  trail.go("b", 77, "a");                       // back; `b` is now ahead
  assert.equal(trail.go("a", 12, "c"), null);   // somewhere new
  assert.equal(trail.go("c", 0, "b"), null);    // `b` is no longer ahead
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
console.log("\nall scroll-trail tests passed");
