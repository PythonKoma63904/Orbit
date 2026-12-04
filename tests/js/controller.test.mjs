// Unit tests for app/web/js/controller.js — the couch keyboard-only filter.
// controller.js imports ./icons.js; rewrite that to a data: URL of icons.js
// source so it loads with no bundler (mirrors smart-collections.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const iconsSrc = readFileSync(join(here, "../../app/web/js/icons.js"), "utf8");
const iconsUrl = "data:text/javascript," + encodeURIComponent(iconsSrc);
let src = readFileSync(join(here, "../../app/web/js/controller.js"), "utf8");
src = src.replace("./icons.js", iconsUrl);
const { visibleGames } = await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const GAMES = [
  { id: 1, controller_support: "full" },
  { id: 2, controller_support: "partial" },
  { id: 3, controller_support: "none" },     // keyboard-only
  { id: 4, controller_support: "unknown" },
  { id: 5 },                                  // absent => unknown
];

t("hide=false returns every game unchanged", () => {
  assert.equal(visibleGames(GAMES, false).length, 5);
});
t("hide=true drops only the controller_support==='none' game", () => {
  const ids = visibleGames(GAMES, true).map((g) => g.id);
  assert.deepEqual(ids, [1, 2, 4, 5]);
});
t("hide=true keeps games with absent/unknown/partial support", () => {
  const out = visibleGames(GAMES, true);
  assert.ok(out.some((g) => g.id === 5), "absent support is not keyboard-only");
  assert.ok(out.some((g) => g.id === 4), "unknown support is not keyboard-only");
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
console.log("\nall controller tests passed");
