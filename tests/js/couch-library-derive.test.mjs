// Unit tests for app/web/js/couch-library-derive.js (the couch wall's sources,
// sort, facets and grouping). Run directly: `node tests/js/couch-library-derive.test.mjs`,
// or via pytest (test_couch_library_derive_js.py). The desktop modules it
// composes are imported straight from app/web/js (they are plain ES modules).
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const js = join(here, "../../app/web/js");
const L = await import(pathToFileURL(join(js, "couch-library-derive.js")).href);

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const games = [
  { id: 1, title: "Alpha", provider: "steam", installed: 1, favorite: 1, completion_status: "playing",
    genres: '["RPG"]', tag_ids: [3], release_date: "2019-05-01", total_playtime_secs: 500 },
  { id: 2, title: "Bravo", provider: "steam", completion_status: "beaten", genres: '["Shooter"]',
    tag_ids: [], release_date: "2021-01-01", total_playtime_secs: 9000 },
  { id: 3, title: "Charlie", provider: "epic", installed: 1, completion_status: "completed",
    genres: '["RPG"]', tag_ids: [], release_date: "2019-08-01", total_playtime_secs: 100 },
  { id: 4, title: "Delta", provider: "folder:7", _providers: ["folder:7"], genres: "[]",
    tag_ids: [], release_date: null },
];

t("every frame source names its games; an unknown source names none", () => {
  assert.equal(L.wallSpec("all").filter(games[0]), true);
  assert.equal(L.wallSpec("favorites").filter(games[0]), true);
  assert.equal(L.wallSpec("favorites").filter(games[1]), false);
  assert.equal(L.wallSpec("installed").filter(games[2]), true);
  assert.equal(L.wallSpec("finished").filter(games[1]), true);
  assert.equal(L.wallSpec("finished").filter(games[0]), false);
  assert.equal(L.wallSpec("hidden").base, "hidden", "hidden games come from the hidden list");
  assert.equal(L.wallSpec("provider:epic").filter(games[2]), true);
  assert.equal(L.wallSpec("provider:epic").filter(games[1]), false);
  assert.equal(L.wallSpec("tag:3").filter(games[0]), true);
  assert.equal(L.wallSpec("genre:rpg").filter(games[2]), true, "genre is matched like the desktop");
  assert.equal(L.wallSpec("nonsense"), null);
  assert.equal(L.wallSpec("backlog"), null, "a page is not a wall");
});

t("a collection is a wall only when the couch has it", () => {
  const ctx = { collections: [{ key: "franchise:10", games: [games[0], games[3]] }] };
  const spec = L.wallSpec("collection:franchise:10", ctx);
  assert.ok(spec, "the collection is found by its keyspec, colons and all");
  assert.equal(spec.filter(games[0]), true);
  assert.equal(spec.filter(games[1]), false);
  assert.equal(L.wallSpec("collection:franchise:99", ctx), null);
});

t("a saved view opens the facets it saved and the sort it saved", () => {
  const view = { id: 5, filter_json: JSON.stringify({ v: 1,
    filter: { completion: ["beaten"] },
    sort: { by: "playtime", dir: -1 } }) };
  const spec = L.wallSpec("view:5", { views: [view] });
  assert.equal(spec.filter(games[1]), true, "beaten is what the view saved");
  assert.equal(spec.filter(games[0]), false);
  assert.deepEqual(spec.sort, { by: "playtime", dir: -1 });
  assert.equal(L.wallSpec("view:6", { views: [view] }), null);
});

t("cycle wraps both ways and starts from the first value when the value is unknown", () => {
  assert.equal(L.cycle(["a", "b", "c"], "c", 1), "a");
  assert.equal(L.cycle(["a", "b", "c"], "a", -1), "c");
  assert.equal(L.cycle(["a", "b", "c"], "zz", 1), "b");
});

t("the wall shows the facets, then the sort, then the groups", () => {
  const tools = L.freshTools();
  assert.deepEqual(L.wallShow(games, tools).tiles.map((g) => g.title),
    ["Alpha", "Bravo", "Charlie", "Delta"], "title A to Z by default");
  assert.equal(L.wallShow(games, tools).groups, null, "nothing grouped by default");

  tools.sort = "playtime";
  assert.equal(L.wallShow(games, tools).tiles[0].title, "Bravo", "playtime sorts most first");
  tools.dir = -1;
  assert.equal(L.wallShow(games, tools).tiles[0].title, "Delta", "reversed order");
  tools.dir = 1;

  tools.model = { ...tools.model, installed: true };
  assert.deepEqual(L.wallShow(games, tools).tiles.map((g) => g.title), ["Alpha", "Charlie"],
    "the installed facet narrows the wall");
  tools.model = { ...tools.model, installed: null };

  tools.group = "store";
  const grouped = L.wallShow(games, tools, { storeLabel: (p) => p.toUpperCase() }).groups;
  assert.deepEqual(grouped.map((g) => g.label), ["EPIC", "FOLDER:7", "STEAM"],
    "stores A to Z, each group keeps the sort's order inside");
  assert.deepEqual(grouped[2].tiles.map((g) => g.title), ["Bravo", "Alpha"],
    "Steam's group is in playtime order");
});

t("storesIn lists every store once, A to Z", () => {
  assert.deepEqual(L.storesIn(games), ["epic", "folder:7", "steam"]);
});

t("the sort keys and words are the desktop's", () => {
  assert.ok(L.SORT_KEYS.includes("playtime"));
  assert.equal(L.SORT_WORD("last_played"), "Last played");
  assert.equal(L.DIR_WORD(-1), "Z to A");
  assert.equal(L.GROUP_WORD("year"), "Year");
});


t("a studio's wall is the library's games by that developer, by name", () => {
  const spec = L.wallSpec("studio:Bethesda Softworks", {});
  assert.ok(spec, "studio:<name> is a wall");
  const by = (name) => games.filter((g) => spec.filter({ ...g, developer: name }));
  assert.equal(by("Bethesda Softworks").length, games.length);
  assert.equal(games.filter((g) => spec.filter({ ...g, developer: "Other" })).length, 0);
});

t("recently added is every game, newest first (the desktop's own added sort)", () => {
  const spec = L.wallSpec("recent", {});
  assert.ok(spec, "recent is a wall");
  assert.equal(spec.base, "all");
  assert.ok(games.every((g) => spec.filter(g)));
  assert.deepEqual(spec.sort, { by: "added", dir: 1 });
});

if (failed) { console.error(`${failed} test(s) failed`); process.exit(1); }
console.log("all couch-library-derive tests passed");
