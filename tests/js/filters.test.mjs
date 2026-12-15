// Unit tests for app/web/js/filters.js (pure structured filter model).
// Run directly: `node tests/js/filters.test.mjs`, or via pytest (test_filters_js.py).
// Loaded from source through a data: URL so it works regardless of package settings.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
// filters.js imports ./search.js by relative path; load it the same way the
// browser would by rewriting the import to a data: URL of search.js source.
const sigSrc = readFileSync(join(here, "../../app/web/js/game-signals.js"), "utf8");
const sigUrl = "data:text/javascript," + encodeURIComponent(sigSrc);
const searchSrc = readFileSync(join(here, "../../app/web/js/search.js"), "utf8")
  .replace("./game-signals.js", sigUrl);
const searchUrl = "data:text/javascript," + encodeURIComponent(searchSrc);
const playersSrc = readFileSync(join(here, "../../app/web/js/players-derive.js"), "utf8")
  .replace("./game-signals.js", sigUrl);
const playersUrl = "data:text/javascript," + encodeURIComponent(playersSrc);
let filtersSrc = readFileSync(join(here, "../../app/web/js/filters.js"), "utf8");
filtersSrc = filtersSrc.replace("./search.js", searchUrl)
  .replace("./players-derive.js", playersUrl);
const { emptyModel, isEmpty, matchModel, applyFilters, activeChips, removeChip,
        facetCounts, serializeView, deserializeView } =
  await import("data:text/javascript," + encodeURIComponent(filtersSrc));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const GAMES = [
  { id: 1, title: "Witcher 3", sort_title: "witcher 3", provider: "gog",
    installed: true, favorite: 1, multiplayer: "none", tag_ids: [10, 20],
    completion_status: "completed", genres: '["Role-playing (RPG)"]' },
  { id: 2, title: "Halo", sort_title: "halo", provider: "xbox",
    installed: false, favorite: 0, multiplayer: "online", tag_ids: [20],
    completion_status: "playing", genres: '["Shooter"]' },
  { id: 3, title: "Stardew", sort_title: "stardew", provider: "steam",
    installed: true, favorite: 0, multiplayer: "online", tag_ids: [],
    completion_status: "unset", genres: '["Simulator"]',
    themes: '["Survival"]', keywords: '["tower defense"]' },
  { id: 4, title: "Hades", sort_title: "hades", provider: "steam",
    installed: true, favorite: 0, multiplayer: "none", tag_ids: [],
    completion_status: "unset", genres: '["Hack and slash"]',
    themes: '["Action"]', keywords: '["roguelike","isometric"]' },
];
const ids = (r) => r.list.map((g) => g.id).sort();

