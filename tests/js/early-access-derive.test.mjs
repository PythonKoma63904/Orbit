// Unit tests for app/web/js/early-access-derive.js — which games lead Home's
// banner because they just left Early Access.
// Run: `node tests/js/early-access-derive.test.mjs` or via pytest
// (test_early_access_derive_js.py).
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const { justOutOfEarlyAccess, SPOTLIGHT_DAYS } = await import(pathToFileURL(
  join(here, "../../app/web/js/early-access-derive.js")).href);

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const D = 24 * 3600 * 1000;
const NOW = Date.parse("2026-12-06T15:00:00Z");
const ago = (ms) => new Date(NOW - ms).toISOString().replace(".000Z", "+00:00");

t("a game that reached 1.0 leads the banner for a week, then is ordinary again", () => {
  assert.equal(SPOTLIGHT_DAYS, 7);
  const g = { id: 7, left_early_access_at: ago(2 * D) };
  assert.deepEqual(justOutOfEarlyAccess([g], NOW).map((x) => x.id), [7]);
  assert.deepEqual(justOutOfEarlyAccess([{ ...g, left_early_access_at: ago(6.9 * D) }], NOW).length, 1);
  assert.deepEqual(justOutOfEarlyAccess([{ ...g, left_early_access_at: ago(7 * D) }], NOW), []);
});

t("never in Early Access, or no stamp, is never in the banner", () => {
  assert.deepEqual(justOutOfEarlyAccess([{ id: 1 }, { id: 2, left_early_access_at: null },
    { id: 3, left_early_access_at: "garbage" }], NOW), []);
  assert.deepEqual(justOutOfEarlyAccess(null, NOW), []);
});

t("the newest first, and a stamp from the far future is not news", () => {
  const out = justOutOfEarlyAccess([
    { id: 1, left_early_access_at: ago(5 * D) },
    { id: 2, left_early_access_at: ago(1 * D) },
    { id: 3, left_early_access_at: ago(-3 * D) }], NOW);
  assert.deepEqual(out.map((x) => x.id), [2, 1]);
});

if (failed) { console.error(`${failed} failed`); process.exit(1); }
console.log("all early-access-derive tests passed");
