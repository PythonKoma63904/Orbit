// Unit tests for app/web/js/steam-update-derive.js — the words on the
// "Update waiting" chip beside Play (desktop) and its couch pill.
// Run directly: `node tests/js/steam-update-derive.test.mjs`, or via pytest
// (test_steam_update_derive_js.py).
import assert from "node:assert/strict";
import { updateWaitingLabel } from "../../app/web/js/steam-update-derive.js";

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

t("a waiting update names its size the way Free up space does", () => {
  // A large game update: 9147224864 bytes to download
  assert.equal(updateWaitingLabel({ waiting: true, bytes: 9147224864 }), "Update waiting · 9.1 GB");
  assert.equal(updateWaitingLabel({ waiting: true, bytes: 49171888 }), "Update waiting · 49 MB");
});

t("no size, or a size Steam did not give, is just 'Update waiting'", () => {
  assert.equal(updateWaitingLabel({ waiting: true, bytes: null }), "Update waiting");
  assert.equal(updateWaitingLabel({ waiting: true }), "Update waiting");
  assert.equal(updateWaitingLabel({ waiting: true, bytes: 0 }), "Update waiting");
});

t("unknown is never waiting — nothing to show", () => {
  for (const u of [{}, null, undefined, { waiting: false, bytes: 5 }, { waiting: "yes" }])
    assert.equal(updateWaitingLabel(u), null, JSON.stringify(u));
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
console.log("\nall steam-update-derive tests passed");
