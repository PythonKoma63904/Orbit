// Unit tests for app/web/js/search.js (pure library search logic).
// Run directly: `node tests/js/search.test.mjs`, or via pytest (test_search_js.py).
// The module is loaded from source through a data: URL so this works regardless
// of package.json module settings.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const sigSrc = readFileSync(join(here, "../../app/web/js/game-signals.js"), "utf8");
const sigUrl = "data:text/javascript," + encodeURIComponent(sigSrc);
const src = readFileSync(join(here, "../../app/web/js/search.js"), "utf8")
  .replace("./game-signals.js", sigUrl);
const { fuzzyScore, parseQuery, searchGames } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const GAMES = [
  { id: 1, title: "The Witcher 3: Wild Hunt", sort_title: "witcher 3 wild hunt",
    provider: "gog", installed: true, owned: true, release_date: "2015-05-18",
    user_rating: 5, total_playtime_secs: 360000, genres: '["Role-playing (RPG)","Adventure"]' },
  { id: 2, title: "Halo Infinite", sort_title: "halo infinite",
    provider: "xbox", installed: false, owned: true, release_date: "2021-12-08",
    user_rating: 4, total_playtime_secs: 7200, genres: '["Shooter"]' },
  { id: 3, title: "Stardew Valley", sort_title: "stardew valley",
    provider: "steam", installed: true, owned: true, release_date: "2016-02-26",
    user_rating: 5, total_playtime_secs: 0, genres: '["Simulator","Role-playing (RPG)"]' },
  { id: 4, title: "DOOM Eternal", sort_title: "doom eternal",
    provider: "steam", installed: false, owned: true, release_date: "2020-03-20",
    user_rating: 3, total_playtime_secs: 18000, genres: '["Shooter"]' },
];
const ids = (r) => r.list.map((g) => g.id);

// ---- fuzzyScore ----
t("empty query scores 0", () => assert.equal(fuzzyScore("", "anything"), 0));
t("substring matches", () => assert.ok(fuzzyScore("witch", "The Witcher 3") >= 0));
t("non-subsequence fails", () => assert.ok(fuzzyScore("zzx", "The Witcher 3") < 0));
t("subsequence (typo-gap) matches", () =>
  assert.ok(fuzzyScore("wtchr", "The Witcher 3") >= 0));
t("accent-insensitive", () => assert.ok(fuzzyScore("pokemon", "Pokémon") >= 0));
t("substring outranks scattered subsequence", () =>
  assert.ok(fuzzyScore("doom", "DOOM Eternal") > fuzzyScore("dml", "DOOM Eternal")));

// ---- parseQuery ----
t("splits free text from filters", () => {
  const p = parseQuery("halo genre:shooter year:>2015");
  assert.equal(p.text, "halo");
  assert.equal(p.filters.length, 2);
});
t("unknown field stays free text", () => {
  const p = parseQuery("foo:bar");
  assert.equal(p.text, "foo:bar");
  assert.equal(p.filters.length, 0);
});
t("aliases map to canonical field", () => {
  assert.equal(parseQuery("platform:steam").filters[0].field, "provider");
});
t("quoted phrases kept whole", () => {
  const p = parseQuery('"wild hunt"');
  assert.equal(p.text, "wild hunt");
});

// ---- searchGames: fuzzy free text ----
t("fuzzy free text finds + ranks", () => {
  const r = searchGames(GAMES, "wild hunt");
  assert.ok(r.ranked);
  assert.equal(r.list[0].id, 1);
});
t("empty query returns all, unranked", () => {
  const r = searchGames(GAMES, "");
  assert.equal(r.list.length, 4);
  assert.equal(r.ranked, false);
});

// ---- searchGames: field filters ----
t("provider/platform filter", () =>
  assert.deepEqual(ids(searchGames(GAMES, "platform:steam")).sort(), [3, 4]));
t("installed:yes filter", () =>
  assert.deepEqual(ids(searchGames(GAMES, "installed:yes")).sort(), [1, 3]));
t("installed:no filter", () =>
  assert.deepEqual(ids(searchGames(GAMES, "installed:no")).sort(), [2, 4]));
t("year range filter", () =>
  assert.deepEqual(ids(searchGames(GAMES, "year:>2015")).sort(), [2, 3, 4]));
t("rating >= filter", () =>
  assert.deepEqual(ids(searchGames(GAMES, "rating:>=5")).sort(), [1, 3]));
t("genre filter (parses JSON list)", () =>
  assert.deepEqual(ids(searchGames(GAMES, "genre:rpg")).sort(), [1, 3]));
t("combined text + filters", () => {
  const r = searchGames(GAMES, "doom platform:steam installed:no");
  assert.deepEqual(ids(r), [4]);
});
t("!= operator excludes", () =>
  assert.deepEqual(ids(searchGames(GAMES, "provider:!=steam")).sort(), [1, 2]));
