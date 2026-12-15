// Unit tests for app/web/js/couch-menu-derive.js (couch's ☰ menu as data).
// Run directly: `node tests/js/couch-menu-derive.test.mjs`, or via pytest
// (test_couch_menu_derive_js.py). Its imports (couch-prefs.js, players-derive.js
// → game-signals.js) are inlined as data: URLs.
import assert from "node:assert/strict";
import { readFileSync, readdirSync, existsSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const js = join(here, "../../app/web/js");
const read = (p) => readFileSync(join(js, p), "utf8");
const dataUrl = (s) => "data:text/javascript," + encodeURIComponent(s);

const sig = dataUrl(read("game-signals.js"));
const players = dataUrl(read("players-derive.js").replace("./game-signals.js", sig));
const src = read("couch-menu-derive.js")
  .replace("./couch-prefs.js", dataUrl(read("couch-prefs.js")))
  .replace("./players-derive.js", players);
const M = await import(dataUrl(src));
const { partyWords } = await import(players);

// Today's couch words live in views/fullscreen.js until the carve-out
// moves them under js/couch/ — read both, so this guard survives the move.
function walk(dir) {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    return statSync(p).isDirectory() ? walk(p) : p.endsWith(".js") ? [p] : [];
  });
}
const couchSrc = [join(js, "views/fullscreen.js"), join(js, "couch-prefs.js"),
  // the words moved into this derive (the menu draws them from here), so the
  // derive is one of couch's own sources — and menu.js must import it (below)
  join(js, "couch-menu-derive.js"),
  ...(existsSync(join(js, "couch")) ? walk(join(js, "couch")) : [])]
  .map((p) => readFileSync(p, "utf8")).join("\n");

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const ids = (s) => M.menuItems(s).map((l) => l.id);
const line = (s, id) => M.menuItems(s).find((l) => l.id === id);

t("today's lines in today's order, then Layout after Open couch on, then power", () => {
  assert.deepEqual(ids({ game: { title: "X", cover_path: "c.jpg" }, genres: 3 }), [
    "exit", "achievements", "wallpaper", "genres", "tonight", "hideNoController",
    "cardSize", "sounds", "openOn", "layout", "settings", "attractIdleMins", "attractPool",
    "close", "sleep", "restart", "shutdown"]);
});

t("the wallpaper line needs a focused game with art; genres need a genre", () => {
  assert.ok(!ids({}).includes("wallpaper"));
  assert.ok(!ids({ game: { title: "X" } }).includes("wallpaper"));
  assert.equal(line({ game: { title: "Hades", background_path: "b.jpg" } }, "wallpaper").label,
    "Set Hades as wallpaper…");
  assert.ok(!ids({ genres: 0 }).includes("genres"));
});

t("the slideshow pool line only shows while the slideshow is on", () => {
  assert.ok(!ids({ prefs: { attractIdleMins: 0 } }).includes("attractPool"));
  assert.ok(ids({ prefs: { attractIdleMins: 10 } }).includes("attractPool"));
});

t("cycle lines say the current value and carry the next one", () => {
  const p = { hideNoController: true, cardSize: "l", sounds: false, openOn: "lasttab",
              attractIdleMins: 30, attractPool: "backlog" };
  const L = (id) => line({ prefs: p }, id);
  assert.equal(L("hideNoController").label, "Hide keyboard-only games: On");
  assert.equal(L("hideNoController").next, false);
  assert.equal(L("cardSize").label, "Card size: Large");
  assert.equal(L("cardSize").next, "s");
  assert.equal(L("sounds").label, "Navigation sounds: Off");
  assert.equal(L("openOn").label, "Open couch on: The tab I left");
  assert.equal(L("openOn").next, "resume");
  assert.equal(L("attractIdleMins").label, "Idle slideshow: After 30 min");
  assert.equal(L("attractIdleMins").next, 0);
  assert.equal(L("attractPool").label, "Slideshow shows: My backlog");
  assert.equal(L("attractPool").next, "all");
});

t("the defaults read as today's menu does with nothing set", () => {
  const L = (id) => line({}, id);
  assert.equal(L("cardSize").label, "Card size: Medium");
  assert.equal(L("openOn").label, "Open couch on: The last thing I played");
  assert.equal(L("attractIdleMins").label, "Idle slideshow: After 4 min");
  assert.equal(L("attractPool").label, "Slideshow shows: Everything");
  assert.equal(L("tonight").label, "Tonight we're: Just me");
});

t("an odd slideshow minute still reads, and cycles back to the first stop", () => {
  const l = line({ prefs: { attractIdleMins: 7 } }, "attractIdleMins");
  assert.equal(l.label, "Idle slideshow: After 7 min");
  assert.equal(l.next, 4);
});

t("tonight cycles through players-derive's words", () => {
  const l = line({ party: 3 }, "tonight");
  assert.equal(l.label, `Tonight we're: ${partyWords(3)}`);
});

t("the layout line names the chosen layout, Rail when unset", () => {
  assert.equal(line({}, "layout").label, "Layout: Rail");
  assert.equal(line({ prefs: { layout: "guide" } }, "layout").label, "Layout: Guide");
  assert.equal(line({ prefs: { layout: "nonsense" } }, "layout").label, "Layout: Rail");
  assert.deepEqual(M.LAYOUTS.map((l) => l.id), ["rail", "bands", "guide"]);
});

t("power lines are held, and blocked while a game runs", () => {
  const p = M.menuItems({ running: true }).filter((l) => l.kind === "hold");
  assert.deepEqual(p.map((l) => l.hold), ["sleep", "restart", "shutdown"]);
  assert.ok(p.every((l) => l.blocked && l.doing && l.failed && !l.do));
  assert.ok(M.menuItems({}).filter((l) => l.kind === "hold").every((l) => !l.blocked));
  assert.equal(M.runningLine("Hades"), "Hades is still running — quit it first.");
});

t("couch's Quick menu draws THIS module's lines (menu.js imports menuItems from it)", () => {
  const menu = read("couch/pages/menu.js");
  assert.match(menu, /menuItems as menuLines[\s\S]*from "\.\.\/\.\.\/couch-menu-derive\.js"/,
    "couch/pages/menu.js no longer draws its lines from couch-menu-derive.js");
});

t("every line is couch's own word today (fullscreen.js or js/couch/) — Layout is the one new line", () => {
  const states = [{}, { prefs: { hideNoController: true, cardSize: "s", sounds: true,
    openOn: "lasttab", attractIdleMins: 10, attractPool: "favorites" } }, { genres: 2 }];
  const words = new Set([...M.POWER.flatMap((w) => [w.doing, w.failed]),
    ...Object.values(M.HOLD_HINT), M.runningLine("").trim()]);
  for (const s of states) for (const l of M.menuItems(s)) {
    if (l.id === "layout" || l.id === "tonight" || l.id === "settings" || l.id === "nowplaying") continue;   // new; players-derive's words, and the Settings / Now playing lines 
    for (const part of l.label.split(": ")) words.add(part);
  }
  words.add("Tonight we're: ");
  for (const w of words) assert.ok(couchSrc.includes(w), `couch doesn't say "${w}" today`);
});

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall couch-menu-derive tests passed");
