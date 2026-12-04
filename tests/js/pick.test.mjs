// Unit tests for app/web/js/pick.js ("What should I play?" — explainable picker).
// Run directly: `node tests/js/pick.test.mjs`, or via pytest (test_pick_js.py).
// pick.js imports ./recommend.js — loaded through a data: URL like the browser
// would (mirrors smart-collections.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const sigSrc = readFileSync(join(here, "../../app/web/js/game-signals.js"), "utf8");
const sigUrl = "data:text/javascript," + encodeURIComponent(sigSrc);
const recSrc = readFileSync(join(here, "../../app/web/js/recommend.js"), "utf8")
  .replace("./game-signals.js", sigUrl);
const recUrl = "data:text/javascript," + encodeURIComponent(recSrc);
let src = readFileSync(join(here, "../../app/web/js/pick.js"), "utf8");
src = src.replace("./recommend.js", recUrl).replace("./game-signals.js", sigUrl);
const { pickForMe, moods, pruneSnoozed } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const H = 3600;
// Demonstrated taste = RPG (g1/g2 are the heavily-played, highly-rated RPGs).
const GAMES = [
  { id: 1, title: "Witcher 3", installed: 1, total_playtime_secs: 100 * H,
    user_rating: 5, genres: '["Role-playing (RPG)"]', completion_status: "completed",
    rating: 95, controller_support: "full", hltb_main_secs: 51 * H },
  { id: 2, title: "Skyrim", installed: 1, total_playtime_secs: 80 * H,
    user_rating: 4, genres: '["Role-playing (RPG)"]', completion_status: "playing",
    rating: 92, controller_support: "none", hltb_main_secs: 34 * H },
  { id: 3, title: "Disco Elysium", installed: 1, total_playtime_secs: 0,
    genres: '["Role-playing (RPG)"]', completion_status: "plan", rating: 91,
    controller_support: "none", hltb_main_secs: 21 * H },
  { id: 4, title: "Inside", installed: 1, total_playtime_secs: 0,
    genres: '["Role-playing (RPG)"]', completion_status: "unset", rating: 87,
    controller_support: "full", hltb_main_secs: 3 * H },     // short
  { id: 5, title: "FIFA", installed: 1, total_playtime_secs: 0,
    genres: '["Sport"]', themes: '["Competitive"]', completion_status: "unset",
    rating: 80, controller_support: "full", hltb_main_secs: 11 * H },
  { id: 6, title: "Cloud RPG", installed: 0, owned: 1, total_playtime_secs: 0,
    genres: '["Role-playing (RPG)"]', completion_status: "plan", rating: 90,
    controller_support: "none", hltb_main_secs: 20 * H },    // not installed
  { id: 7, title: "Hidden Game", installed: 1, hidden: 1, total_playtime_secs: 0,
    genres: '["Role-playing (RPG)"]', completion_status: "plan", rating: 99 },
];

t("ranks installed backlog/short RPGs to the top; excludes hidden + buries uninstalled", () => {
  const { topGenre, list } = pickForMe(GAMES);
  assert.ok(/rpg|role/i.test(topGenre));
  assert.ok(!list.some((p) => p.g.id === 7), "hidden game must never be picked");
  const top3 = new Set(list.slice(0, 3).map((p) => p.g.id));
  assert.deepEqual(top3, new Set([2, 3, 4]));      // the installed RPG backlog
  assert.equal(list[list.length - 1].g.id, 6);     // not installed → last
});

t("installedOnly drops not-installed games", () => {
  const ids = pickForMe(GAMES, { installedOnly: true }).list.map((p) => p.g.id);
  assert.ok(!ids.includes(6));
});

t("controllerOnly keeps only full-controller games", () => {
  const ids = pickForMe(GAMES, { controllerOnly: true }).list.map((p) => p.g.id);
  assert.deepEqual(new Set(ids), new Set([1, 4, 5]));
});

t("mood narrows to a matching genre/theme (and reasons say so)", () => {
  const { list } = pickForMe(GAMES, { mood: "Sport" });
  assert.deepEqual(list.map((p) => p.g.id), [5]);
  assert.ok(list[0].reasons.some((r) => /sport/i.test(r)));
  // a theme term also matches
  assert.equal(pickForMe(GAMES, { mood: "Competitive" }).list[0].g.id, 5);
});

// REPLACED in round 9. This used to assert that a short window jumps the
// IN-PROGRESS game to #1 whatever its length. The opposite was reported as
// the bug — the presets did not really fit and all showed the same game — and
// rightly: the 60-hour game you are mid-way through is not the answer to
// "I have 30 minutes". The band now excludes on length alone.
t("a short window returns a SHORT game, not the long one you're mid-way through", () => {
  const { list } = pickForMe(GAMES, { minutes: 30 });
  const ids = list.map((p) => p.g.id);
  assert.ok(!ids.includes(3), "the 21h game must not survive a 30-minute band");
  assert.equal(list[0].g.id, 4, "the 3h game should win");
  assert.ok(list[0].reasons.some((r) => /quick session/i.test(r)));
});

