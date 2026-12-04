// Unit tests for app/web/js/recommend.js (pure local recommender).
// Run: `node tests/js/recommend.test.mjs`, or via pytest (test_recommend_js.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const sigSrc = readFileSync(join(here, "../../app/web/js/game-signals.js"), "utf8");
const sigUrl = "data:text/javascript," + encodeURIComponent(sigSrc);
const src = readFileSync(join(here, "../../app/web/js/recommend.js"), "utf8")
  .replace("./game-signals.js", sigUrl);
const { topGenres, recommend } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const GAMES = [
  { id: 1, title: "Witcher 3", genres: '["RPG","Adventure"]',
    total_playtime_secs: 360000, user_rating: 5, hidden: 0 },        // played RPG
  { id: 2, title: "Skyrim", genres: '["RPG"]',
    total_playtime_secs: 0, last_played_at: null, hidden: 0, rating: 90 }, // unplayed RPG
  { id: 3, title: "Doom", genres: '["Shooter"]',
    total_playtime_secs: 0, last_played_at: null, hidden: 0, rating: 85 }, // unplayed shooter
  { id: 4, title: "Disco Elysium", genres: '["RPG","Adventure"]',
    total_playtime_secs: 0, last_played_at: null, hidden: 0, rating: 95 }, // unplayed RPG
  { id: 5, title: "Hidden RPG", genres: '["RPG"]',
    total_playtime_secs: 0, last_played_at: null, hidden: 1, rating: 99 }, // hidden
];

t("topGenres ranks by demonstrated taste", () => {
  assert.equal(topGenres(GAMES)[0], "RPG");
});
t("topGenres: HOURS decide, not how many games carry the tag", () => {
  // A real library: Indie was on far more games than Strategy — but Strategy
  // held slightly more hours. The Stats deck called Strategy the signature
  // genre while Home said "Because you like Indie": two answers to one
  // question. Hours are the answer everywhere now.
  const lib = [
    { id: 1, genres: '["Indie"]', total_playtime_secs: 3600 },
    { id: 2, genres: '["Indie"]', total_playtime_secs: 3600 },
    { id: 3, genres: '["Indie"]', total_playtime_secs: 3600, user_rating: 5 },
    { id: 4, genres: '["Strategy"]', total_playtime_secs: 50 * 3600 },
  ];
  assert.deepEqual(topGenres(lib), ["Strategy", "Indie"]);
  // a well-rated game never played still says something, after the hours
  const rated = [...lib, { id: 5, genres: '["Puzzle"]', user_rating: 5 }];
  assert.deepEqual(topGenres(rated), ["Strategy", "Indie", "Puzzle"]);
});
t("recommend surfaces unplayed games in the top genre", () => {
  const r = recommend(GAMES);
  assert.equal(r.genre, "RPG");
  const titles = r.list.map((g) => g.title);
  assert.ok(titles.includes("Skyrim") && titles.includes("Disco Elysium"));
});
t("recommend excludes played + hidden games", () => {
  const titles = recommend(GAMES).list.map((g) => g.title);
  assert.ok(!titles.includes("Witcher 3"));   // already played
  assert.ok(!titles.includes("Hidden RPG"));  // hidden
});
t("recommend ranks higher-rated first within a genre", () => {
  const r = recommend(GAMES);
  // Disco Elysium (95) before Skyrim (90), both single RPG overlap
  assert.ok(r.list.findIndex((g) => g.title === "Disco Elysium")
    < r.list.findIndex((g) => g.title === "Skyrim"));
});
t("empty when nothing is played or rated", () => {
  const unplayed = [{ id: 9, genres: '["RPG"]', total_playtime_secs: 0 }];
  assert.deepEqual(recommend(unplayed), { genre: null, list: [] });
});

t("taste can come from account-synced hours alone", () => {
  const acctOnly = [
    { id: 1, title: "Witcher 3", genres: '["RPG"]', total_playtime_secs: 0,
      account_playtime_secs: 360000, hidden: 0 },                  // Steam hours only
    { id: 2, title: "Skyrim", genres: '["RPG"]', total_playtime_secs: 0, hidden: 0, rating: 90 },
    { id: 3, title: "Doom", genres: '["Shooter"]', total_playtime_secs: 0, hidden: 0, rating: 85 },
  ];
  const r = recommend(acctOnly);
  assert.equal(r.genre, "RPG");
  assert.ok(r.list.some((g) => g.title === "Skyrim"));
});
t("recommend never re-surfaces a game already played on the account", () => {
  const withAcct = [...GAMES,
    { id: 10, title: "Mass Effect", genres: '["RPG"]', total_playtime_secs: 0,
      account_playtime_secs: 7200, hidden: 0, rating: 92 }];
  assert.ok(!recommend(withAcct).list.some((g) => g.title === "Mass Effect"));
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
console.log("\nall recommend tests passed");