t("emptyModel matches everything", () => {
  assert.equal(applyFilters(GAMES, emptyModel()).list.length, 4);
});
t("isEmpty true for empty, false when a facet is set", () => {
  assert.equal(isEmpty(emptyModel()), true);
  assert.equal(isEmpty({ ...emptyModel(), providers: ["steam"] }), false);
});
t("provider facet (OR within facet)", () => {
  assert.deepEqual(ids(applyFilters(GAMES, { ...emptyModel(), providers: ["gog", "xbox"] })), [1, 2]);
});
t("tag facet matches any selected tag", () => {
  assert.deepEqual(ids(applyFilters(GAMES, { ...emptyModel(), tags: [10] })), [1]);
  assert.deepEqual(ids(applyFilters(GAMES, { ...emptyModel(), tags: [20] })), [1, 2]);
});
t("installed tri-state", () => {
  assert.deepEqual(ids(applyFilters(GAMES, { ...emptyModel(), installed: true })), [1, 3, 4]);
  assert.deepEqual(ids(applyFilters(GAMES, { ...emptyModel(), installed: false })), [2]);
});
t("favorite only", () => {
  assert.deepEqual(ids(applyFilters(GAMES, { ...emptyModel(), favorite: true })), [1]);
});
t("completion facet", () => {
  assert.deepEqual(ids(applyFilters(GAMES, { ...emptyModel(), completion: ["playing"] })), [2]);
});
t("multiplayer facet", () => {
  assert.deepEqual(ids(applyFilters(GAMES, { ...emptyModel(), multiplayer: ["online"] })), [2, 3]);
});
t("genre facet (parses JSON list, case-insensitive substring via search? no — exact list)", () => {
  assert.deepEqual(ids(applyFilters(GAMES, { ...emptyModel(), genres: ["Shooter"] })), [2]);
});
t("genre facet also matches IGDB themes and keywords (one combined picker)", () => {
  assert.deepEqual(ids(applyFilters(GAMES, { ...emptyModel(), genres: ["roguelike"] })), [4]);
  assert.deepEqual(ids(applyFilters(GAMES, { ...emptyModel(), genres: ["tower defense"] })), [3]);
  assert.deepEqual(ids(applyFilters(GAMES, { ...emptyModel(), genres: ["Survival"] })), [3]);
  assert.deepEqual(ids(applyFilters(GAMES, { ...emptyModel(), genres: ["ROGUELIKE"] })), [4]); // case-insensitive
});
t("controller facet matches controller_support, null => unknown", () => {
  const games = [
    { id: 1, controller_support: "full" },
    { id: 2, controller_support: "none" },
    { id: 3, controller_support: null },
  ];
  const m = { ...emptyModel(), controller: ["full", "unknown"] };
  assert.deepEqual(games.filter((g) => matchModel(g, m)).map((g) => g.id), [1, 3]);
});
t("controller facet appears in activeChips", () => {
  const chips = activeChips({ ...emptyModel(), controller: ["none"] });
  assert.ok(chips.some((c) => c.facet === "controller" && c.value === "none"));
});
t("facets combine with AND across facets", () => {
  assert.deepEqual(ids(applyFilters(GAMES, { ...emptyModel(), installed: true, favorite: true })), [1]);
});
t("free text composes with facets", () => {
  assert.deepEqual(ids(applyFilters(GAMES, { ...emptyModel(), text: "halo", providers: ["xbox"] })), [2]);
});
t("activeChips lists each facet value", () => {
  const chips = activeChips({ ...emptyModel(), providers: ["gog"], tags: [20], installed: false });
  assert.equal(chips.length, 3);
  assert.ok(chips.some((c) => c.facet === "installed" && c.label === "Not installed"));
});
t("removeChip removes from a list facet and clears a scalar facet", () => {
  let m = { ...emptyModel(), providers: ["gog", "xbox"], installed: true };
  m = removeChip(m, "providers", "gog");
  assert.deepEqual(m.providers, ["xbox"]);
  m = removeChip(m, "installed", true);
  assert.equal(m.installed, null);
});
t("serialize/deserialize round-trips (text dropped, v:1)", () => {
  const m = { ...emptyModel(), providers: ["steam"], tags: [10], text: "ignored" };
  const json = serializeView(m, "playtime", -1);
  assert.equal(json.v, 1);
  assert.equal(json.filter.text, undefined);
  const back = deserializeView(JSON.stringify(json));
  assert.deepEqual(back.model.providers, ["steam"]);
  assert.deepEqual(back.model.tags, [10]);
  assert.equal(back.sort, "playtime");
  assert.equal(back.sortDir, -1);
  assert.equal(back.model.text, "");
});

// --- facet counts ("counts on every option") ---------------
// The rule: a count is measured against every OTHER active facet, never
// against its own. That is what makes ticking a second box inside one facet
// ADD to the wall, and it is why the numbers don't all collapse to 0 the
// moment you pick something.
t("counts every option when nothing is filtered", () => {
  const c = facetCounts(GAMES, emptyModel());
  assert.equal(c.providers.steam, 2);
  assert.equal(c.providers.gog, 1);
  assert.equal(c.providers.xbox, 1);
  assert.equal(c.completion.completed, 1);
  assert.equal(c.multiplayer.online, 2);
});
t("a facet does NOT count against itself", () => {
  // Steam is on. The other stores must still show their real numbers,
  // because ticking GOG too would ADD those games to the wall.
  const c = facetCounts(GAMES, { ...emptyModel(), providers: ["steam"] });
  assert.equal(c.providers.steam, 2);
  assert.equal(c.providers.gog, 1, "GOG must not read 0 just because Steam is on");
  assert.equal(c.providers.xbox, 1);
});
t("a facet DOES count against the others", () => {
  // With Steam on, the status counts describe Steam games only.
  const c = facetCounts(GAMES, { ...emptyModel(), providers: ["steam"] });
  assert.equal(c.completion.completed ?? 0, 0, "Witcher 3 is GOG, so it is out");
  assert.equal(c.installed.no, 0, "the only not-installed game is Halo, which is xbox");
  assert.equal(c.installed.yes, 2);
});
t("tri-state and boolean facets are counted too", () => {
  const c = facetCounts(GAMES, emptyModel());
  assert.equal(c.installed.yes + c.installed.no, GAMES.length);
  assert.equal(c.favorite.yes, 1);
});
t("genres/themes/keywords are counted in one bucket, lowercased", () => {
  const c = facetCounts(GAMES, emptyModel());
  assert.equal(c.genres.survival, 1);         // a theme
  assert.equal(c.genres["tower defense"], 1); // a keyword
  assert.equal(c.genres.shooter, 1);          // a genre
});
t("tags are counted by id", () => {
  const c = facetCounts(GAMES, emptyModel());
  assert.equal(c.tags[20], 2);
  assert.equal(c.tags[10], 1);
});
t("an option that would empty the wall counts 0, it is not omitted", () => {
  // xbox + installed:true has no games. The option must still be countable so
  // the panel can dim it rather than lie by leaving the number blank.
  const c = facetCounts(GAMES, { ...emptyModel(), installed: true });
  assert.equal(c.providers.xbox ?? 0, 0);
});