t("exclude removes a game (drives 'try another')", () => {
  const ids = pickForMe(GAMES, { exclude: new Set([2, 3]) }).list.map((p) => p.g.id);
  assert.ok(!ids.includes(2) && !ids.includes(3));
});

t("every pick carries at least one human reason where applicable", () => {
  const top = pickForMe(GAMES).list[0];
  assert.ok(top.reasons.length >= 1);
});

t("account playtime counts as played — no false 'never played'", () => {
  const acct = [{ id: 9, title: "Steam-played", installed: 1, total_playtime_secs: 0,
    account_playtime_secs: 50 * H, genres: '["Role-playing (RPG)"]',
    completion_status: "unset", rating: 88, controller_support: "none" }];
  const top = pickForMe(acct).list[0];
  assert.ok(!top.reasons.some((r) => /never played/i.test(r)));
});

t("empty library → no topGenre, empty list; moods() returns top genres", () => {
  assert.deepEqual(pickForMe([]), { topGenre: null, list: [] });
  assert.ok(moods(GAMES).length >= 1 && /rpg|role/i.test(moods(GAMES)[0]));
});

// --- round 9: the time chips have to CHANGE the answer -------------------
// Measured on a real library: all four chips returned the same game from
// an identical pool, because `minutes` only added a small bonus and
// never excluded anything — and the 90-minute chip matched neither of the two
// branches that existed, so it did nothing at all.
const LEN = [
  { id: 101, title: "Tiny", installed: 1, hltb_main_secs: 2 * H,
    genres: '["Indie"]', completion_status: "unset", rating: 90,
    controller_support: "full" },
  { id: 102, title: "Evening", installed: 1, hltb_main_secs: 8 * H,
    genres: '["Indie"]', completion_status: "unset", rating: 90,
    controller_support: "full" },
  { id: 103, title: "Epic", installed: 1, hltb_main_secs: 60 * H,
    genres: '["Indie"]', completion_status: "unset", rating: 90,
    controller_support: "full" },
];

t("each time chip picks a game of the right length, and they differ", () => {
  const top = (m) => pickForMe(LEN, { minutes: m }).list[0].g.title;
  assert.equal(top(30), "Tiny");
  assert.equal(top(90), "Evening");     // used to match no branch at all
  assert.equal(top(240), "Epic");
  assert.equal(new Set([top(30), top(90), top(240)]).size, 3);
});

t("a known length outside the band is excluded, not merely demoted", () => {
  assert.deepEqual(pickForMe(LEN, { minutes: 30 }).list.map((x) => x.g.id), [101]);
});

t("being mid-playthrough does not override the band", () => {
  const busy = LEN.map((g) => (g.id === 103
    ? { ...g, completion_status: "playing" } : g));
  assert.equal(pickForMe(busy, { minutes: 30 }).list[0].g.title, "Tiny");
});

t("an unknown length stays in the pool but is outranked by a real fit", () => {
  const withUnknown = [...LEN, { id: 104, title: "Unknown", installed: 1,
    genres: '["Indie"]', completion_status: "unset", rating: 99,
    controller_support: "full" }];
  const res = pickForMe(withUnknown, { minutes: 30 });
  assert.ok(res.list.map((x) => x.g.id).includes(104),
            "an unknown length must not be excluded");
  assert.equal(res.list[0].g.title, "Tiny");
});

// --- "Not tonight" (round 9, r9d-pick) -----------------------------------
// The panel remembers a game you turned down and stops offering it for a
// while. The remembering is pure so it can be tested here; only the
// localStorage read/write lives in the view.
t("pruneSnoozed drops entries whose time is up and keeps the rest", () => {
  const now = 1_000_000;
  const { kept, ids } = pruneSnoozed({ 7: now + 5000, 8: now - 1 }, now);
  assert.deepEqual(Object.keys(kept), ["7"]);
  assert.deepEqual([...ids], [7], "ids are numbers, to match game.id");
});
t("pruneSnoozed survives junk from an older build", () => {
  const now = 1_000_000;
  assert.deepEqual(pruneSnoozed(null, now).ids.size, 0);
  assert.deepEqual(pruneSnoozed("nonsense", now).ids.size, 0);
  assert.deepEqual(pruneSnoozed({ x: "soon" }, now).ids.size, 0);
});
t("a snoozed game is simply excluded from the pick", () => {
  const all = pickForMe(LEN, {}).list.map((x) => x.g.id);
  const some = pickForMe(LEN, { exclude: [all[0]] }).list.map((x) => x.g.id);
  assert.ok(!some.includes(all[0]));
  assert.equal(some.length, all.length - 1);
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall pick tests passed");
