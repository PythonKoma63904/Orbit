// Unit tests for app/web/js/couch-prefs.js — the move of couch settings out of
// localStorage and into settings.json, migration included.
// `node tests/js/couch-prefs.test.mjs`, or via pytest (test_couch_prefs_js.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/couch-prefs.js"), "utf8");
const M = await import("data:text/javascript," + encodeURIComponent(src));
const { COUCH_DEFAULTS, LEGACY_KEYS, parseLegacy, mergePrefs, needsMigration,
        loadPrefs, setPref, pref, allPrefs, _reset,
        CARD_SIZES, CARD_SIZE_LABEL, cardSize } = M;

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}
async function ta(name, fn) {
  try { await fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const fakeStorage = (obj) => ({
  getItem: (k) => (k in obj ? obj[k] : null),
  removeItem: (k) => { delete obj[k]; },
  _obj: obj,
});

t("sounds stay OFF by default — a deliberate choice, not an accident", () => {
  assert.equal(COUCH_DEFAULTS.sounds, false);
  assert.equal(COUCH_DEFAULTS.autoEnter, "prompt");
  assert.equal(COUCH_DEFAULTS.attractIdleMins, 4);
});

t("parseLegacy turns 'on'/'off' strings into real booleans", () => {
  assert.equal(parseLegacy("sounds", "on"), true);
  assert.equal(parseLegacy("sounds", "off"), false);
  assert.equal(parseLegacy("hideNoController", "on"), true);
  // a missing key must be UNDEFINED, not false — false would overwrite a real
  // setting with a value the user never chose
  assert.equal(parseLegacy("sounds", null), undefined);
  assert.equal(parseLegacy("sounds", ""), undefined);
});

t("parseLegacy keeps a sane idle number and rejects nonsense", () => {
  assert.equal(parseLegacy("attractIdleMins", "10"), 10);
  assert.equal(parseLegacy("attractIdleMins", "0"), 0);      // 0 = never, valid
  assert.equal(parseLegacy("attractIdleMins", "abc"), undefined);
  assert.equal(parseLegacy("attractIdleMins", "-3"), undefined);
});

t("a fresh install with nothing anywhere gets the defaults", () => {
  assert.deepEqual(mergePrefs(undefined, {}), COUCH_DEFAULTS);
});

t("MIGRATION: existing localStorage choices survive the move", () => {
  const legacy = { "couch.sounds": "on", "couch.openOn": "lasttab",
                   "couch.hideNoController": "on" };
  const merged = mergePrefs(undefined, legacy);
  assert.equal(merged.sounds, true);
  assert.equal(merged.openOn, "lasttab");
  assert.equal(merged.hideNoController, true);
  assert.equal(merged.autoEnter, "prompt");          // untouched -> default
});

t("a REAL choice in the new home beats a leftover localStorage value", () => {
  // once the user has actually chosen something, a stale key on this machine
  // must never re-overwrite it, or every launch would undo the choice
  const merged = mergePrefs({ sounds: true }, { "couch.sounds": "off" });
  assert.equal(merged.sounds, true);
  const m2 = mergePrefs({ openOn: "lasttab" }, { "couch.openOn": "resume" });
  assert.equal(m2.openOn, "lasttab");
});

t("THE TRAP: a fully-populated `stored` must still migrate", () => {
  // `load_settings` DEEP-MERGES the file over DEFAULT_SETTINGS, so
  // display.couch arrives complete even for someone whose settings.json
  // predates the key. The obvious rule ("legacy only fills a MISSING key")
  // means nothing ever migrates and every existing install silently resets.
  // Caught by a headless run, not by this file — which is why it is here now.
  const stored = { autoEnter: "prompt", openOn: "resume",
                   hideNoController: false, sounds: false,
                   attractIdleMins: 4, attractPool: "all" };
  const legacy = { "couch.sounds": "on", "couch.openOn": "lasttab",
                   "couch.attractIdleMins": "10" };
  const merged = mergePrefs(stored, legacy);
  assert.equal(merged.sounds, true);
  assert.equal(merged.openOn, "lasttab");
  assert.equal(merged.attractIdleMins, 10);
  assert.equal(needsMigration(stored, legacy), true);
});

t("a legacy value equal to the default changes nothing and triggers nothing", () => {
  const stored = { ...COUCH_DEFAULTS };
  const legacy = { "couch.sounds": "off", "couch.openOn": "resume" };
  assert.deepEqual(mergePrefs(stored, legacy), COUCH_DEFAULTS);
  assert.equal(needsMigration(stored, legacy), false);
});

t("needsMigration is true only while something would actually change", () => {
  assert.equal(needsMigration(undefined, { "couch.sounds": "on" }), true);
  assert.equal(needsMigration({ sounds: true }, { "couch.sounds": "on" }), false);
  assert.equal(needsMigration(undefined, {}), false);
  assert.equal(needsMigration({}, {}), false);
});

t("every legacy key maps to a real preference", () => {
  for (const name of Object.values(LEGACY_KEYS)) {
    assert.ok(name in COUCH_DEFAULTS, `${name} is not a known preference`);
  }
  // couch.lastTab is deliberately NOT here: it is where you were, not a choice
  assert.ok(!("couch.lastTab" in LEGACY_KEYS));
});

await ta("loadPrefs writes the merged result back exactly once", async () => {
  _reset();
  const store = fakeStorage({ "couch.sounds": "on" });
  const puts = [];
  await loadPrefs({
    getSettings: async () => ({ display: { theme: "oled" } }),
    patchSettings: async (p) => { puts.push(p); },
    storage: store,
  });
  assert.equal(puts.length, 1, "expected a single migrating write");
  assert.equal(puts[0].display.couch.sounds, true);
  // only the couch group goes up — the server merges it, and resending the
  // rest of a `display` read earlier is how other screens' changes were lost
  assert.deepEqual(Object.keys(puts[0].display), ["couch"]);
  assert.equal(store._obj["couch.sounds"], undefined, "the old key was not cleared");
  assert.equal(pref("sounds"), true);
});

await ta("nothing to migrate means no write at all", async () => {
  _reset();
  const puts = [];
  await loadPrefs({
    getSettings: async () => ({ display: { couch: { sounds: true } } }),
    patchSettings: async (p) => { puts.push(p); },
    storage: fakeStorage({}),
  });
  assert.equal(puts.length, 0);
  assert.equal(pref("sounds"), true);
});

await ta("a failed migration KEEPS the old keys to try again", async () => {
  _reset();
  const store = fakeStorage({ "couch.sounds": "on" });
  await loadPrefs({
    getSettings: async () => ({ display: {} }),
    patchSettings: async () => { throw new Error("offline"); },
    storage: store,
  });
  assert.equal(store._obj["couch.sounds"], "on",
               "the old value was thrown away after a failed write");
  assert.equal(pref("sounds"), true, "the session still honours the user's choice");
});

await ta("an unreachable server still yields usable defaults", async () => {
  _reset();
  await loadPrefs({
    getSettings: async () => { throw new Error("down"); },
    storage: fakeStorage({}),
  });
  assert.deepEqual(allPrefs(), COUCH_DEFAULTS);
});

await ta("setPref applies to the cache BEFORE the network", async () => {
  _reset();
  let resolve;
  const slow = new Promise((r) => { resolve = r; });
  const p = setPref("sounds", true, {
    getSettings: async () => ({ display: {} }),
    patchSettings: async () => slow,
  });
  // on the sofa the toggle must read as flipped immediately, not after a PUT
  assert.equal(pref("sounds"), true);
  resolve();
  await p;
});

await ta("setPref sends only the one preference it changed", async () => {
  // The server merges groups key by key (config.apply_patch), so the one key
  // is the whole truth. Sending more — the whole couch object, or worse the
  // whole display read a moment earlier — wrote stale values over whatever
  // another screen had saved in between (settings audit S2).
  _reset({ openOn: "lasttab" });
  const puts = [];
  await setPref("sounds", true, { patchSettings: async (x) => { puts.push(x); } });
  assert.deepEqual(puts, [{ display: { couch: { sounds: true } } }]);
  assert.equal(pref("openOn"), "lasttab", "the cache kept its sibling");
});

t("every card size is a whole number of pixels, and Medium is what couch drew", () => {
  // The stops are handed to CSS as px strings and become grid TRACKS, so a
  // fractional or missing number is the explicit-px-track rule broken at the source rather
  // than in a stylesheet where a reviewer would look for it.
  for (const [name, s] of Object.entries(CARD_SIZES)) {
    for (const k of ["w", "h", "ww", "wh"]) {
      assert.ok(Number.isInteger(s[k]) && s[k] > 0,
                `card size ${name}.${k} is not a whole pixel count: ${s[k]}`);
    }
    assert.ok(s.ww > s.w, `${name}: the wide card must be wider than the poster`);
    assert.ok(s.h > s.w, `${name}: a cover is portrait`);
    assert.ok(CARD_SIZE_LABEL[name], `card size ${name} has no label to show the user`);
  }
  // Medium is the shipped default and must be exactly what couch always drew,
  // or this "setting" silently resizes every existing install's TV.
  assert.equal(COUCH_DEFAULTS.cardSize, "m");
  assert.deepEqual(CARD_SIZES.m, { w: 256, h: 384, ww: 466, wh: 262 });
  assert.ok(CARD_SIZES.s.w < CARD_SIZES.m.w && CARD_SIZES.m.w < CARD_SIZES.l.w,
            "the three stops are not in order");
});

t("an unknown card size falls back to the shipped one, never to undefined", () => {
  // pref() returns the default before load(), and a settings file written by a
  // future version could name a stop this build has never heard of. Either way
  // the answer has to be a real box: `undefined.w` would blank every card.
  assert.deepEqual(cardSize("m"), CARD_SIZES.m);
  assert.deepEqual(cardSize("nonsense"), CARD_SIZES.m);
  assert.deepEqual(cardSize(undefined), CARD_SIZES.m);
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall couch-prefs tests passed");
