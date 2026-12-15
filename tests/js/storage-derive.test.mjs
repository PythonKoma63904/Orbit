// Unit tests for app/web/js/storage-derive.js — what the "Free up space" page
// prints for a size and how long each bar is (audit V2-17). Run directly:
// `node tests/js/storage-derive.test.mjs`, or via pytest (test_storage_derive_js.py).
import assert from "node:assert/strict";
import { formatSize, barPercent, storageStats, quietPhrase }
  from "../../app/web/js/storage-derive.js";

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

t("an empty folder is 0 MB, not '1 MB'", () => {
  // `Math.max(1, Math.round(bytes / 1e6))` rounded every size UP to at least a
  // megabyte, so a measured 0-byte install read "1 MB".
  assert.equal(formatSize(0), "0 MB");
  assert.equal(formatSize(-5), "0 MB");
});

t("a size nobody measured is a dash; a tiny one says so", () => {
  assert.equal(formatSize(null), "—");
  assert.equal(formatSize(undefined), "—");
  assert.equal(formatSize(1), "<1 MB");
  assert.equal(formatSize(400_000), "<1 MB");
});

t("megabytes and gigabytes keep the page's old shape", () => {
  assert.equal(formatSize(500_000), "1 MB");
  assert.equal(formatSize(1_500_000), "2 MB");
  assert.equal(formatSize(731_000_000), "731 MB");
  assert.equal(formatSize(1e9), "1.0 GB");
  assert.equal(formatSize(52_340_000_000), "52.3 GB");
  // just under a gigabyte is not "1000 MB"
  assert.equal(formatSize(999_900_000), "1.0 GB");
});

t("a bar is a share of the biggest, never more than the whole track", () => {
  assert.equal(barPercent(50, 100), 50);
  assert.equal(barPercent(100, 100), 100);
  assert.equal(barPercent(1, 100), 2, "something is always visible");
  assert.equal(barPercent(500, 100), 100, "never past the track");
});

t("no bar when there is nothing to measure it against", () => {
  // `biggest || 1` turned a measured-zero 'biggest' into a divisor of 1, so a
  // 5 MB game drew a bar 500,000% wide.
  assert.equal(barPercent(5_000_000, 0), 0);
  assert.equal(barPercent(5_000_000, null), 0);
  assert.equal(barPercent(0, 100), 0);
  assert.equal(barPercent(null, 100), 0);
});

t("the biggest is the biggest measured row, wherever it sits in the list", () => {
  const games = [
    { id: 1, install_size_bytes: 2e9 },
    { id: 2, install_size_bytes: 9e9 },                    // NOT first
    { id: 3, install_size_bytes: null },
    { id: 4, install_size_bytes: 9e9, shares_folder_with: "Game 2" },   // same bytes as #2
  ];
  const st = storageStats(games);
  assert.equal(st.biggest, 9e9);
  assert.equal(st.total, 11e9, "a row sharing another's folder is counted once");
  assert.equal(st.unmeasured, 1);
});

t("an all-zero or empty list has a zero biggest, and no bar is drawn", () => {
  const st = storageStats([{ id: 1, install_size_bytes: 0 }]);
  assert.equal(st.biggest, 0);
  assert.equal(barPercent(0, st.biggest), 0);
  assert.deepEqual(storageStats([]), { total: 0, biggest: 0, unmeasured: 0 });
  assert.deepEqual(storageStats(null), { total: 0, biggest: 0, unmeasured: 0 });
});


t("how long a game has been quiet, in one phrase (the desktop and couch say the same)", () => {
  const now = Date.parse("2026-12-15T12:00:00Z");
  assert.equal(quietPhrase({}, now), "never played");
  assert.equal(quietPhrase({ last_played_at: "2026-12-10T12:00:00Z" }, now), "played recently");
  assert.equal(quietPhrase({ last_played_at: "2026-11-01T12:00:00Z" }, now), "quiet for 6 weeks");
  assert.equal(quietPhrase({ last_played_at: "2026-11-20T12:00:00Z" }, now), "quiet for 4 weeks");
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
console.log("\nall storage-derive tests passed");
