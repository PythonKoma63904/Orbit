// Unit tests for app/web/js/library-sort.js (the Library's sort orders, shared
// by the desktop wall/list and couch's wall tools sheet).
// Run directly: `node tests/js/library-sort.test.mjs`, or via pytest
// (test_library_sort_js.py). library-sort imports ./game-signals.js, inlined as
// a data: URL (mirrors backlog-derive.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const read = (p) => readFileSync(join(here, p), "utf8");
const dataUrl = (s) => "data:text/javascript," + encodeURIComponent(s);

const sigUrl = dataUrl(read("../../app/web/js/game-signals.js"));
const src = read("../../app/web/js/library-sort.js")
  .replace("./game-signals.js", sigUrl);
const { SORTS, SORT_LABELS, sortGames, titleKey } = await import(dataUrl(src));
const library = read("../../app/web/js/views/library.js");

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const games = [
  { id: 1, title: "Zeta", sort_as: null, provider: "steam", release_date: "2019-01-01",
    added_at: "2026-01-05", user_rating: 3, total_playtime_secs: 3600,
    last_played_at: "2026-02-01T10:00:00" },
  { id: 2, title: "The Alpha", sort_as: "Alpha", provider: "epic", release_date: "2024-06-01",
    added_at: "2026-03-01", user_rating: 5, total_playtime_secs: 0,
    account_playtime_secs: 36000, account_last_played_at: "2026-05-01T10:00:00" },
  { id: 3, title: "Mid", provider: "gog", release_date: null, added_at: null,
    user_rating: null },   // nulls everywhere — must not throw
  { id: 4, title: "beta", provider: "steam", release_date: "2021-01-01",
    added_at: "2026-02-01", user_rating: 4, total_playtime_secs: 7200,
    last_played_at: "2026-03-01T10:00:00" },
];
const ids = (key, dir) => sortGames(games, key, dir).map((g) => g.id);

t("title sorts by sort_as, then the title, case-insensitively", () => {
  assert.deepEqual(ids("title"), [2, 4, 3, 1]);
  assert.equal(titleKey(games[1]), "Alpha");
});

t("last played reads the newest of every source (game-signals)", () => {
  assert.deepEqual(ids("last_played"), [2, 4, 1, 3]);
});

t("playtime is the summed hours game-signals reads, most first", () => {
  assert.deepEqual(ids("playtime"), [2, 4, 1, 3]);
});

t("release, added and rating sort newest/highest first, blanks last", () => {
  assert.deepEqual(ids("release"), [2, 4, 1, 3]);
  assert.deepEqual(ids("added"), [2, 4, 1, 3]);
  assert.deepEqual(ids("my_rating"), [2, 4, 1, 3]);
});

t("provider groups by store, then by title inside a store", () => {
  assert.deepEqual(ids("provider"), [2, 3, 4, 1]);
});

t("dir -1 reverses, and the input list is never mutated", () => {
  const before = games.map((g) => g.id);
  assert.deepEqual(ids("title", -1), [1, 3, 4, 2]);
  assert.deepEqual(games.map((g) => g.id), before);
});

t("an unknown key (a stale saved sort) falls back to title", () => {
  assert.deepEqual(ids("nonsense"), ids("title"));
});

t("every sort key has a label, and nothing is labelled without a sort", () => {
  assert.deepEqual(Object.keys(SORT_LABELS).sort(), Object.keys(SORTS).sort());
});

t("same order as the desktop for every key: library.js sorts with THIS SORTS", () => {
  assert.match(library, /import \{[^}]*\bSORTS\b[^}]*\} from "\.\.\/library-sort\.js"/);
  assert.doesNotMatch(library, /const SORTS\s*=/, "library.js grew its own SORTS again");
  assert.match(library, /SORTS\[sort\]\(a, b\)/);
});

t("every label is the desktop's own word (the Sort by select or a list column)", () => {
  for (const [key, label] of Object.entries(SORT_LABELS)) {
    const inSelect = library.includes(`<option value="${key}"\${sel("${key}")}>${label}</option>`);
    const inColumns = library.includes(`["${key}", "${label}"]`);
    assert.ok(inSelect || inColumns, `${key}: "${label}" is not a word the desktop uses`);
  }
});

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall library-sort tests passed");
