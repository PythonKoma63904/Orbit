// Unit tests for app/web/js/collection-derive.js (the collection page's pure data
// layer). Run directly: `node tests/js/collection-derive.test.mjs`, or via pytest
// (test_collection_derive_js.py). No imports in the module, so it loads off disk.
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const mod = await import(pathToFileURL(
  join(here, "../../app/web/js/collection-derive.js")).href);
const { collectionLayout, featureColumns, collectionGenres, leadGame,
        moreLikeThis, effHours, seriesWall,
        COLLECTION_SORTS, sortCollectionGames } = mod;

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const H = 3600;

t("collectionLayout buckets by count incl. edges", () => {
  // A hand-made collection you have just created is EMPTY, and the sidebar's ＋
  // sends you straight to it. "many" painted "0 games" over an empty shelf
  // whose only Add button was hover-only (V10) — it gets its own state now.
  assert.equal(collectionLayout(0), "empty");
  assert.equal(collectionLayout(1), "solo");
  assert.equal(collectionLayout(2), "few");
  assert.equal(collectionLayout(4), "few");
  assert.equal(collectionLayout(5), "some");
  assert.equal(collectionLayout(9), "some");
  assert.equal(collectionLayout(10), "many");
  assert.equal(collectionLayout(40), "many");
});

t("featureColumns: 1->1, 2->2, 3->3, 4->2 (2x2)", () => {
  assert.equal(featureColumns(1), 1);
  assert.equal(featureColumns(2), 2);
  assert.equal(featureColumns(3), 3);
  assert.equal(featureColumns(4), 2);
});

t("effHours = round((local + account)/3600) — every launcher added", () => {
  assert.equal(effHours({ total_playtime_secs: 100 * H, account_playtime_secs: 60 * H }), 160);
  assert.equal(effHours({ account_playtime_secs: 90 * 60 }), 2);   // 1.5h -> 2
  assert.equal(effHours({}), 0);
});

t("collectionGenres tallies most-frequent across members, capped", () => {
  const owned = [
    { genres: '["RPG","Comedy"]' },
    { genres: '["RPG"]' },
    { genres: '["Comedy","Indie"]' },
  ];
  assert.deepEqual(collectionGenres(owned, 2), ["RPG", "Comedy"]);
  assert.deepEqual(collectionGenres([{ genres: "bad json" }], 3), []);
});

t("leadGame = most effective hours, ties by rating", () => {
  const owned = [
    { id: 1, total_playtime_secs: 10 * H, rating: 60 },
    { id: 2, total_playtime_secs: 96 * H, rating: 80 },
    { id: 3, total_playtime_secs: 96 * H, rating: 95 },   // same hours, higher rating
  ];
  assert.equal(leadGame(owned).id, 3);
  assert.equal(leadGame([]), null);
});

t("moreLikeThis: owned non-members sharing a genre, unplayed first", () => {
  const owned = [{ id: 1, genres: '["RPG","Comedy"]' }];
  const all = [
    { id: 1, genres: '["RPG"]' },                                  // member — excluded
    { id: 2, genres: '["RPG"]', total_playtime_secs: 5 * H, rating: 70 }, // played
    { id: 3, genres: '["Comedy"]', rating: 60 },                   // unplayed -> first
    { id: 4, genres: '["Strategy"]' },                             // no overlap — excluded
    { id: 5, genres: '["RPG"]', hidden: 1 },                       // hidden — excluded
  ];
  const out = moreLikeThis(owned, all, 12).map((g) => g.id);
  assert.deepEqual(out, [3, 2]);   // unplayed #3 before played #2; 1/4/5 excluded
});

t("moreLikeThis: account-synced hours count as played (rank after unplayed)", () => {
  const owned = [{ id: 1, genres: '["RPG"]' }];
  const all = [
    { id: 1, genres: '["RPG"]' },                                   // member
    // played 80h on the account only (never through orbit), better rated:
    // must still rank AFTER the truly never-played candidate.
    { id: 2, genres: '["RPG"]', account_playtime_secs: 80 * H, rating: 95 },
    { id: 3, genres: '["RPG"]', rating: 60 },                       // never played
  ];
  assert.deepEqual(moreLikeThis(owned, all, 12).map((g) => g.id), [3, 2]);
});

