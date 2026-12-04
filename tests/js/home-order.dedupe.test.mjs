// Unit tests for dedupeShelves() in app/web/js/home-order.js (round 7).
// Run directly: `node tests/js/home-order.dedupe.test.mjs`, or via pytest.
//
// Why it exists: measured on a real Home, "Make a dent — from your pile"
// held 12 games and ALL 12 were also in "Top rated in your library" directly
// below it. "You haven't touched these yet" shared 9 with "Recently added"
// and 5 with "Because you like Indie". The fix was approved.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/home-order.js"), "utf8");
const { dedupeShelves, DEDUPE_SHELVES } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const g = (id) => ({ id });
const ids = (list) => list.map((x) => x.id);

t("a shelf drops the games a shelf ABOVE it already showed", () => {
  const out = dedupeShelves([
    { key: "untouched", list: [g(1), g(2), g(3), g(4)] },
    { key: "top_rated", list: [g(3), g(4), g(5), g(6), g(7)] },
  ]);
  assert.deepEqual(ids(out[0].list), [1, 2, 3, 4]);   // the first shelf is untouched
  assert.deepEqual(ids(out[1].list), [5, 6, 7]);
});

t("only the discovery shelves take part — identity shelves are left alone", () => {
  // "Jump back in" and "Favorites" are the point, not a discovery feed: if
  // both of a user's two favourites were in Jump back in, dedupe would empty the
  // Favorites row entirely.
  const out = dedupeShelves([
    { key: "continue_playing", list: [g(1), g(2)] },
    { key: "favorites", list: [g(1), g(2)] },
    { key: "top_rated", list: [g(1), g(2), g(3), g(4), g(5)] },
  ]);
  assert.deepEqual(ids(out[0].list), [1, 2]);
  assert.deepEqual(ids(out[1].list), [1, 2], "favorites must keep its games");
  // ...but a discovery shelf still skips what the identity shelves showed
  assert.deepEqual(ids(out[2].list), [3, 4, 5]);
});

t("a shelf reduced below the minimum is dropped, not shown half-empty", () => {
  const out = dedupeShelves([
    { key: "untouched", list: [g(1), g(2), g(3), g(4), g(5)] },
    { key: "backlog", list: [g(1), g(2), g(3), g(4)] },      // -> 0 left
    { key: "top_rated", list: [g(1), g(2), g(6), g(7), g(8)] }, // -> 3 left
  ], { min: 3 });
  assert.deepEqual(out.map((s) => s.key), ["untouched", "top_rated"]);
  assert.deepEqual(ids(out[1].list), [6, 7, 8]);
});

t("a dropped shelf does not 'use up' its games for the shelves below it", () => {
  // backlog vanishes (too few left), so the games it would have shown are
  // still fair game further down — otherwise a dropped row silently thins
  // every row under it.
  const out = dedupeShelves([
    { key: "untouched", list: [g(1), g(2), g(3)] },
    { key: "backlog", list: [g(1), g(2), g(3), g(9)] },   // -> [9], dropped
    { key: "added", list: [g(9), g(10), g(11)] },
  ], { min: 3 });
  assert.deepEqual(out.map((s) => s.key), ["untouched", "added"]);
  assert.deepEqual(ids(out[1].list), [9, 10, 11], "9 must survive");
});

t("the shelf that keeps a game is the FIRST one in display order", () => {
  const out = dedupeShelves([
    { key: "top_rated", list: [g(7), g(8), g(9)] },
    { key: "untouched", list: [g(7), g(8), g(9), g(10), g(11), g(12)] },
  ]);
  assert.deepEqual(ids(out[0].list), [7, 8, 9]);
  assert.deepEqual(ids(out[1].list), [10, 11, 12]);
});

t("the minimum is 3 by default — a two-card shelf looks broken", () => {
  const out = dedupeShelves([
    { key: "untouched", list: [g(1), g(2), g(3)] },
    { key: "top_rated", list: [g(1), g(2), g(3), g(4), g(5)] },  // -> 2 left
  ]);
  assert.deepEqual(out.map((s) => s.key), ["untouched"]);
});

t("empty input, unknown keys and missing lists are handled", () => {
  assert.deepEqual(dedupeShelves([]), []);
  assert.deepEqual(dedupeShelves(null), []);
  const out = dedupeShelves([
    { key: "mystery", list: [g(1)] },
    { key: "top_rated", list: [g(1), g(2), g(3), g(4)] },
  ]);
  // an unknown key is treated as an identity shelf: never thinned, and its
  // games are still claimed so the discovery rows below don't repeat them
  assert.deepEqual(ids(out[0].list), [1]);
  assert.deepEqual(ids(out[1].list), [2, 3, 4]);
});

t("DEDUPE_SHELVES names the discovery rows only", () => {
  assert.ok(DEDUPE_SHELVES.includes("top_rated"));
  assert.ok(DEDUPE_SHELVES.includes("backlog"));
  assert.ok(!DEDUPE_SHELVES.includes("favorites"));
  assert.ok(!DEDUPE_SHELVES.includes("continue_playing"));
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall dedupe tests passed");
