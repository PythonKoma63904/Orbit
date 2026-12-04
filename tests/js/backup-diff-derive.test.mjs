// Unit tests for app/web/js/backup-diff-derive.js — the one line the Backup
// screen shows. Run directly: `node tests/js/backup-diff-derive.test.mjs`, or
// via pytest (test_backup_diff_derive_js.py).
//
// The interesting cases are all the MISSING ones: a backup taken before orbit
// recorded counts, a folder with nothing in it, a manifest that could not be
// read. Each has a different honest answer, and "nothing has changed" is only
// one of them.
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const { backupDiffLine, restoreDoneLine } = await import(pathToFileURL(
  join(here, "../../app/web/js/backup-diff-derive.js")).href);

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const WHEN = "2026-08-01T10:00:00+00:00";
const full = (over = {}) => ({
  backup: { created_at: WHEN, games: 106, collections: 2, settings: "aaaa",
            ...(over.backup || {}) },
  now: { games: 120, collections: 3, settings: "aaaa", ...(over.now || {}) },
  added_since: over.added_since === undefined ? 14 : over.added_since,
});

t("no backup at all says so, and never says 'nothing changed'", () => {
  const line = backupDiffLine({ backup: null, now: { games: 120 }, added_since: null });
  assert.match(line, /No backup yet/);
  assert.doesNotMatch(line, /nothing has changed/i);
  assert.equal(backupDiffLine(null), line);       // no status at all: same answer
});

t("the headline case: new games, a new collection, settings changed", () => {
  const line = backupDiffLine(full({ now: { games: 120, collections: 3, settings: "bbbb" } }));
  assert.match(line, /Since your last backup \(1 Aug 2026\)/);
  assert.match(line, /14 new games/);
  assert.match(line, /1 new collection\b/);
  assert.match(line, /settings changed/);
});

t("nothing moved reads as nothing moved", () => {
  const line = backupDiffLine(full({ now: { games: 106, collections: 2, settings: "aaaa" },
                                     added_since: 0 }));
  assert.match(line, /^Nothing has changed since your last backup \(1 Aug 2026\)\.$/);
});

t("one of a thing is singular", () => {
  const line = backupDiffLine(full({ added_since: 1,
    now: { games: 107, collections: 2, settings: "aaaa" } }));
  assert.match(line, /1 new game[,.]/);
  assert.doesNotMatch(line, /1 new games/);
});

t("games removed since the backup are reported, not hidden", () => {
  // 106 in the zip, 14 added since, 110 now -> 10 are gone
  const line = backupDiffLine(full({ now: { games: 110, collections: 2, settings: "aaaa" } }));
  assert.match(line, /14 new games/);
  assert.match(line, /10 games gone/);
});

t("a collection deleted counts too", () => {
  const line = backupDiffLine(full({ added_since: 0,
    now: { games: 106, collections: 0, settings: "aaaa" } }));
  assert.match(line, /2 collections gone/);
});

t("a backup that recorded no counts admits it instead of guessing", () => {
  const line = backupDiffLine({
    backup: { created_at: WHEN, games: null, collections: null, settings: null },
    now: { games: 120, collections: 3, settings: "aaaa" },
    added_since: null,
  });
  assert.match(line, /1 Aug 2026/);
  assert.match(line, /doesn't record what was in it/);
  assert.doesNotMatch(line, /Nothing has changed/);
});

t("…but a date is enough to count the new games", () => {
  const line = backupDiffLine({
    backup: { created_at: WHEN, games: null, collections: null, settings: null },
    now: { games: 120, collections: 3, settings: "aaaa" },
    added_since: 14,
  });
  assert.match(line, /14 new games/);
  assert.doesNotMatch(line, /doesn't record/);
});

t("an unreadable manifest still names the backup, and claims nothing", () => {
  const line = backupDiffLine({
    backup: { created_at: null, games: null, collections: null, settings: null },
    now: { games: 120, collections: 3, settings: "aaaa" },
    added_since: null,
  });
  assert.match(line, /can't say what has changed/);
  assert.doesNotMatch(line, /Nothing has changed/);
});

t("a settings hash the backup didn't record is not 'settings changed'", () => {
  const line = backupDiffLine(full({ added_since: 0,
    backup: { settings: null },
    now: { games: 106, collections: 2, settings: "bbbb" } }));
  assert.doesNotMatch(line, /settings changed/);
});

// --- restoreDoneLine: what a finished restore says ------------------------
// The page reloads straight after, so this sentence is the only account the
// user gets of what came back — and of what deliberately did not.
const done = (over = {}) => ({ games: 120, settings_restored: true,
  restart_needed: false, save_snapshots: 0, save_snapshots_failed: 0, ...over });

t("a full restore names the games, the art and the settings", () => {
  assert.equal(restoreDoneLine(done(), true),
    "Restored 120 games with their artwork and your settings.");
});

t("one game is one game", () => {
  assert.equal(restoreDoneLine(done({ games: 1 }), true),
    "Restored 1 game with its artwork and your settings.");
});

t("settings the user chose to keep are said to have stayed", () => {
  const line = restoreDoneLine(done({ settings_restored: false }), false);
  assert.match(line, /^Restored 120 games with their artwork\./);
  assert.match(line, /Your settings stayed as they were\./);
});

t("settings the user asked for but the backup didn't have are not claimed", () => {
  const line = restoreDoneLine(done({ settings_restored: false }), true);
  assert.doesNotMatch(line, /and your settings/);
  assert.match(line, /had no settings in it/);
});

t("snapshots that came back, and ones that could not, are both said", () => {
  const line = restoreDoneLine(done({ save_snapshots: 12,
                                      save_snapshots_failed: 1 }), true);
  assert.match(line, /12 save-game snapshots came back too\./);
  assert.match(line, /1 save-game snapshot couldn't be put back/);
  assert.doesNotMatch(restoreDoneLine(done(), true), /snapshot/);
});

t("restored hotkeys need one restart, and it says so", () => {
  assert.match(restoreDoneLine(done({ restart_needed: true }), true),
    /Restart orbit once so the restored hotkeys work\.$/);
  assert.doesNotMatch(restoreDoneLine(done(), true), /Restart/);
});

console.log(failed ? `\n${failed} FAILED` : "\nall passed");
process.exit(failed ? 1 : 0);
