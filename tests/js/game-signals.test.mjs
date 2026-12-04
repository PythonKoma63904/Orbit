// Unit tests for app/web/js/game-signals.js — THE one definition of "have I
// played this?" / "for how long?" / "when last?". Local tracking and account-
// synced history together (guarded by test_js_hygiene.py so per-view copies
// can't drift account-blind again — the v3.4.4 bug class).
// Run directly: `node tests/js/game-signals.test.mjs`, or via pytest
// (test_game_signals_js.py). No imports in the module, so it loads off disk.
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const mod = await import(pathToFileURL(
  join(here, "../../app/web/js/game-signals.js")).href);
const { effectiveSecs, playedAny, lastPlayedMax, finishedGame } = mod;

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

t("effectiveSecs = MAX of local and account (overlap, never summed)", () => {
  assert.equal(effectiveSecs({ total_playtime_secs: 100, account_playtime_secs: 70 }), 100);
  assert.equal(effectiveSecs({ total_playtime_secs: 30, account_playtime_secs: 500 }), 500);
  assert.equal(effectiveSecs({}), 0);
  assert.equal(effectiveSecs({ total_playtime_secs: null, account_playtime_secs: "12" }), 12);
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
