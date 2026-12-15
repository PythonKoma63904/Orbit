// Unit tests for app/web/js/resume-derive.js ("Where you left off" — pure).
// `node tests/js/resume-derive.test.mjs`, or via pytest (test_resume_js.py).
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
// Loaded by FILE URL, not as a data: URL like the other pure modules — this one
// imports game-signals.js (the single source for playtime / last-played, which
// tests/test_js_hygiene.py insists on), and a relative import cannot resolve
// from a data: URL. Same isolation, one fewer trick.
const mod = pathToFileURL(join(here, "../../app/web/js/resume-derive.js")).href;
const { AWAY_DAYS, MIN_SECONDS, daysBetween, playSeconds, resumeCandidate,
        agoPhrase } = await import(mod);

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const NOW = new Date("2026-08-24T12:00:00Z");
const ago = (days) =>
  new Date(NOW.getTime() - days * 86400000).toISOString();
const G = (over = {}) => ({
  id: 1, title: "Satisfactory", hidden: 0, completion_status: "unset",
  total_playtime_secs: 80 * 3600, last_played_at: ago(120), ...over,
});

t("offers the game you were in the middle of", () => {
  const r = resumeCandidate([G()], NOW);
  assert.equal(r.game.title, "Satisfactory");
  assert.equal(r.daysAgo, 120);
});

t("says nothing while you are still playing", () => {
  // the gate is on the LAST thing you played — 2 days ago is not "away"
  assert.equal(resumeCandidate([G({ last_played_at: ago(2) })], NOW), null);
  assert.equal(resumeCandidate([G({ last_played_at: ago(AWAY_DAYS - 1) })], NOW), null);
  assert.ok(resumeCandidate([G({ last_played_at: ago(AWAY_DAYS + 1) })], NOW));
});

t("A RECENT game silences it even when an older one qualifies", () => {
  // this is the whole design: it answers "where was I", not "what should I
  // play". Playing anything last week means you have not lost the thread.
  const games = [G({ id: 1, last_played_at: ago(200) }),
                 G({ id: 2, title: "Balatro", last_played_at: ago(3) })];
  assert.equal(resumeCandidate(games, NOW), null);
});

t("picks the LAST played, not the most played", () => {
  const games = [
    G({ id: 1, title: "Terraria", total_playtime_secs: 600 * 3600,
        last_played_at: ago(300) }),
    G({ id: 2, title: "Mudfrog", total_playtime_secs: 50 * 3600,
        last_played_at: ago(60) }),
  ];
  const r = resumeCandidate(games, NOW);
  assert.equal(r.game.title, "Mudfrog",
    "choosing the most-played would make this a recommendation, and orbit "
    + "already has two of those");
});

t("a game you barely touched is not somewhere you left off", () => {
  assert.equal(resumeCandidate([G({ total_playtime_secs: 10 * 60 })], NOW), null);
  assert.ok(resumeCandidate([G({ total_playtime_secs: MIN_SECONDS + 1 })], NOW));
});

t("account playtime counts — a synced game never launched here", () => {
  const r = resumeCandidate([G({ total_playtime_secs: 0,
                                 account_playtime_secs: 90 * 3600 })], NOW);
  assert.ok(r);
  assert.equal(r.seconds, 90 * 3600);
});

t("a game you finished is not a loose thread", () => {
  for (const s of ["beaten", "completed", "abandoned"]) {
    assert.equal(resumeCandidate([G({ completion_status: s })], NOW), null, s);
  }
  assert.ok(resumeCandidate([G({ completion_status: "playing" })], NOW));
});

t("never-played and hidden games are invisible to it", () => {
  assert.equal(resumeCandidate([G({ last_played_at: null })], NOW), null);
  assert.equal(resumeCandidate([G({ hidden: 1 })], NOW), null);
  assert.equal(resumeCandidate([], NOW), null);
  assert.equal(resumeCandidate(null, NOW), null);
});

t("a future date (clock skew) is ignored, not treated as 'now'", () => {
  const games = [G({ id: 1, last_played_at: ago(-5) }),
                 G({ id: 2, title: "Mudfrog", last_played_at: ago(90) })];
  const r = resumeCandidate(games, NOW);
  assert.equal(r.game.title, "Mudfrog");
});

t("daysBetween tolerates junk without throwing", () => {
  assert.equal(daysBetween(null, NOW), null);
  assert.equal(daysBetween("not a date", NOW), null);
  assert.equal(Math.round(daysBetween(ago(7), NOW)), 7);
});

t("playSeconds adds local and account (the one definition, effectiveSecs)", () => {
  assert.equal(playSeconds({ total_playtime_secs: 10, account_playtime_secs: 99 }), 109);
  assert.equal(playSeconds({ total_playtime_secs: 99, account_playtime_secs: 10 }), 109);
  assert.equal(playSeconds({}), 0);
  assert.equal(playSeconds(null), 0);
});

t("agoPhrase reads like a person wrote it", () => {
  assert.equal(agoPhrase(16), "2 weeks ago");
  assert.equal(agoPhrase(31), "a month ago");
  assert.equal(agoPhrase(120), "4 months ago");
  assert.equal(agoPhrase(400), "a year ago");
  assert.equal(agoPhrase(800), "2 years ago");
  assert.equal(agoPhrase(20), "2 weeks ago");
});

t("the thresholds are tunable — a matter of taste, not a constant in a view", () => {
  const g = [G({ last_played_at: ago(5) })];
  assert.equal(resumeCandidate(g, NOW), null);
  assert.ok(resumeCandidate(g, NOW, { awayDays: 3 }));
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall resume-derive tests passed");
