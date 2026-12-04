// Unit tests for app/web/js/store-format.js (pure store/deals formatting).
// Run directly: `node tests/js/store-format.test.mjs`, or via pytest
// (test_store_format_js.py). store-format.js has no imports, so we load it
// straight off disk as a data: URL (mirrors home-order.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/store-format.js"), "utf8");
const { freeCountdown, freeWindow } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const NOW = Date.parse("2026-06-23T12:00:00Z");

// round 6: the deadline in the USER'S local time, not a fuzzy day count. All
// the cases below build their timestamps in local time so the test says the
// same thing in any timezone.
t("a weekday + clock time for something later this week", () => {
  const now = new Date(2026, 5, 23, 12, 0, 0).getTime();      // Tue
  const thu = new Date(2026, 5, 25, 17, 0, 0).getTime();
  assert.equal(freeCountdown(thu, now), "Free until Thu 17:00");
});
t("tomorrow", () => {
  const now = new Date(2026, 5, 23, 12, 0, 0).getTime();
  const tmr = new Date(2026, 5, 24, 17, 0, 0).getTime();
  assert.equal(freeCountdown(tmr, now), "Free until 17:00 tomorrow");
});
t("today", () => {
  const now = new Date(2026, 5, 23, 12, 0, 0).getTime();
  const later = new Date(2026, 5, 23, 18, 30, 0).getTime();
  assert.equal(freeCountdown(later, now), "Free until 18:30 today");
});
t("late evening never claims 'today' for tomorrow's deadline", () => {
  const late = new Date(2026, 5, 23, 22, 0, 0).getTime();
  const tmr = new Date(2026, 5, 24, 17, 0, 0).getTime();
  assert.equal(freeCountdown(tmr, late), "Free until 17:00 tomorrow");
});
t("more than a week out falls back to a date", () => {
  const now = new Date(2026, 5, 23, 12, 0, 0).getTime();
  const far = new Date(2026, 6, 2, 17, 0, 0).getTime();
  assert.equal(freeCountdown(far, now), "Free until 2 Jul, 17:00");
});
t("an offer that already ended says nothing at all", () => {
  assert.equal(freeCountdown("2026-06-20T15:00:00Z", NOW), "");
});
t("empty string when no end", () => {
  assert.equal(freeCountdown(null, NOW), "");
  assert.equal(freeCountdown(undefined, NOW), "");
});
t("freeWindow formats a start->end range", () => {
  assert.equal(freeWindow("2026-06-25T15:00:00Z", "2026-07-02T15:00:00Z"),
    "Free 25 Jun → 2 Jul");
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall store-format tests passed");
