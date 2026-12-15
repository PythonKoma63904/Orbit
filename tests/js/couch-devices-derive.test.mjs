// Unit tests for app/web/js/couch-devices-derive.js (Settings → Couch mode).
// Run: `node tests/js/couch-devices-derive.test.mjs`, or via pytest.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/couch-devices-derive.js"), "utf8");
const { deviceOptions, deviceName } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const DESK = [{ id: "msi", name: "ACME 27Q OLED", primary: true },
              { id: "lg", name: "ACME 24G", primary: false }];

t("nothing picked: 'leave it' is the selected first row, then every screen", () => {
  const rows = deviceOptions(DESK, "", "", "The screen orbit is on");
  assert.deepEqual(rows.map((r) => r.label),
    ["The screen orbit is on", "ACME 27Q OLED (main screen)", "ACME 24G"]);
  assert.deepEqual(rows.map((r) => r.selected), [true, false, false]);
});
t("the user's pick is the selected row", () => {
  const rows = deviceOptions(DESK, "lg", "ACME 24G", "x");
  assert.equal(rows.find((r) => r.selected).value, "lg");
  assert.equal(rows.length, 3);
});
t("a TV that is off tonight keeps its row, by its name", () => {
  const rows = deviceOptions(DESK, "tv", "Samsung TV", "x");
  const last = rows.at(-1);
  assert.deepEqual(last, { value: "tv", label: "Samsung TV — not plugged in right now",
                           selected: true });
  assert.equal(rows.filter((r) => r.selected).length, 1);
});
t("an unplugged pick with no remembered name still reads as a sentence", () =>
  assert.equal(deviceOptions([], "x", "", "y").at(-1).label,
               "A device — not plugged in right now"));
t("no list at all (offline) still offers 'leave it'", () =>
  assert.deepEqual(deviceOptions(undefined, "", "", "Leave it"),
                   [{ value: "", label: "Leave it", selected: true }]));
t("deviceName: the name to save beside an id", () => {
  assert.equal(deviceName(DESK, "lg"), "ACME 24G");
  assert.equal(deviceName(DESK, ""), "");
  assert.equal(deviceName(null, "lg"), "");
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
console.log("\nall couch-devices-derive tests passed");
