// Unit tests for app/web/js/looks.js (the five named Looks — pure). Run
// directly: `node tests/js/looks.test.mjs`, or via pytest (test_looks_js.py).
// The module has no imports, so we load it straight off disk as a data: URL
// (mirrors nav-folders.test.mjs / home-order.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/looks.js"), "utf8");
const { LOOKS, LOOK_KEYS, lookById, lookPatch, currentLook,
        RESET_KEYS, RESET_GROUPS, KEEP_KEYS, resetPatch, accentFor, rememberAccent } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

t("there are five Looks, each with a unique id", () => {
  assert.equal(LOOKS.length, 5);
  assert.equal(new Set(LOOKS.map((l) => l.id)).size, 5);
});

t("every Look sets EVERY key a Look controls", () => {
  // a Look that leaves a key out would inherit whatever was there before, so
  // picking it from two different starting points would give two results
  for (const look of LOOKS) {
    for (const key of LOOK_KEYS) {
      assert.ok(key in look.keys, `${look.id} does not set ${key}`);
    }
  }
});

t("a Look only touches keys it declares — no new cascade layer", () => {
  // the whole point: a Look is a shortcut over EXISTING display settings
  for (const look of LOOKS) {
    for (const key of Object.keys(look.keys)) {
      assert.ok(LOOK_KEYS.includes(key), `${look.id} writes unknown key ${key}`);
    }
  }
});

t("lookPatch returns the Look's keys and nothing else, and null for a stranger", () => {
  const patch = lookPatch("quiet");
  // `display.look` (the name) was written and read by nothing — S15
  assert.ok(!("look" in patch), "a Look must not write its own name back");
  assert.equal(patch.poster_size, "s");
  assert.equal(patch.reduce_motion, "on");
  assert.equal(lookPatch("nonsense"), null);
  assert.equal(lookById("nonsense"), null);
});

t("lookPatch does not hand out the shared object", () => {
  const a = lookPatch("cinema");
  a.theme = "mutated";
  assert.equal(lookById("cinema").keys.theme, "midnight");
});

t("currentLook recognises a display that IS a Look", () => {
  for (const look of LOOKS) {
    assert.equal(currentLook({ ...look.keys }), look.id);
  }
});

t("currentLook ignores settings a Look says nothing about", () => {
  const d = { ...lookById("oled").keys,
              start_page: "library", notifications: "silent",
              home_order: ["added"], sidebar_w: 300 };
  assert.equal(currentLook(d), "oled");
});

t("change one dial and it stops being a Look (no 'custom' state)", () => {
  const d = { ...lookById("cinema").keys, poster_size: "s" };
  assert.equal(currentLook(d), null);
});

t("currentLook never trusts the stored name", () => {
  // a stale `look` must not keep a chip lit after the settings moved on
  const d = { ...lookById("quiet").keys, theme: "light", look: "quiet" };
  assert.equal(currentLook(d), null);
});

t("the SHIPPED default is not one of the five, and that is deliberate", () => {
  // orbit ships midnight + artwork tint ON + medium covers + no titles, which
  // is Cinema's colour with Midnight's size — no Look. So a fresh install
  // lights no chip until the user picks one, and the alternative (bending a Look to
  // match the defaults, or bending the defaults to match a Look) would be
  // redesigning an approved screen to make a highlight appear.
  assert.equal(currentLook({}), null);
});

t("currentLook treats an absent boolean as its default", () => {
  const d = { ...lookById("midnight").keys };
  delete d.art_accent;                       // absent, default is true
  assert.equal(currentLook(d), null);        // Midnight wants it OFF
  const c = { ...lookById("cinema").keys };
  delete c.art_accent;                       // Cinema wants it ON = the default
  assert.equal(currentLook(c), "cinema");
});

t("accent '' and accent undefined are the same thing", () => {
  const d = { ...lookById("oled").keys };
  delete d.accent;
  assert.equal(currentLook(d), "oled");
});

t("a custom accent takes you out of every Look", () => {
  const d = { ...lookById("oled").keys, accent: "#ff0000" };
  assert.equal(currentLook(d), null);
});