// The library wall merges the same game owned on several stores into ONE tile
// (mergeCopies, `_providers` = every store behind it) and filters the tiles. A
// tile's own `provider` is just the copy it launches, so "Source: Steam" asked
// of it alone lost every Steam game a user happens to have installed from Epic.
t("a merged tile is on every store it is owned on (facet and counts)", () => {
  const comet = { id: 501, title: "Pocket Comet", provider: "steam", installed: 1,
    _providers: ["epic", "steam"], tag_ids: [] };
  const list = [comet, GAMES[1]];
  assert.deepEqual(ids(applyFilters(list, { ...emptyModel(), providers: ["epic"] })), [501]);
  assert.deepEqual(ids(applyFilters(list, { ...emptyModel(), providers: ["steam"] })), [501]);
  const c = facetCounts(list, emptyModel());
  assert.equal(c.providers.epic, 1);
  assert.equal(c.providers.steam, 1);
  assert.equal(c.providers.xbox, 1);
});

// ---- "how many of you": the Players facet ----------------------
const PARTY = [
  { id: 1, title: "Deep Rock", coop: 1, multiplayer: "online", igdb_id: 1,
    players_online: 4, same_screen: 0 },
  { id: 2, title: "Terraria", coop: 1, multiplayer: "lan_online", igdb_id: 2,
    players_online: 255, same_screen: 0 },
  { id: 3, title: "Baldur's Gate 3", coop: 1, multiplayer: "online", igdb_id: 3,
    players_online: null, players_local: null, same_screen: 0 },
  { id: 4, title: "Hollow Knight", multiplayer: "none", igdb_id: 4, same_screen: 0 },
];
t("players: a chip keeps the games that take at least that many", () => {
  assert.deepEqual(ids(applyFilters(PARTY, { ...emptyModel(), players: ["4"] })), [1, 2]);
  assert.deepEqual(ids(applyFilters(PARTY, { ...emptyModel(), players: ["9"] })), [2]);
  assert.equal(isEmpty({ ...emptyModel(), players: ["4"] }), false);
});
t("players: 'not known yet' finds the '?' games, and ORs with a chip", () => {
  assert.deepEqual(ids(applyFilters(PARTY, { ...emptyModel(), players: ["unknown"] })), [3]);
  assert.deepEqual(ids(applyFilters(PARTY, { ...emptyModel(), players: ["9", "unknown"] })), [2, 3]);
});
t("players: counts never count the facet against itself", () => {
  const c = facetCounts(PARTY, { ...emptyModel(), players: ["9"] });
  assert.equal(c.players["2"], 2);
  assert.equal(c.players["4"], 2);
  assert.equal(c.players["5"], 1);
  assert.equal(c.players.unknown, 1);
});
t("players: a chip in the bar, removable, and a saved view keeps it", () => {
  const m = { ...emptyModel(), players: ["4"] };
  assert.deepEqual(activeChips(m).map((c) => [c.facet, c.value]), [["players", "4"]]);
  assert.deepEqual(removeChip(m, "players", "4").players, []);
  assert.deepEqual(deserializeView(serializeView(m, "title", 1)).model.players, ["4"]);
  // a view saved before the facet existed reads as "any number"
  assert.deepEqual(deserializeView({ v: 1, filter: { providers: [] } }).model.players, []);
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
console.log("\nall filters tests passed");
