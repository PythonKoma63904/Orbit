// Unit tests for app/web/js/smart-collections.js (pure rule-driven collections).
// Run directly: `node tests/js/smart-collections.test.mjs`, or via pytest
// (test_smart_collections_js.py). Loaded from source through data: URLs so it
// works regardless of package settings (mirrors filters.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
// smart-collections.js imports ./recommend.js — load it the same way the browser
// would by rewriting the import to a data: URL of recommend.js source.
const sigSrc = readFileSync(join(here, "../../app/web/js/game-signals.js"), "utf8");
const sigUrl = "data:text/javascript," + encodeURIComponent(sigSrc);
const recSrc = readFileSync(join(here, "../../app/web/js/recommend.js"), "utf8")
  .replace("./game-signals.js", sigUrl);
const recUrl = "data:text/javascript," + encodeURIComponent(recSrc);
const plySrc = readFileSync(join(here, "../../app/web/js/players-derive.js"), "utf8")
  .replace("./game-signals.js", sigUrl);
const plyUrl = "data:text/javascript," + encodeURIComponent(plySrc);
let src = readFileSync(join(here, "../../app/web/js/smart-collections.js"), "utf8");
src = src.replace("./recommend.js", recUrl).replace("./game-signals.js", sigUrl)
  .replace("./players-derive.js", plyUrl);
const { SMART_COLLECTIONS, buildContext, gamesFor, smartSummaries, smartLabel } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const H = 3600;
// A synthetic library covering every rule. Demonstrated taste = RPG (two heavily
// played, highly rated RPGs outvote the lighter Shooter playtime).
const GAMES = [
  // played RPGs (define taste)
  { id: 1, title: "Witcher 3", cover_path: "1.jpg", total_playtime_secs: 100 * H,
    user_rating: 5, genres: '["Role-playing (RPG)"]', completion_status: "completed",
    rating: 95, controller_support: "full", multiplayer: "none", hltb_main_secs: 51 * H },
  { id: 8, title: "Skyrim", cover_path: "8.jpg", total_playtime_secs: 80 * H,
    user_rating: 4, genres: '["Role-playing (RPG)"]', completion_status: "playing",
    rating: 92, controller_support: "full", multiplayer: "none", hltb_main_secs: 34 * H },
  // unplayed RPGs → unplayed-top-genre
  { id: 2, title: "Disco Elysium", cover_path: "2.jpg", total_playtime_secs: 0,
    last_played_at: null, genres: '["Role-playing (RPG)"]', completion_status: "unset",
    rating: 91, controller_support: "partial", multiplayer: "none", hltb_main_secs: 21 * H },
  { id: 7, title: "Inside", cover_path: "7.jpg", total_playtime_secs: 0,
    genres: '["Role-playing (RPG)"]', completion_status: "unset", rating: 87,
    controller_support: "full", multiplayer: "none", hltb_main_secs: 3 * H },
  // unplayed but a genre nobody plays → excluded from unplayed-top-genre
  { id: 3, title: "FIFA", cover_path: "3.jpg", total_playtime_secs: 0,
    genres: '["Sport"]', completion_status: "unset", rating: 80,
    controller_support: "full", multiplayer: "online", hltb_main_secs: 11 * H },
  // local-coop + full controller → coop-couch-night
  { id: 4, title: "Overcooked 2", cover_path: "4.jpg", total_playtime_secs: 5 * H,
    genres: '["Indie"]', completion_status: "playing", rating: 80,
    controller_support: "full", multiplayer: "online", same_screen: 1, hltb_main_secs: 4 * H },
  // lan_online + full controller → coop-couch-night, AND beaten → beaten-classics
  { id: 5, title: "Halo MCC", cover_path: "5.jpg", total_playtime_secs: 10 * H,
    genres: '["Shooter"]', completion_status: "beaten", rating: 88,
    controller_support: "full", multiplayer: "lan_online", same_screen: 1, hltb_main_secs: 10 * H },
  // LAN co-op is a second PC each, not a second pad → NOT coop-couch-night
  { id: 8, title: "Factorio", cover_path: "8.jpg", total_playtime_secs: 0,
    genres: '["Simulator"]', completion_status: "unset", rating: 86,
    controller_support: "full", multiplayer: "lan_online", same_screen: 0, hltb_main_secs: 0 },
  // online-only + controller none → NOT coop-couch-night
  { id: 6, title: "Valorant", cover_path: "6.jpg", total_playtime_secs: 2 * H,
    genres: '["Shooter"]', completion_status: "unset", rating: 75,
    controller_support: "none", multiplayer: "online", hltb_main_secs: 0 },
];

t("buildContext finds the top genre (RPG) from demonstrated taste", () => {
  const ctx = buildContext(GAMES);
  assert.equal(ctx.topGenre, "Role-playing (RPG)");          // raw case for labels
  assert.ok(ctx.likedGenres.has("role-playing (rpg)"));      // lowercased for matching
});

