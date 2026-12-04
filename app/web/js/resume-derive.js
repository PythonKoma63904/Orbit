// "Where you left off" — pure, Node-tested (tests/js/resume-derive.test.mjs).
//
// Playtime and last-played come from `game-signals.js`, the ONE place that
// answers "has this been played?". Re-deriving them here is how a game played
// only on Steam quietly stops counting — this module tried it and
// tests/test_js_hygiene.py rejected it, which is exactly what that guard is
// for (four playtime formatters is a defect this codebase has paid for).
//
// The problem it solves: you come back after months to a few hundred
// games and orbit tells you nothing about the one you were actually in the
// middle of. It knows — last played, hours in, your own journal note — and
// says none of it.
//
// ONE game, never a shelf. A row of twelve is the Backlog, which already
// exists; the whole value here is that it answers a single question you would
// otherwise have to reconstruct from memory.

import { effectiveSecs, lastPlayedMax } from "./game-signals.js";

// How long since you last played it before orbit assumes you have lost the
// thread. Below this it is just "the game you are playing", and saying "you
// played this 2 days ago" is noise.
export const AWAY_DAYS = 14;

// Under this it was a look, not a session — telling you where you left off in
// something you played for twenty minutes is worse than saying nothing.
export const MIN_SECONDS = 45 * 60;

// A game you have told orbit you are finished with is not somewhere you "left
// off", however long ago it was.
const DONE = ["beaten", "completed", "abandoned"];

export function daysBetween(thenIso, now) {
  if (!thenIso) return null;
  const then = Date.parse(thenIso);
  if (!Number.isFinite(then)) return null;
  const ms = (now instanceof Date ? now.getTime() : Number(now)) - then;
  return ms / 86400000;
}

/** Effective playtime — game-signals.js owns the local-vs-account rule. */
export function playSeconds(g) {
  return g ? (effectiveSecs(g) || 0) : 0;
}

/**
 * The one game to offer, or null.
 *
 * Deliberately the LAST GAME PLAYED rather than "the best candidate": this is
 * about picking up a thread, and the thread is whatever you were doing last.
 * Choosing the most-played or the closest-to-finished would quietly turn it
 * into a recommendation, and orbit already has two of those.
 *
 * @param games  the library
 * @param now    Date (injected — a derive that reads the clock cannot be tested)
 * @param opts   {awayDays, minSeconds} for the checklist to tune
 */
export function resumeCandidate(games, now = new Date(), opts = {}) {
  const awayDays = opts.awayDays ?? AWAY_DAYS;
  const minSeconds = opts.minSeconds ?? MIN_SECONDS;
  let best = null;
  let bestAgo = Infinity;
  for (const g of games || []) {
    if (!g || g.hidden) continue;
    const ago = daysBetween(lastPlayedMax(g), now);
    if (ago === null || ago < 0) continue;      // never played, or a clock skew
    if (ago < bestAgo) { best = g; bestAgo = ago; }
  }
  if (!best) return null;
  // the gate is on the LAST thing you played: if that was recent you are not away
  if (bestAgo < awayDays) return null;
  if (playSeconds(best) < minSeconds) return null;
  if (DONE.includes(best.completion_status)) return null;
  return { game: best, daysAgo: Math.floor(bestAgo),
           seconds: playSeconds(best) };
}

/** "4 months ago" / "3 weeks ago" / "16 days ago" — one phrase, no clauses. */
export function agoPhrase(days) {
  const d = Math.floor(Number(days) || 0);
  if (d >= 365) {
    const y = Math.floor(d / 365);
    return y === 1 ? "a year ago" : `${y} years ago`;
  }
  if (d >= 60) return `${Math.floor(d / 30)} months ago`;
  if (d >= 30) return "a month ago";
  if (d >= 14) return `${Math.floor(d / 7)} weeks ago`;
  return `${d} days ago`;
}
