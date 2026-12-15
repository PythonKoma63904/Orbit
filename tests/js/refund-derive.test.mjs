// Unit tests for app/web/js/refund-derive.js — the "Still refundable on Steam"
// line on a new game's page. Run: `node tests/js/refund-derive.test.mjs`
// or via pytest (test_refund_derive_js.py).
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const { refundWindow, refundPage } = await import(pathToFileURL(
  join(here, "../../app/web/js/refund-derive.js")).href);

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const H = 3600 * 1000, D = 24 * H;
const NOW = Date.parse("2026-12-06T15:00:00Z");
const ago = (ms) => new Date(NOW - ms).toISOString();
// HOOD, a worked example: arrived two days ago, 1 h 3 min played
const hood = { provider: "steam", owned: 1, first_seen_at: ago(2 * D),
               account_playtime_secs: 3780 };

t("HOOD: about 12 days and 57 min of play left, quiet", () => {
  const r = refundWindow(hood, NOW);
  assert.equal(r.left, "about 12 days and 57 min of play left");
  assert.equal(r.amber, false);
});

t("the days are counted from first_seen_at, and say 'about'", () => {
  assert.match(refundWindow({ ...hood, first_seen_at: ago(0) }, NOW).left, /^about 14 days/);
  assert.match(refundWindow({ ...hood, first_seen_at: ago(12.5 * D) }, NOW).left, /^about a day/);
  assert.match(refundWindow({ ...hood, first_seen_at: ago(13.5 * D) }, NOW).left, /^about 12 hours/);
  assert.match(refundWindow({ ...hood, first_seen_at: ago(14 * D - 30 * 60 * 1000) }, NOW).left,
               /^under an hour/);
});

t("amber in the last 15 minutes of play", () => {
  assert.equal(refundWindow({ ...hood, account_playtime_secs: 7200 - 16 * 60 }, NOW).amber, false);
  const r = refundWindow({ ...hood, account_playtime_secs: 7200 - 15 * 60 }, NOW);
  assert.equal(r.amber, true);
  assert.match(r.left, /15 min of play left$/);
});

t("amber in the last day", () => {
  assert.equal(refundWindow({ ...hood, first_seen_at: ago(12.9 * D) }, NOW).amber, false);
  assert.equal(refundWindow({ ...hood, first_seen_at: ago(13.1 * D) }, NOW).amber, true);
});

t("gone once either side of the window has closed", () => {
  assert.equal(refundWindow({ ...hood, account_playtime_secs: 7200 }, NOW), null);
  assert.equal(refundWindow({ ...hood, first_seen_at: ago(14 * D) }, NOW), null);
  assert.equal(refundWindow({ ...hood, first_seen_at: ago(40 * D) }, NOW), null);
});

t("play counts local and Steam's own number, the larger — Steam's clock, not the sum", () => {
  // orbit timed 1 h 3 min through Steam and Steam's last sync said 10 min:
  // the same minutes on one clock. A game's hours ADD them; Steam's
  // refund rule never does (game-signals.js ownStoreSecs).
  const r = refundWindow({ ...hood, account_playtime_secs: 600,
                           total_playtime_secs: 3780 }, NOW);
  assert.match(r.left, /57 min of play left$/);
  const g = refundWindow({ ...hood, account_playtime_secs: 3780,
                           store_import_secs: 3000 }, NOW);
  assert.match(g.left, /57 min of play left$/);
});

t("hours the user typed or played on another launcher never use up Steam's refund time", () => {
  const r = refundWindow({ ...hood, manual_playtime_secs: 36000,
                           imported_playtime_secs: 36000 }, NOW);
  assert.match(r.left, /57 min of play left$/);
});

t("never for a game owned before orbit knew the library, another store, or a game the user doesn't own", () => {
  assert.equal(refundWindow({ ...hood, first_seen_at: null }, NOW), null);
  assert.equal(refundWindow({ ...hood, provider: "epic" }, NOW), null);
  assert.equal(refundWindow({ ...hood, owned: 0 }, NOW), null);
  assert.equal(refundWindow({ ...hood, first_seen_at: "not a date" }, NOW), null);
  assert.equal(refundWindow(null, NOW), null);
});

t("the refund page is Steam's help page for that game", () => {
  assert.equal(refundPage("1748306"),
               "https://help.steampowered.com/en/wizard/HelpWithGame/?appid=1748306");
});

if (failed) { console.error(`${failed} failed`); process.exit(1); }
console.log("all refund-derive tests passed");