t("unplayed-top-genre: only unplayed games sharing a top genre", () => {
  const ids = gamesFor("unplayed-top-genre", GAMES).map((g) => g.id);
  assert.deepEqual(new Set(ids), new Set([2, 7]));   // unplayed RPGs only
  assert.ok(!ids.includes(1));   // played → excluded
  assert.ok(!ids.includes(3));   // FIFA (Sport) — not a top genre → excluded
});

t("coop-couch-night: full controller + two or more on ONE screen", () => {
  const ids = gamesFor("coop-couch-night", GAMES).map((g) => g.id);
  assert.deepEqual(new Set(ids), new Set([4, 5]));
  assert.ok(!ids.includes(8), "LAN co-op is a second PC each — no second pad joins it");
  assert.ok(!ids.includes(3));   // online-only → not couch co-op
  assert.ok(!ids.includes(6));   // controller none → excluded
});

t("beaten-classics: beaten/completed, best-rated first", () => {
  const list = gamesFor("beaten-classics", GAMES);
  assert.deepEqual(list.map((g) => g.id), [1, 5]);   // 95 then 88, sorted desc
});

t("quick-sessions: 0 < hltb_main ≤ 5h, shortest first", () => {
  const list = gamesFor("quick-sessions", GAMES);
  assert.deepEqual(list.map((g) => g.id), [7, 4]);   // 3h then 4h
  assert.ok(!list.some((g) => g.id === 1));   // 51h → too long
  assert.ok(!list.some((g) => g.id === 6));   // 0/unknown → excluded
});

t("smartSummaries: omits empty collections, carries label/count/cover", () => {
  const sums = smartSummaries(GAMES);
  const byId = Object.fromEntries(sums.map((s) => [s.id, s]));
  assert.equal(byId["beaten-classics"].count, 2);
  assert.equal(byId["beaten-classics"].cover_path, "1.jpg");
  assert.ok(byId["unplayed-top-genre"].label.toLowerCase().includes("rpg")
    || byId["unplayed-top-genre"].label.toLowerCase().includes("role"));
  // an empty library yields no summaries
  assert.deepEqual(smartSummaries([]), []);
});

t("smartLabel resolves a dynamic label, null for unknown id", () => {
  assert.ok(/rpg|role/i.test(smartLabel("unplayed-top-genre", GAMES)));
  assert.equal(smartLabel("nope", GAMES), null);
});

// P12 tuning
t("topGenre is by actual HOURS, not game count", () => {
  const fx = [
    { id: 1, total_playtime_secs: 200 * H, genres: '["Racing"]' },        // one game, 200h
    { id: 2, total_playtime_secs: 1 * H, genres: '["Puzzle"]' },
    { id: 3, total_playtime_secs: 1 * H, genres: '["Puzzle"]' },
    { id: 4, total_playtime_secs: 1 * H, genres: '["Puzzle"]' },          // three games, 3h
  ];
  assert.equal(buildContext(fx).topGenre, "Racing");                       // hours win
});

t("beaten-classics requires a rating floor (no low-rated 'classics')", () => {
  const fx = [
    { id: 1, completion_status: "beaten", rating: 90, genres: "[]" },      // in
    { id: 2, completion_status: "beaten", rating: 40, genres: "[]" },      // low → out
    { id: 3, completion_status: "completed", user_rating: 5, rating: 0, genres: "[]" }, // 5★ → in
    { id: 4, completion_status: "playing", rating: 95, genres: "[]" },     // not finished → out
  ];
  assert.deepEqual(new Set(gamesFor("beaten-classics", fx).map((g) => g.id)), new Set([1, 3]));
});

t("account-synced hours count as played - Steam-only history is never 'unplayed'", () => {
  // 120h on the Steam account, never launched through orbit: this game must
  // NOT be offered as an unplayed pick (the whole point of account sync).
  const withAcct = [...GAMES,
    { id: 90, title: "Mass Effect", cover_path: "90.jpg", total_playtime_secs: 0,
      account_playtime_secs: 120 * H, genres: '["Role-playing (RPG)"]',
      completion_status: "unset", rating: 89, controller_support: "full",
      multiplayer: "none" }];
  const ids = gamesFor("unplayed-top-genre", withAcct).map((g) => g.id);
  assert.ok(!ids.includes(90), "account-played game was offered as unplayed");
});

t("account last-played date alone also counts as played", () => {
  const withDate = [...GAMES,
    { id: 91, title: "Portal RPG", cover_path: "91.jpg", total_playtime_secs: 0,
      account_last_played_at: "2024-01-01T00:00:00Z",
      genres: '["Role-playing (RPG)"]', completion_status: "unset", rating: 90,
      controller_support: "full", multiplayer: "none" }];
  const ids = gamesFor("unplayed-top-genre", withDate).map((g) => g.id);
  assert.ok(!ids.includes(91), "account-dated game was offered as unplayed");
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall smart-collections tests passed");
