// Unit tests for app/web/js/settings-model.js (couch's Settings as data).
// Run directly: `node tests/js/settings-model.test.mjs`, or via pytest
// (test_settings_model_js.py). The Python half — every path is a real
// DEFAULT_SETTINGS key and every choice is one PATCH accepts — is
// tests/test_settings_model.py. No imports, so load it straight off disk.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "../..");
const read = (p) => readFileSync(join(root, p), "utf8");
const M = await import("data:text/javascript,"
  + encodeURIComponent(read("app/web/js/settings-model.js")));
const features = JSON.parse(read("tests/fixtures/couch-features.json"));

// The desktop's words: Settings and the two panels it mounts, as a person
// reads them — tags gone, entities decoded, line breaks folded.
const plain = (s) => s.replace(/<\/?[a-z][^<>]*>/gi, " ").replace(/&amp;/g, "&")
  .replace(/&quot;/g, "\"").replace(/&nbsp;/g, " ").replace(/\s+/g, " ");
const desktop = plain(["app/web/js/views/settings.js", "app/web/js/views/connections.js"]
  .map(read).join("\n"));
// Couch-only prefs (card size, sounds, the slideshow) have no desktop row;
// their words are couch's own ☰ words.
const couchWords = read("app/web/js/couch-menu-derive.js") + read("app/web/js/couch-prefs.js");
const COUCH_ONLY = new Set(["display.couch.cardSize", "display.couch.sounds",
  "display.couch.attractIdleMins", "display.couch.attractPool"]);

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const rows = M.allRows();

t("one section per set-* feature, all fourteen, none twice", () => {
  const want = features.groups.find((g) => g.id === "set").items.map((i) => i.id);
  assert.equal(want.length, 14);
  assert.deepEqual(M.SECTIONS.map((s) => s.feature).sort(), [...want].sort());
});

t("every section has rows, a label and a desktop Settings tab", () => {
  // the desktop's own tab list (views/settings.js TABS: ["general", "General", …])
  const tabs = [...read("app/web/js/views/settings.js")
    .matchAll(/^\s*\["([a-z]+)", "[^"]+", "[a-z]+"\],?\r?$/gm)].map((m) => m[1]);
  assert.ok(tabs.includes("general") && tabs.includes("data"), "couldn't read the desktop's tabs");
  for (const s of M.SECTIONS) {
    assert.ok(s.rows.length && s.label, s.id);
    assert.ok(tabs.includes(s.desktop.split("/").pop()), `${s.id}: ${s.desktop} is no Settings tab`);
  }
});

t("row ids are unique and every row is one of the five kinds", () => {
  const ids = rows.map((r) => r.id);
  assert.equal(new Set(ids).size, ids.length, "a row id is used twice");
  for (const r of rows)
    assert.ok(["toggle", "choice", "number", "action", "handoff"].includes(r.kind), r.id);
});

t("a choice has options or names where they come from; a number has its range", () => {
  for (const r of rows.filter((r) => r.kind === "choice"))
    assert.ok((r.options && r.options.length > 1) || r.optionsFrom, r.id);
  for (const r of rows.filter((r) => r.kind === "number"))
    assert.ok(Number.isFinite(r.min) && Number.isFinite(r.max) && r.min < r.max, r.id);
});

t("a row with no path either acts or writes through its own endpoint", () => {
  for (const r of rows.filter((r) => !r.path))
    assert.ok(r.kind === "handoff" || r.api, `${r.id} writes nothing and calls nothing`);
});

t("the five hand-offs say Finish this on the desktop and land on a Settings tab", () => {
  const h = rows.filter((r) => r.kind === "handoff");
  for (const r of h) {
    assert.equal(r.hint, "Finish this on the desktop");
    assert.match(r.desktop, /^#\/settings\/[a-z]+$/);
  }
  const has = (id) => assert.ok(h.some((r) => r.id === id), `no hand-off for ${id}`);
  has("add_folder"); has("sign_in"); has("restore"); has("api_keys"); has("hotkeys.couch");
  assert.ok(h.filter((r) => r.combo).length === 3, "the three hotkeys take a real keyboard's combo");
});

t("couch Settings use the desktop's words (views/settings.js and its panels)", () => {
  for (const r of rows) {
    const corpus = COUCH_ONLY.has(r.path) ? couchWords : desktop;
    assert.ok(corpus.includes(r.label), `${r.id}: "${r.label}" is not the desktop's word`);
    for (const o of r.options || [])
      assert.ok(corpus.includes(o.label), `${r.id}: option "${o.label}" is not the desktop's word`);
  }
});

t("readPath and patchFor speak dotted paths, writing only that key", () => {
  const s = { display: { couch: { openOn: "resume" } }, auto_update: false };
  assert.equal(M.readPath(s, "display.couch.openOn"), "resume");
  assert.equal(M.readPath(s, "display.nope.x"), undefined);
  assert.deepEqual(M.patchFor("display.couch.openOn", "lasttab"),
    { display: { couch: { openOn: "lasttab" } } });
  assert.deepEqual(M.patchFor("auto_update", true), { auto_update: true });
});

t("A on a choice cycles its options; an unknown value starts at the first", () => {
  const r = rows.find((x) => x.path === "display.couch.openOn");
  assert.equal(M.nextOption(r, "resume"), "lasttab");
  assert.equal(M.nextOption(r, "lasttab"), "resume");
  assert.equal(M.nextOption(r, "garbage"), "resume");
});

t("a number steps inside its range", () => {
  const r = rows.find((x) => x.path === "save_backup.keep");
  assert.equal(M.stepNumber(r, 5, 1), 6);
  assert.equal(M.stepNumber(r, 50, 1), 50);
  assert.equal(M.stepNumber(r, 1, -1), 1);
  assert.equal(M.stepNumber(r, undefined, 1), 2);
});

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall settings-model tests passed");