t("moreLikeThis empty when the collection has no genres", () => {
  assert.deepEqual(moreLikeThis([{ id: 1 }], [{ id: 2, genres: '["RPG"]' }]), []);
});

t("seriesWall merges owned+missing into one release-ordered checklist", () => {
  const owned = [{ id: 8, title: "B", release_date: "2017-01-01" },
                 { id: 7, title: "A", release_date: "2014-01-01" }];
  const missing = [{ igdb_id: 1, name: "Old", year: 2008 },
                   { igdb_id: 2, name: "New", year: 2020 }];
  const cells = seriesWall(owned, missing);
  assert.deepEqual(cells.map((c) => [c.year, c.owned]),
    [[2008, false], [2014, true], [2017, true], [2020, false]]);
  assert.equal(cells[1].game.title, "A");        // owned game object preserved
});

// ---- each collection remembers its own order (0027) ----------------------

const SORTABLE = [
  { id: 1, title: "Beta", sort_title: "Beta", user_rating: 3,
    release_date: "2019-05-01", total_playtime_secs: 2 * H,
    last_played_at: "2026-01-02T00:00:00+00:00" },
  { id: 2, title: "Alpha", sort_title: "Alpha", user_rating: 5,
    release_date: "2011-05-01", account_playtime_secs: 90 * H,
    account_last_played_at: "2026-06-02T00:00:00+00:00" },
  { id: 3, title: "Gamma", sort_title: "Gamma",
    release_date: "2024-05-01" },
];

t("sortCollectionGames: title is the default and never mutates the input", () => {
  const input = [...SORTABLE];
  assert.deepEqual(sortCollectionGames(input, "title").map((g) => g.id), [2, 1, 3]);
  assert.deepEqual(sortCollectionGames(input).map((g) => g.id), [2, 1, 3]);
  assert.deepEqual(input.map((g) => g.id), [1, 2, 3]);          // untouched
});

t("sortCollectionGames: playtime and last-played see ACCOUNT hours too", () => {
  // Alpha has 90 h and a 2026-06 date on the account only — a raw-column read
  // would call it "never played" and bury it (the drift game-signals exists for)
  assert.deepEqual(sortCollectionGames(SORTABLE, "playtime").map((g) => g.id),
                   [2, 1, 3]);
  assert.deepEqual(sortCollectionGames(SORTABLE, "last_played").map((g) => g.id),
                   [2, 1, 3]);
});

t("sortCollectionGames: newest release first, best rating first", () => {
  assert.deepEqual(sortCollectionGames(SORTABLE, "release").map((g) => g.id),
                   [3, 1, 2]);
  assert.deepEqual(sortCollectionGames(SORTABLE, "my_rating").map((g) => g.id),
                   [2, 1, 3]);
});

t("a key that no longer exists falls back to the default, never throws", () => {
  // the column can hold anything a hand-edited database put there, and an old
  // choice can outlive the option that wrote it
  assert.deepEqual(sortCollectionGames(SORTABLE, "vibes").map((g) => g.id),
                   [2, 1, 3]);
  assert.deepEqual(sortCollectionGames(SORTABLE, "").map((g) => g.id), [2, 1, 3]);
  assert.deepEqual(sortCollectionGames(null, "title"), []);
});

t("every offered sort key can actually be sorted by", () => {
  for (const [key, label] of COLLECTION_SORTS) {
    assert.equal(sortCollectionGames(SORTABLE, key).length, 3, key);
    assert.ok(label && label.trim(), `${key} has no label`);
  }
});

console.log(failed ? `\n${failed} FAILED` : "\nall passed");
process.exit(failed ? 1 : 0);
