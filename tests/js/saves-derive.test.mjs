// Unit tests for app/web/js/saves-derive.js — what each tile of a game page's
// "Your saves" row says. Run:
// `node tests/js/saves-derive.test.mjs` or via pytest (test_saves_derive_js.py).
// Save names are invented: real ones are private.
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const { saveCaption, savePictureUrl } = await import(pathToFileURL(
  join(here, "../../app/web/js/saves-derive.js")).href);

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

// a local-time ISO, so the clock printed is the one written here on any machine
const at = (s) => new Date(s).toISOString();

t("a factory save is its own name, then the date and time", () => {
  const c = saveCaption({ name: "Rail World.zip", label: "Rail World", auto: false,
                          saved_at: at("2026-10-31T17:50:00") });
  assert.equal(c.title, "Rail World");
  assert.equal(c.facts, "31 Oct 2026, 17:50");
});

t("the newest autosave says so, and never shows its file name", () => {
  const c = saveCaption({ name: "_autosave2.zip", label: null, auto: true,
                          saved_at: at("2026-12-01T09:05:00") });
  assert.equal(c.title, "Autosave");
  assert.equal(c.facts, "1 Dec 2026, 09:05");
});

t("a character save is its level and life path, then the time played", () => {
  const c = saveCaption({ name: "ManualSave-3", label: null, auto: false, level: 13,
                          life_path: "Street Kid", playtime_secs: 29880,
                          saved_at: at("2026-11-02T21:00:00") });
  assert.equal(c.title, "Level 13 · Street Kid");
  assert.equal(c.facts, "8 h 18 min played · 2 Nov 2026, 21:00");
});

t("an autosave with a level keeps the level and says Autosave beside it", () => {
  const c = saveCaption({ name: "AutoSave-0", auto: true, level: 2, life_path: "Corpo",
                          playtime_secs: 3540, saved_at: at("2026-10-31T17:44:00") });
  assert.equal(c.title, "Level 2 · Corpo");
  assert.equal(c.facts, "Autosave · 59 min played · 31 Oct 2026, 17:44");
});

t("a life path orbit doesn't know leaves just the level", () => {
  const c = saveCaption({ name: "ManualSave-2", auto: false, level: 4, life_path: null,
                          saved_at: at("2026-11-02T21:00:00") });
  assert.equal(c.title, "Level 4");
});

t("nothing known: it is still a save, and a bad date says nothing", () => {
  const c = saveCaption({ name: "QuickSave-0", auto: false, saved_at: "not a date" });
  assert.equal(c.title, "Save");
  assert.equal(c.facts, "");
});

t("the picture URL carries the name escaped, never as a path", () => {
  assert.equal(savePictureUrl(27, "Rail World #2?.zip", 640),
               "/api/games/27/saves/picture?name=Rail%20World%20%232%3F.zip&w=640");
  assert.equal(savePictureUrl(27, "../x.zip", 96),
               "/api/games/27/saves/picture?name=..%2Fx.zip&w=96");
});

if (failed) { console.error(`${failed} failed`); process.exit(1); }
console.log("all saves-derive tests passed");
