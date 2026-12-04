// Unit tests for app/web/js/wishlist-sort.js (pure wishlist ordering).
// Run directly: `node tests/js/wishlist-sort.test.mjs`, or via pytest
// (test_wishlist_sort_js.py). No imports, so load it straight off disk.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/wishlist-sort.js"), "utf8");
const { sortWishlist, WISHLIST_SORTS } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const rows = [
  { title: "Zeta", added_at: "2026-01-01", last_price_cents: 500,
    last_price_cut: 10, release_date: "2024-05-05", tier: "someday" },
  { title: "alpha", added_at: "2026-03-01", last_price_cents: 2000,
    last_price_cut: 75, release_date: "2026-01-01", tier: "must" },
  { title: "Mid", added_at: "2026-02-01", tier: "must" },   // no price at all
];
const titles = (key) => sortWishlist(rows, key).map((r) => r.title);

t("title sorts case-insensitively, not by ASCII", () => {
  assert.deepEqual(titles("title"), ["alpha", "Mid", "Zeta"]);
});

t("recently added is newest first", () => {
  assert.deepEqual(titles("added"), ["alpha", "Mid", "Zeta"]);
});

t("a game with NO price sorts last, never as free", () => {
  // The whole point of cheapest-first is seeing what you can afford; opening
  // with every unpriced game would make the option useless.
  assert.deepEqual(titles("price"), ["Zeta", "alpha", "Mid"]);
  assert.deepEqual(titles("discount"), ["alpha", "Zeta", "Mid"]);
});

t("release date is newest first, undated last", () => {
  assert.deepEqual(titles("release"), ["alpha", "Zeta", "Mid"]);
});

t("must-plays come before someday, alphabetical underneath", () => {
  assert.deepEqual(titles("tier"), ["alpha", "Mid", "Zeta"]);
});

t("an unknown or missing key falls back instead of throwing", () => {
  // A stored setting can outlive the option that wrote it.
  assert.deepEqual(titles("no-such-sort"), titles("added"));
  assert.deepEqual(sortWishlist(undefined, "title"), []);
});

t("sorting never mutates the caller's array", () => {
  const before = rows.map((r) => r.title);
  sortWishlist(rows, "title");
  assert.deepEqual(rows.map((r) => r.title), before);
});

t("every advertised sort key has a comparator", () => {
  for (const [key] of WISHLIST_SORTS) {
    assert.equal(sortWishlist(rows, key).length, rows.length, key);
  }
  assert.ok(WISHLIST_SORTS.length >= 4);
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall wishlist-sort tests passed");
