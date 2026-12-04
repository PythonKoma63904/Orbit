// Unit tests for app/web/js/achievements-derive.js — the "closest to done"
// ordering behind the achievements wall. Run directly:
// `node tests/js/achievements-derive.test.mjs`, or via pytest
// (test_achievements_derive_js.py). The module has no imports, so it loads
// straight off disk as a data: URL (mirrors home-order.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(
  join(here, "../../app/web/js/achievements-derive.js"), "utf8");
const { completionScore, achievementWall, wallTotals } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const game = (id, title) => ({ id, title, owned: 1 });
const prog = (unlocked, total) => ({ unlocked, total });

/* ── the score ───────────────────────────────────────────────────────────── */

t("a four-achievement game is not 'more finished' than 90 of 100", () => {
  // The whole reason the score is not plain unlocked/total: 3/4 is 75% and
  // 90/100 is 90%, but one tick of a four-item list must not outrank ninety
  // real unlocks. The damping is what keeps short lists off the top.
  assert.ok(completionScore(prog(90, 100)) > completionScore(prog(3, 4)));
  assert.ok(completionScore(prog(50, 100)) > completionScore(prog(3, 4)));
});

t("done is done — a finished list scores 1 whatever its length", () => {
  assert.equal(completionScore(prog(4, 4)), 1);
  assert.equal(completionScore(prog(100, 100)), 1);
  assert.ok(completionScore(prog(4, 4)) > completionScore(prog(99, 100)));
});

t("more of the same list is always further along", () => {
  assert.ok(completionScore(prog(60, 100)) > completionScore(prog(59, 100)));
  assert.equal(completionScore(prog(0, 100)), 0);
});

t("a longer list beats a shorter one at the same percentage", () => {
  assert.ok(completionScore(prog(50, 100)) > completionScore(prog(5, 10)));
});

t("no list at all is not a score", () => {
  assert.equal(completionScore(prog(0, 0)), -1);
  assert.equal(completionScore(null), -1);
  assert.equal(completionScore({}), -1);
});

/* ── the wall ────────────────────────────────────────────────────────────── */

t("only games orbit actually has a list for reach the wall", () => {
  // "Games with no achievement data at all must not fill the screen with
  // empty cards" — a near-empty section is hidden, not shown empty.
  const wall = achievementWall(
    [game(1, "Has one"), game(2, "Has none"), game(3, "Zero-length list")],
    { 1: prog(2, 10), 3: prog(0, 0) });
  assert.deepEqual(wall.map((w) => w.game.id), [1]);
});

t("orders the wall by how close each game is to done", () => {
  const wall = achievementWall(
    [game(1, "Nearly"), game(2, "Tiny done"), game(3, "Barely"),
     game(4, "Half")],
    { 1: prog(99, 100), 2: prog(4, 4), 3: prog(3, 4), 4: prog(50, 100) });
  assert.deepEqual(wall.map((w) => w.game.id), [2, 1, 4, 3]);
});

t("carries the numbers the card paints", () => {
  const [first] = achievementWall([game(1, "G")], { 1: prog(3, 8) });
  assert.equal(first.unlocked, 3);
  assert.equal(first.total, 8);
  assert.equal(first.pct, 38);         // rounded, for the bar and the label
  assert.equal(first.done, false);
  assert.equal(achievementWall([game(1, "G")], { 1: prog(8, 8) })[0].done, true);
});

t("ties break on the longer list, then the title", () => {
  const wall = achievementWall(
    [game(1, "Zed"), game(2, "Alpha"), game(3, "Long one")],
    { 1: prog(0, 10), 2: prog(0, 10), 3: prog(0, 40) });
  assert.deepEqual(wall.map((w) => w.game.id), [3, 2, 1]);
});

t("string keys from JSON find their game", () => {
  // /api/achievements/summary comes back with the ids as object keys, i.e.
  // strings — a straight `progress[g.id]` lookup would miss every one.
  const wall = achievementWall([game(7, "G")], { "7": prog(1, 4) });
  assert.equal(wall.length, 1);
});

t("hidden games stay off the wall", () => {
  const wall = achievementWall(
    [{ ...game(1, "Shown") }, { ...game(2, "Hidden"), hidden: 1 }],
    { 1: prog(1, 4), 2: prog(3, 4) });
  assert.deepEqual(wall.map((w) => w.game.id), [1]);
});

/* ── the header line ─────────────────────────────────────────────────────── */

t("totals count games, unlocks and fully-finished games", () => {
  const wall = achievementWall(
    [game(1, "A"), game(2, "B"), game(3, "C")],
    { 1: prog(4, 4), 2: prog(3, 10), 3: prog(0, 6) });
  assert.deepEqual(wallTotals(wall), { games: 3, unlocked: 7, total: 20,
                                       done: 1 });
});

t("totals of an empty wall are zeros, not NaN", () => {
  assert.deepEqual(wallTotals([]), { games: 0, unlocked: 0, total: 0, done: 0 });
});

process.exit(failed ? 1 : 0);
