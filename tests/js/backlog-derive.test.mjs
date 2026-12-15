// Unit tests for app/web/js/backlog-derive.js (the Pile-of-Shame brain).
// Run directly: `node tests/js/backlog-derive.test.mjs`, or via pytest
// (test_backlog_derive_js.py). backlog-derive imports ./pick.js which imports
// ./recommend.js — both are inlined as data: URLs (mirrors pick.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const read = (p) => readFileSync(join(here, p), "utf8");
const dataUrl = (s) => "data:text/javascript," + encodeURIComponent(s);

const sigUrl = dataUrl(read("../../app/web/js/game-signals.js"));
const src = read("../../app/web/js/backlog-derive.js")
  .replace("./game-signals.js", sigUrl);
const D = await import(dataUrl(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const H = 3600;
const GAMES = [
  // never-played, highly rated, installed → pile + top-rated-untouched
  { id: 1, title: "Dead Cells", installed: 1, total_playtime_secs: 0,
    genres: '["Puzzle"]', completion_status: "unset", rating: 79, hltb_main_secs: 5 * H },
  // started a little → pile + jump-back-in
  { id: 2, title: "Celeste", installed: 1, total_playtime_secs: 2.3 * H,
    genres: '["Adventure"]', completion_status: "unset", rating: 84, hltb_main_secs: 16 * H },
  // 460h, no hltb (endless) → ACTIVE MAIN, excluded
  { id: 3, title: "Factorio", installed: 1, total_playtime_secs: 460 * H,
    genres: '["Simulator"]', completion_status: "unset", rating: 86, hltb_main_secs: 0 },
  // marked completed → finished, excluded from pile, counts as finished
  { id: 4, title: "Portal 2", installed: 1, total_playtime_secs: 12 * H,
    genres: '["Puzzle"]', completion_status: "completed", rating: 95 },
  // junk: test server → excluded
  { id: 5, title: "Hollow Knight Public Test Server", installed: 0,
    total_playtime_secs: 0, completion_status: "unset", rating: null },
  // hidden → excluded
  { id: 6, title: "Hidden RPG", installed: 1, hidden: 1, total_playtime_secs: 0,
    genres: '["Role-playing (RPG)"]', completion_status: "unset", rating: 90 },
  // not installed, never played → pile (installedOnly drops it)
  { id: 7, title: "Fallout", installed: 0, total_playtime_secs: 0,
    genres: '["Role-playing (RPG)"]', completion_status: "unset", rating: 89, hltb_main_secs: 39 * H },
  // 40h into a 100h RPG → still in the pile (not a main)
  { id: 8, title: "Big RPG", installed: 1, total_playtime_secs: 40 * H,
    genres: '["Role-playing (RPG)"]', completion_status: "unset", rating: 88, hltb_main_secs: 100 * H },
];

t("inPile keeps unfinished real owned games, drops finished/hidden/junk/mains", () => {
  const ids = D.pileGames(GAMES).map((g) => g.id).sort();
  assert.deepEqual(ids, [1, 2, 7, 8]);   // 3 main, 4 finished, 5 junk, 6 hidden all gone
});

t("a long playthrough under its HLTB length is NOT a main", () => {
  assert.equal(D.isActiveMain(GAMES[7]), false);   // 40h of 100h
  assert.equal(D.isActiveMain(GAMES[2]), true);    // 460h, endless
});

t("installedOnly drops not-installed games", () => {
  const ids = D.pileGames(GAMES, { installedOnly: true }).map((g) => g.id).sort();
  assert.deepEqual(ids, [1, 2, 8]);   // 7 (Fallout, not installed) gone
});

t("pileCounts splits never-started vs in-progress and counts finished", () => {
  const c = D.pileCounts(GAMES);
  assert.equal(c.total, 4);
  assert.equal(c.neverStarted, 2);   // 1, 7
  assert.equal(c.inProgress, 2);     // 2, 8
  assert.equal(c.finished, 1);       // 4
});

// ---- Batch B: moods ----
const BG = (over = {}) => ({ id: 900, hidden: 0, completion_status: "unset",
  total_playtime_secs: 0, account_playtime_secs: 0, title: "A", rating: 0,
  genres: "[]", themes: "[]", keywords: "[]", multiplayer: "none",
  hltb_main_secs: null, installed: 1, franchises: "[]", ...over });

t("MOODS: chill matches puzzle/sim; intense matches shooter/horror", () => {
  const chill = D.MOODS.find((m) => m.id === "chill");
  const intense = D.MOODS.find((m) => m.id === "intense");
  assert.equal(chill.match(BG({ genres: '["Puzzle"]' })), true);
  assert.equal(chill.match(BG({ genres: '["Shooter"]' })), false);
  assert.equal(intense.match(BG({ genres: '["Shooter"]' })), true);
  assert.equal(intense.match(BG({ themes: '["Horror"]' })), true);
});

t("MOODS: story via RPG/adventure genres or story-rich keyword", () => {
  const story = D.MOODS.find((m) => m.id === "story");
  assert.equal(story.match(BG({ genres: '["Role-playing (RPG)"]' })), true);
  assert.equal(story.match(BG({ keywords: '["Story Rich"]' })), true);
  assert.equal(story.match(BG({ genres: '["Racing"]' })), false);
});

t("MOODS: coop = REAL co-op, not any online play; short = hltb <= 6h", () => {
  const coop = D.MOODS.find((m) => m.id === "coop");
  const short = D.MOODS.find((m) => m.id === "short");
  assert.equal(coop.match(BG({ coop: 1, multiplayer: "online" })), true);
  assert.equal(coop.match(BG({ coop: 1, multiplayer: "none" })), true);   // couch only
  assert.equal(coop.match(BG({ multiplayer: "lan_online" })), true);      // LAN co-op flag
  // Apex / CS2 / Arena Blitz: online, but not co-op
  assert.equal(coop.match(BG({ coop: 0, multiplayer: "online" })), false);
  assert.equal(coop.match(BG({ multiplayer: "online" })), false);         // never asked yet
  assert.equal(coop.match(BG({ multiplayer: "none" })), false);
  assert.equal(short.match(BG({ hltb_main_secs: 5 * H })), true);
  assert.equal(short.match(BG({ hltb_main_secs: 9 * H })), false);
  assert.equal(short.match(BG({ hltb_main_secs: null })), false);
});

t("mergeCopies: co-op known on one copy belongs to the game", () => {
  const a = BG({ id: 1, igdb_id: 5, coop: null }), b = BG({ id: 2, igdb_id: 5, coop: 1 });
  assert.equal(D.mergeCopies([a, b])[0].coop, 1);
});

t("mergeCopies: a player count known on one copy belongs to the game", () => {
  const a = BG({ id: 1, igdb_id: 5, players_online: null, same_screen: null }),
        b = BG({ id: 2, igdb_id: 5, players_online: 4, same_screen: 1, players_typed: 6 });
  const m = D.mergeCopies([a, b])[0];
  assert.deepEqual([m.players_online, m.same_screen, m.players_typed], [4, 1, 6]);
});

t("applyMood filters, preserves order, null/unknown mood = same list", () => {
  const a = BG({ id: 1, genres: '["Puzzle"]' }), b = BG({ id: 2, genres: '["Shooter"]' });
  assert.deepEqual(D.applyMood([a, b], "chill").map((g) => g.id), [1]);
  assert.deepEqual(D.applyMood([a, b], null).map((g) => g.id), [1, 2]);
  assert.deepEqual(D.applyMood([a, b], "nope").map((g) => g.id), [1, 2]);
});

t("mergeCopies: cross-provider copies collapse, playtime added, last-played maxed", () => {
  const steam = BG({ id: 1, igdb_id: 77, provider: "steam", installed: 0,
    total_playtime_secs: 0, account_playtime_secs: 10 * H,
    account_last_played_at: "2026-05-01T00:00:00+00:00" });
  const ubi = BG({ id: 2, igdb_id: 77, provider: "ubisoft", installed: 1,
    total_playtime_secs: 0, account_playtime_secs: 0 });
  const other = BG({ id: 3, igdb_id: 88 });
  const merged = D.mergeCopies([steam, ubi, other]);
  assert.equal(merged.length, 2);
  const m = merged.find((g) => g.igdb_id === 77);
  assert.equal(m.id, 2);                        // installed copy is the launch target
  assert.equal(D.effectivePlaytime(m), 10 * H); // but the hours aren't lost
  assert.equal(D.played(m), true);              // so it can't land in "never started"
});

t("mergeCopies: imported hours and the user's pick survive the merge", () => {
  const epic = BG({ id: 1, igdb_id: 70, provider: "epic", total_playtime_secs: 0,
    account_playtime_secs: null });
  const xbox = BG({ id: 2, igdb_id: 70, provider: "xbox", total_playtime_secs: 0,
    imported_playtime_secs: 760 * H,
    imported_last_played_at: "2023-11-02T09:15:00+00:00" });
  const [m] = D.mergeCopies([epic, xbox]);
  assert.equal(D.effectivePlaytime(m), 760 * H);
  assert.equal(m.imported_last_played_at, "2023-11-02T09:15:00+00:00");
  const picked = BG({ ...xbox, id: 3, playtime_pick: "orbit" });
  assert.equal(D.effectivePlaytime(D.mergeCopies([epic, picked])[0]), 0);
});

t("mergeCopies: copies on two launchers ADD UP, each store once", () => {
  // Steam copy: Steam says 10 h, Galaxy reads Steam as 9 h (one launcher),
  // orbit timed 2 h. Epic copy: Galaxy says 5 h on Epic and 3 h on Xbox, and
  // the user typed 1 h. The game's hours are every launcher once: 10+2+5+3+1.
  const steam = BG({ id: 1, igdb_id: 71, provider: "steam", total_playtime_secs: 2 * H,
    account_playtime_secs: 10 * H, store_import_secs: 9 * H });
  const epic = BG({ id: 2, igdb_id: 71, provider: "epic", total_playtime_secs: 0,
    account_playtime_secs: null, store_import_secs: 5 * H,
    imported_playtime_secs: 3 * H, manual_playtime_secs: 1 * H });
  assert.equal(D.effectivePlaytime(D.mergeCopies([steam, epic])[0]), 21 * H);
  assert.equal(D.effectivePlaytime(D.mergeCopies([epic, steam])[0]), 21 * H);
});

t("mergeCopies: any finished copy makes the merged one finished", () => {
  const a = BG({ id: 1, igdb_id: 5, completion_status: "completed" });
  const b = BG({ id: 2, igdb_id: 5 });
  assert.equal(D.mergeCopies([a, b])[0].completion_status, "completed");
});

// A tile shows the strongest status of its copies, but it is the ROWS that get
// written. ARK: Epic "plan" (not installed), Steam "unset" (installed, so the
// tile's id). The undo used to put the tile's "plan" back on the Steam row,
// which never held it — an undo that changes something is not an undo.
t("amnestyPlan: a merged tile writes every row, and undoes each to its OWN status", () => {
  const epic = BG({ id: 1, igdb_id: 9, installed: 0, completion_status: "plan" });
  const steam = BG({ id: 2, igdb_id: 9, installed: 1, completion_status: "unset" });
  const [ark] = D.mergeCopies([epic, steam]);
  assert.equal(ark.id, 2);
  assert.equal(ark.completion_status, "plan");     // the tile: strongest wins
  const plan = D.amnestyPlan([ark], [2], "abandoned");
  assert.equal(plan.count, 1, "the user picked one game");
  assert.deepEqual(plan.ids, [2]);
  assert.deepEqual([...plan.writes].sort(), [1, 2]);
  const byStatus = Object.fromEntries(plan.restore.map((g) => [g.status, g.ids]));
  assert.deepEqual(byStatus, { plan: [1], unset: [2] });
  // a row already at the verdict is written but has nothing to put back
  const done = D.mergeCopies([
    BG({ id: 3, igdb_id: 4, completion_status: "abandoned" }),
    BG({ id: 4, igdb_id: 4, completion_status: "unset" })])[0];
  assert.deepEqual(D.amnestyPlan([done], [3], "abandoned").restore,
    [{ status: "unset", ids: [4] }]);
  // and merging twice (Home does) loses nobody's status
  const twice = D.mergeCopies(D.mergeCopies([epic, steam]));
  assert.deepEqual(twice[0]._statuses, { 1: "plan", 2: "unset" });
});

// ---- ONE merge for the whole app (V18) ------------------------------------
// The library wall used to carry its own `dedupe()` with different rules (IGDB
// id only; the installed copy's whole row replaced everything, favourite and
// status included). It reads mergeCopies now, so the tile has to carry what
// the wall acts on: every row behind it, every store it is owned on, and the
// hand-set facts of ANY copy — merging may never make something the user set vanish.
t("mergeCopies records every row and every store behind a tile", () => {
  const a = BG({ id: 105, igdb_id: 9, provider: "epic", installed: 0 });
  const b = BG({ id: 169, igdb_id: 9, provider: "steam", installed: 1 });
  const solo = BG({ id: 7, igdb_id: 4, provider: "gog" });
  const [ark, gwent] = D.mergeCopies([a, b, solo]);
  assert.deepEqual(ark._ids, [105, 169]);
  assert.deepEqual(ark._providers, ["epic", "steam"]);
  assert.equal(ark.id, 169);                       // still the installed copy
  assert.deepEqual(gwent._ids, [7]);
  assert.deepEqual(gwent._providers, ["gog"]);
  assert.equal(a._ids, undefined, "the originals are never written to");
});

t("mergeCopies over an already-merged list keeps every row (Home merges twice)", () => {
  const once = D.mergeCopies([BG({ id: 1, igdb_id: 5, provider: "steam" }),
    BG({ id: 2, igdb_id: 5, provider: "epic" })]);
  const twice = D.mergeCopies(once);
  assert.equal(twice.length, 1);
  assert.deepEqual(twice[0]._ids, [1, 2]);
  assert.deepEqual(twice[0]._providers, ["steam", "epic"]);
});

t("mergeCopies: a heart, a rating or a tag on ANY copy belongs to the game", () => {
  const a = BG({ id: 1, igdb_id: 5, favorite: 0, user_rating: null, tag_ids: [3] });
  const b = BG({ id: 2, igdb_id: 5, favorite: 1, user_rating: 4, tag_ids: [3, 8] });
  const m = D.mergeCopies([a, b])[0];
  assert.equal(m.favorite, 1);
  assert.equal(m.user_rating, 4);
  assert.deepEqual(m.tag_ids, [3, 8]);
});

t("mergeCopies: a status the user set beats 'unset', a verdict beats a plan", () => {
  const pick = (...st) => D.mergeCopies(st.map((s, i) =>
    BG({ id: i + 1, igdb_id: 5, completion_status: s })))[0].completion_status;
  assert.equal(pick("unset", "plan"), "plan");     // ARK: Epic unset + Steam plan
  assert.equal(pick("plan", "playing"), "playing");
  assert.equal(pick("playing", "abandoned"), "abandoned");
  assert.equal(pick("completed", "plan"), "completed");
  assert.equal(pick(null, "unset"), null);         // nothing set stays nothing set
});

t("mergeCopies: with nothing installed, an owned copy is the one to install", () => {
  const folder = BG({ id: 123, igdb_id: 6, provider: "folder-x", installed: 0,
    owned: 0, store_url: null });
  const gog = BG({ id: 57, igdb_id: 6, provider: "gog", installed: 0, owned: 1,
    store_url: "goggalaxy://openGameView/1" });
  const m = D.mergeCopies([folder, gog])[0];
  assert.equal(m.id, 57);
  assert.equal(m.owned, 1);
  assert.equal(m.store_url, "goggalaxy://openGameView/1");
});

t("mergeCopies: a copy with art fills the gaps of one without", () => {
  const bare = BG({ id: 1, igdb_id: 5, cover_path: null, logo_path: null });
  const arted = BG({ id: 2, igdb_id: 5, cover_path: "covers/2.jpg",
    logo_path: "logos/2.png", background_path: "bg/2.jpg" });
  const m = D.mergeCopies([bare, arted])[0];
  assert.equal(m.cover_path, "covers/2.jpg");
  assert.equal(m.logo_path, "logos/2.png");
  assert.equal(m.background_path, "bg/2.jpg");
});

t("backlogPool honours the merge_duplicates display setting", () => {
  const a = BG({ id: 1, igdb_id: 5 }), b = BG({ id: 2, igdb_id: 5 });
  assert.equal(D.backlogPool([a, b], {}).length, 1);                        // default on
  assert.equal(D.backlogPool([a, b], { merge_duplicates: false }).length, 2);
});

// ---- the wall's sort order -------------------------------------
t("PILE_SORTS: four axes, and NOT 'longest owned'", () => {
  const ids = D.PILE_SORTS.map((s) => s.id);
  assert.deepEqual(ids, ["best", "new", "cold", "quick"]);
  assert.ok(D.PILE_SORTS.every((s) => s.label && s.note),
    "every sort names itself and says what it means");
  assert.ok(!/owned/i.test(JSON.stringify(D.PILE_SORTS)),
    "added_at is the IMPORT date, not a purchase date — that sort would lie");
});

t("sortPile: never-opened first, then by rating", () => {
  const played = BG({ id: 1, rating: 95, total_playtime_secs: 5 * H });
  const fresh = BG({ id: 2, rating: 70 });
  const freshBetter = BG({ id: 3, rating: 90 });
  assert.deepEqual(D.sortPile([played, fresh, freshBetter], "new").map((g) => g.id),
    [3, 2, 1]);
});

t("sortPile: longest untouched reads through game-signals, not a raw column", () => {
  // the ACCOUNT date is the newer one here; a raw last_played_at read would
  // put this game first instead of last
  const acct = BG({ id: 1, last_played_at: "2017-01-01T00:00:00+00:00",
                    account_last_played_at: "2026-08-01T00:00:00+00:00" });
  const old = BG({ id: 2, last_played_at: "2018-01-01T00:00:00+00:00" });
  const never = BG({ id: 3 });
  const order = D.sortPile([acct, old, never], "cold").map((g) => g.id);
  assert.deepEqual(order, [2, 1, 3],
    "2018 before the account-2026 game, and never-opened last");
});

t("sortPile: quickest to finish puts unknown lengths last", () => {
  const long = BG({ id: 1, hltb_main_secs: 40 * H });
  const short = BG({ id: 2, hltb_main_secs: 4 * H });
  const unknown = BG({ id: 3, rating: 99 });
  assert.deepEqual(D.sortPile([long, short, unknown], "quick").map((g) => g.id),
    [2, 1, 3]);
});

t("sortPile copies, and an unknown id falls back to best", () => {
  const a = BG({ id: 1, rating: 10 }), b = BG({ id: 2, rating: 90 });
  const input = [a, b];
  const out = D.sortPile(input, "nonsense");
  assert.deepEqual(out.map((g) => g.id), [2, 1]);
  assert.deepEqual(input.map((g) => g.id), [1, 2], "the caller's array is untouched");
});

// ---- amnesty: taking many games off the pile at once ----------------------

const PILE = [
  { id: 1, title: "Alpha", completion_status: "unset" },
  { id: 2, title: "Beta", completion_status: "plan" },
  { id: 3, title: "Gamma", completion_status: "playing" },
  { id: 4, title: "Delta" },                       // no status at all
];

t("amnestyPlan counts exactly the games it will write to", () => {
  const plan = D.amnestyPlan(PILE, [1, 2, 3], "abandoned");
  assert.equal(plan.count, 3);
  assert.deepEqual(plan.ids, [1, 2, 3]);
  assert.deepEqual(plan.titles, ["Alpha", "Beta", "Gamma"]);
});

t("an id that isn't in the pile is dropped, and duplicates count once", () => {
  // the count is what the confirm shows the user — it may never be bigger than the
  // number of games the write will actually touch
  const plan = D.amnestyPlan(PILE, [1, 1, 999, 2], "abandoned");
  assert.deepEqual(plan.ids, [1, 2]);
  assert.equal(plan.count, 2);
});

t("the undo groups by what each game was BEFORE, never one value for all", () => {
  const plan = D.amnestyPlan(PILE, [1, 2, 3, 4], "abandoned");
  const groups = Object.fromEntries(plan.restore.map((g) => [g.status, g.ids]));
  assert.deepEqual(groups.unset, [1, 4]);        // a missing status IS "unset"
  assert.deepEqual(groups.plan, [2]);
  assert.deepEqual(groups.playing, [3]);
});

t("a game already at the new status has nothing to put back", () => {
  const done = [{ id: 9, title: "Done", completion_status: "abandoned" }];
  const plan = D.amnestyPlan([...PILE, ...done], [1, 9], "abandoned");
  assert.deepEqual(plan.ids, [1, 9]);            // still written (harmless)
  assert.deepEqual(plan.restore, [{ status: "unset", ids: [1] }]);
});

t("nothing selected is a plan that does nothing", () => {
  const plan = D.amnestyPlan(PILE, [], "abandoned");
  assert.equal(plan.count, 0);
  assert.deepEqual(plan.ids, []);
  assert.deepEqual(plan.restore, []);
});

// ---- w3-whats-left: "done with it" is not "finished it" ------------------
// Two lists that look the same and are not. `isFinished` (DONE_WITH) answers
// "has this left the pile" and includes `abandoned`; FINISHED_STATUSES answers
// "did the user finish it" and must not. The sidebar's Finished wall and the pile
// ribbon's `finished` number both read the second one, so a drift here would
// quietly put every game the user gave up on into a wall of accomplishments.

t("FINISHED_STATUSES is beaten + completed, and nothing else", () => {
  assert.deepEqual([...D.FINISHED_STATUSES].sort(), ["beaten", "completed"]);
});

t("isFinished is the WIDER question and still includes abandoned", () => {
  // The two exist on purpose and this pins the difference, so neither can
  // absorb the other the next time someone tidies them up: `isFinished` asks
  // "has this left the pile" and `FINISHED_STATUSES` asks "did the user finish it".
  assert.equal(D.isFinished({ completion_status: "abandoned" }), true);
  assert.ok(!D.FINISHED_STATUSES.includes("abandoned"),
    "'not for me' is not an achievement");
  assert.equal(D.isFinished({ completion_status: "beaten" }), true);
  assert.ok(D.FINISHED_STATUSES.includes("beaten"));
});

t("pileCounts' finished number reads the same list", () => {
  const games = [
    { id: 1, title: "A", completion_status: "beaten" },
    { id: 2, title: "B", completion_status: "completed" },
    { id: 3, title: "C", completion_status: "abandoned" },
    { id: 4, title: "D", completion_status: "unset" },
  ];
  assert.equal(D.pileCounts(games).finished, 2);
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall backlog-derive tests passed");
