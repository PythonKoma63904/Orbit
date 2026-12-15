// Unit tests for app/web/js/battery-derive.js (the battery beside the couch
// clock). Run directly: `node tests/js/battery-derive.test.mjs`, or via pytest
// (test_battery_derive_js.py). No imports, so load it straight off disk.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/battery-derive.js"), "utf8");
const { batteryView, LOW_AT } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

t("a PC with no battery shows nothing", () => {
  assert.equal(batteryView({ present: false, percent: 100, charging: true }).show, false);
});

t("nothing yet (the first poll hasn't answered) shows nothing", () => {
  assert.equal(batteryView(undefined).show, false);
  assert.equal(batteryView(null).show, false);
  assert.equal(batteryView({ present: true, percent: null }).show, false);
});

t("a battery shows its percent beside the clock", () => {
  assert.deepEqual(batteryView({ present: true, percent: 64, charging: false }),
    { show: true, text: "64 %", low: false, charging: false });
});

t("it turns red at 15 and under, not above", () => {
  assert.equal(LOW_AT, 15);
  assert.equal(batteryView({ present: true, percent: 15 }).low, true);
  assert.equal(batteryView({ present: true, percent: 3 }).low, true);
  assert.equal(batteryView({ present: true, percent: 16 }).low, false);
});

t("charging is passed through for the bolt", () => {
  assert.equal(batteryView({ present: true, percent: 40, charging: true }).charging, true);
});

t("an odd reading is rounded and held inside 0–100", () => {
  assert.equal(batteryView({ present: true, percent: 64.6 }).text, "65 %");
  assert.equal(batteryView({ present: true, percent: 140 }).text, "100 %");
  assert.equal(batteryView({ present: true, percent: -3 }).text, "0 %");
});

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall battery-derive tests passed");
