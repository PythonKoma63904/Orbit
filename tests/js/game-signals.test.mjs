// Unit tests for app/web/js/game-signals.js — THE one definition of "have I
// played this?" / "for how long?" / "when last?". Local tracking and account-
// synced history together (guarded by test_js_hygiene.py so per-view copies
// can't drift account-blind again — the v3.4.4 bug class).
// Run directly: `node tests/js/game-signals.test.mjs`, or via pytest
// (test_game_signals_js.py). No imports in the module, so it loads off disk.
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";
import { readFileSync } from "node:fs";

const here = dirname(fileURLToPath(import.meta.url));
const mod = await import(pathToFileURL(
  join(here, "../../app/web/js/game-signals.js")).href);
const { effectiveSecs, ownStoreSecs, playedAny, lastPlayedMax, finishedGame } = mod;
// ONE table, read by this suite AND tests/test_playtime_sources.py
const CASES = JSON.parse(readFileSync(
  join(here, "fixtures", "playtime-cases.json"), "utf8"));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

t("effectiveSecs ADDS local and account (not the old MAX)", () => {
  assert.equal(effectiveSecs({ total_playtime_secs: 100, account_playtime_secs: 70 }), 170);
  assert.equal(effectiveSecs({ total_playtime_secs: 30, account_playtime_secs: 500 }), 530);
  assert.equal(effectiveSecs({}), 0);
  assert.equal(effectiveSecs({ total_playtime_secs: null, account_playtime_secs: "12" }), 12);
});

for (const c of CASES.hours) {
  t(`hours (the table Python reads too): ${c.why}`, () => {
    assert.equal(effectiveSecs(c.game), c.secs);
  });
}

// The launcher cases are the per-source half: Python groups the sources into
// launchers and writes the columns; the mirror, given those columns, must
// land on the same total the per-launcher view adds up to.
for (const c of CASES.launchers) {
  t(`launchers (the columns Python writes, summed here): ${c.why}`, () => {
    assert.equal(effectiveSecs({ ...c.game, ...c.columns }), c.secs);
  });
}

for (const c of CASES.last_played) {
  t(`last played (the table Python reads too): ${c.why}`, () => {
    assert.equal(lastPlayedMax(c.game), c.last);
  });
}

t("playedAny sees every source, whatever the user picked to count", () => {
  assert.equal(playedAny({ imported_playtime_secs: 60 }), true);
  assert.equal(playedAny({ imported_last_played_at: "2023-11-02T09:15:00+00:00" }), true);
  assert.equal(playedAny({ total_playtime_secs: 0, imported_playtime_secs: 1800000,
                           playtime_pick: "orbit" }), true);
});

t("playedAny: hours the user typed are history too", () => {
  assert.equal(playedAny({ manual_playtime_secs: 60 }), true);
});

t("ownStoreSecs: the store's own clock — the largest reading, never another launcher", () => {
  assert.equal(ownStoreSecs({ total_playtime_secs: 3780, account_playtime_secs: 600 }), 3780);
  assert.equal(ownStoreSecs({ account_playtime_secs: 250, store_import_secs: 300 }), 300);
  assert.equal(ownStoreSecs({ manual_playtime_secs: 9000, imported_playtime_secs: 9000 }), 0);
  assert.equal(ownStoreSecs({}), 0);
});

t("playedAny: any history at all, local OR synced", () => {
  assert.equal(playedAny({}), false);
  assert.equal(playedAny({ total_playtime_secs: 1 }), true);
  assert.equal(playedAny({ account_playtime_secs: 1 }), true);
  assert.equal(playedAny({ last_played_at: "2024-01-01T00:00:00Z" }), true);
  assert.equal(playedAny({ account_last_played_at: "2024-01-01T00:00:00Z" }), true);
  assert.equal(playedAny({ total_playtime_secs: 0, account_playtime_secs: 0 }), false);
});

t("lastPlayedMax picks the newer of the two dates, null-safe", () => {
  assert.equal(lastPlayedMax({}), null);
  assert.equal(lastPlayedMax({ last_played_at: "2024-05-01" }), "2024-05-01");
  assert.equal(lastPlayedMax({ account_last_played_at: "2024-06-01" }), "2024-06-01");
  assert.equal(lastPlayedMax({ last_played_at: "2024-05-01",
                               account_last_played_at: "2024-06-01" }), "2024-06-01");
  assert.equal(lastPlayedMax({ last_played_at: "2024-07-01",
                               account_last_played_at: "2024-06-01" }), "2024-07-01");
});

t("finishedGame: beaten and completed only — abandoned is over, not finished", () => {
  assert.equal(finishedGame({ completion_status: "beaten" }), true);
  assert.equal(finishedGame({ completion_status: "completed" }), true);
  assert.equal(finishedGame({ completion_status: "abandoned" }), false);
  assert.equal(finishedGame({ completion_status: "playing" }), false);
  assert.equal(finishedGame({ completion_status: "plan" }), false);
  assert.equal(finishedGame({ completion_status: "unset" }), false);
  assert.equal(finishedGame({}), false);
  assert.equal(finishedGame(null), false);
});

console.log(failed ? `\n${failed} FAILED` : "\nall game-signals tests passed");
process.exit(failed ? 1 : 0);