// A merged library tile (the same game on two stores) carries every store in
// `_providers`; `platform:` asks "is it owned there", like the Source facet.
t("platform: matches every store behind a merged tile", () => {
  const comet = { id: 9, title: "Pocket Comet", provider: "steam", installed: 1,
    _providers: ["epic", "steam"] };
  assert.deepEqual(ids(searchGames([comet], "platform:epic")), [9]);
  assert.deepEqual(ids(searchGames([comet], "platform:steam")), [9]);
  assert.deepEqual(ids(searchGames([comet], "platform:!=epic")), []);
});
t("controller: field filters by controller_support (null => unknown, alias pad)", () => {
  const games = [
    { id: 1, title: "A", sort_title: "a", controller_support: "full" },
    { id: 2, title: "B", sort_title: "b", controller_support: "none" },
    { id: 3, title: "C", sort_title: "c", controller_support: null },
  ];
  assert.deepEqual(searchGames(games, "controller:full").list.map((g) => g.id), [1]);
  assert.deepEqual(searchGames(games, "controller:none").list.map((g) => g.id), [2]);
  assert.deepEqual(searchGames(games, "pad:unknown").list.map((g) => g.id), [3]);
});

t("hours: filter counts account-synced hours too", () => {
  const games = [
    { id: 1, title: "A", sort_title: "a", total_playtime_secs: 0,
      account_playtime_secs: 20 * 3600 },                       // 20h on Steam
    { id: 2, title: "B", sort_title: "b", total_playtime_secs: 0 },
  ];
  assert.deepEqual(searchGames(games, "hours:>10").list.map((g) => g.id), [1]);
});

// ---- numbers are decided by the FIELD, not by what happens to be in it ----
// `hltb` / `beat` used to fall into the TEXT branch: `hltb:>5` matched every
// game whose length merely CONTAINED a 5 (and ignored the `>`), `beat:<5`
// matched nothing, and `hltb:10` matched 110 h as well as 10 h.
const LENGTHS = [
  { id: 1, title: "Short", sort_title: "short", hltb_main_secs: 3 * 3600 },
  { id: 2, title: "Ten", sort_title: "ten", hltb_main_secs: 10 * 3600 },
  { id: 3, title: "Epic", sort_title: "epic", hltb_main_secs: 110 * 3600 },
  { id: 4, title: "Unknown", sort_title: "unknown", hltb_main_secs: null },
];
t("hltb:>5 compares hours, it does not look for a 5", () =>
  assert.deepEqual(ids(searchGames(LENGTHS, "hltb:>5")).sort(), [2, 3]));
t("beat:<5 (alias) finds the short ones", () =>
  assert.deepEqual(ids(searchGames(LENGTHS, "beat:<5")), [1]));
t("hltb:10 is exactly ten hours, not 110", () =>
  assert.deepEqual(ids(searchGames(LENGTHS, "hltb:10")), [2]));
t("a game with no known length never satisfies a number", () =>
  assert.ok(!ids(searchGames(LENGTHS, "hltb:<999")).includes(4)));

// ---- ranges ----
t("year:2015..2020 is an inclusive range", () =>
  assert.deepEqual(ids(searchGames(GAMES, "year:2015..2020")).sort(), [1, 3, 4]));
t("year:!=2015..2020 is everything outside it", () =>
  assert.deepEqual(ids(searchGames(GAMES, "year:!=2015..2020")), [2]));
t("hltb takes a range too", () =>
  assert.deepEqual(ids(searchGames(LENGTHS, "hltb:5..50")), [2]));

// ---- quoted VALUES (a phrase after a field name) ----
const GENRES = [
  { id: 1, title: "Civ", sort_title: "civ", genres: '["Turn-based strategy (TBS)"]' },
  { id: 2, title: "Age", sort_title: "age", genres: '["Real Time Strategy (RTS)"]' },
];
t("genre:\"turn-based strategy\" keeps the phrase whole", () => {
  const p = parseQuery('genre:"turn-based strategy" civ');
  assert.equal(p.filters.length, 1);
  assert.equal(p.filters[0].value, "turn-based strategy");
  assert.equal(p.text, "civ");
});
t("a quoted field value filters", () =>
  assert.deepEqual(ids(searchGames(GENRES, 'genre:"turn-based strategy"')), [1]));
t("a quoted value after an operator filters", () =>
  assert.deepEqual(ids(searchGames(GENRES, 'genre:!="turn-based strategy"')), [2]));
t("a bare quoted phrase is still free text", () =>
  assert.equal(parseQuery('"wild hunt" platform:gog').text, "wild hunt"));

// ---- yes/no fields do not guess ----
t("installed:maybe is not a yes", () => {
  assert.deepEqual(ids(searchGames(GAMES, "installed:maybe")), []);
  assert.deepEqual(ids(searchGames(GAMES, "installed:perhaps")), []);
});
t("installed:yes still works after that", () =>
  assert.deepEqual(ids(searchGames(GAMES, "installed:yes")).sort(), [1, 3]));

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
console.log("\nall search tests passed");