t("no two Looks are the same combination", () => {
  const seen = new Set();
  for (const look of LOOKS) {
    const sig = LOOK_KEYS.map((k) => String(look.keys[k])).join("|");
    assert.ok(!seen.has(sig), `${look.id} duplicates another Look`);
    seen.add(sig);
  }
});

/* ---- the reset ------------------------------------------------------- */

t("reset and keep never overlap", () => {
  const both = RESET_KEYS.filter((k) => KEEP_KEYS.includes(k));
  assert.deepEqual(both, [], `these are in both lists: ${both}`);
});

t("reset never touches a choice about the user's own library", () => {
  // the whole promise of the button: the user's lists, folders and games survive
  for (const key of ["nav", "hidden_providers", "pinned_collections",
                     "home_excluded", "home_rows", "home_order"]) {
    assert.ok(!RESET_KEYS.includes(key), `reset would wipe ${key}`);
  }
});

t("every Look key is reset — a reset that leaves a Look half-applied is worse", () => {
  for (const key of LOOK_KEYS) {
    assert.ok(RESET_KEYS.includes(key), `${key} survives a reset`);
  }
});

t("the reset dialog names every setting it resets, each once", () => {
  // it named seven things while resetting twenty (S13)
  const named = RESET_GROUPS.flatMap(([, keys]) => keys);
  assert.deepEqual([...named].sort(), [...RESET_KEYS].sort());
  assert.equal(new Set(named).size, named.length, "a setting is named twice");
  for (const [words] of RESET_GROUPS) assert.ok(words && !/_/.test(words), words);
});

t("resetPatch copies the server's defaults, and only the keys it owns", () => {
  const defaults = { theme: "midnight", accent: "", poster_size: "m",
                     nav: { store: true }, home_order: ["added"] };
  const patch = resetPatch(defaults);
  assert.equal(patch.theme, "midnight");
  assert.equal(patch.poster_size, "m");
  assert.ok(!("nav" in patch), "reset must not carry nav");
  assert.ok(!("home_order" in patch), "reset must not carry home_order");
});

t("resetPatch invents nothing when the server omits a key", () => {
  // no second copy of the schema in the client — if the server didn't send it,
  // the reset says nothing about it rather than guessing a value
  const patch = resetPatch({ theme: "oled" });
  assert.deepEqual(Object.keys(patch), ["theme"]);
  assert.deepEqual(resetPatch({}), {});
  assert.deepEqual(resetPatch(), {});
});


// ── the accent, remembered per theme (idea-accent-per-theme) ───────────────

t("a theme with no remembered accent keeps the current one", () => {
  const d = { theme: "midnight", accent: "#8c6bdf", accents: {} };
  assert.equal(accentFor(d, "light"), "#8c6bdf");
});

t("a theme brings back the accent chosen ON it", () => {
  const d = { theme: "oled", accent: "#ff0000",
              accents: { oled: "#ff0000", light: "#0a7d55" } };
  assert.equal(accentFor(d, "light"), "#0a7d55");
  assert.equal(accentFor(d, "oled"), "#ff0000");
});

t("a remembered EMPTY accent means the theme's default, not a fallback", () => {
  // the distinction `||` would silently destroy: the user cleared the accent on
  // Daylight on purpose, and that choice must survive a trip to another theme
  const d = { theme: "oled", accent: "#ff0000", accents: { light: "" } };
  assert.equal(accentFor(d, "light"), "");
});

t("rememberAccent writes both the live value and the memory", () => {
  const d = { theme: "light", accent: "#111111", accents: { oled: "#ff0000" } };
  const patch = rememberAccent(d, "light", "#0a7d55");
  assert.equal(patch.accent, "#0a7d55", "the live accent must move too");
  assert.deepEqual(patch.accents, { oled: "#ff0000", light: "#0a7d55" });
});

t("rememberAccent never mutates the settings it was handed", () => {
  const d = { theme: "light", accent: "#111", accents: { oled: "#f00" } };
  rememberAccent(d, "light", "#0a7d55");
  assert.deepEqual(d.accents, { oled: "#f00" });
});

t("accentFor survives settings that predate the key entirely", () => {
  assert.equal(accentFor({ theme: "oled", accent: "#abc" }, "light"), "#abc");
  assert.equal(accentFor({}, "light"), "");
  assert.equal(accentFor(undefined, "light"), "");
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall looks tests passed");
