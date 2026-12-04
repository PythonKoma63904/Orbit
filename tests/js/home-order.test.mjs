// Unit tests for app/web/js/home-order.js (the declarative Home shelf order).
// Run directly: `node tests/js/home-order.test.mjs`, or via pytest
// (test_home_order_js.py). home-order.js has no imports, so we load it straight
// off disk as a data: URL (mirrors text.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/home-order.js"), "utf8");
const { HOME_ROW_ORDER, orderRows } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

// patch_notes was REMOVED from Home entirely (feedback round, 2a) —
// per-game updates live on each game page instead.
t("declares the approved shelf order with Free-to-grab above the Steam sale", () => {
  assert.deepEqual(HOME_ROW_ORDER, [
    "collections", "continue_playing", "untouched", "favorites", "free", "deals",
    "wishlist_drops", "coming_up", "coming", "backlog",
    "top_rated", "updated", "added", "recommended",
  ]);
});

t("coming-up (wave 4) sits between the price drops and coming-soon", () => {
  assert.equal(HOME_ROW_ORDER.indexOf("coming_up"),
    HOME_ROW_ORDER.indexOf("wishlist_drops") + 1);
});

t("a custom order (wave 8) leads; unmentioned keys keep canonical order", () => {
  const present = ["collections", "favorites", "deals", "added"];
  assert.deepEqual(orderRows(present, ["deals", "collections"]),
    ["deals", "collections", "favorites", "added"]);
  // junk keys in a saved order are ignored; empty custom = canonical
  assert.deepEqual(orderRows(present, ["bogus"]),
    ["collections", "favorites", "deals", "added"]);
  assert.deepEqual(orderRows(present, null),
    ["collections", "favorites", "deals", "added"]);
});


t("wishlist price drops sit right under the Steam sale", () => {
  assert.equal(HOME_ROW_ORDER.indexOf("wishlist_drops"),
    HOME_ROW_ORDER.indexOf("deals") + 1);
});

t("the backlog teaser leads the rest (right after coming-soon)", () => {
  assert.equal(HOME_ROW_ORDER.indexOf("backlog"),
    HOME_ROW_ORDER.indexOf("coming") + 1);
});

t("Collections leads the shelves (before 'Jump back in')", () => {
  assert.equal(HOME_ROW_ORDER[0], "collections");
  assert.ok(HOME_ROW_ORDER.indexOf("collections")
    < HOME_ROW_ORDER.indexOf("continue_playing"));
});

t("Favourites sits immediately after 'You haven't touched these yet'", () => {
  assert.equal(HOME_ROW_ORDER.indexOf("favorites"),
    HOME_ROW_ORDER.indexOf("untouched") + 1);
});

t("Free-to-grab sits just under Favourites, with the Steam sale right after it", () => {
  assert.equal(HOME_ROW_ORDER.indexOf("free"), HOME_ROW_ORDER.indexOf("favorites") + 1);
  assert.equal(HOME_ROW_ORDER.indexOf("deals"), HOME_ROW_ORDER.indexOf("free") + 1);
});

t("with the top rows present, Favourites is 4th and Free-to-grab + Steam follow", () => {
  const got = orderRows(["collections", "continue_playing", "untouched",
    "favorites", "free", "deals", "added"]);
  assert.deepEqual(got.slice(0, 6),
    ["collections", "continue_playing", "untouched", "favorites", "free", "deals"]);
  assert.equal(got.indexOf("favorites"), 3);
});

t("orderRows keeps the canonical order and skips absent keys", () => {
  // no collections (none defined) → continue_playing leads; favourites stays 3rd-of-present
  assert.deepEqual(
    orderRows(["added", "favorites", "continue_playing", "untouched"]),
    ["continue_playing", "untouched", "favorites", "added"]);
});

t("orderRows accepts a Set, an array, or an object map of present keys", () => {
  const expected = ["collections", "favorites"];   // canonical order, not input order
  assert.deepEqual(orderRows(new Set(["favorites", "collections"])), expected);
  assert.deepEqual(orderRows(["favorites", "collections"]), expected);
  assert.deepEqual(orderRows({ favorites: {}, collections: {}, untouched: null }), expected);
});

t("orderRows ignores unknown keys", () => {
  assert.deepEqual(orderRows(["favorites", "bogus", "collections"]), ["collections", "favorites"]);
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall home-order tests passed");
