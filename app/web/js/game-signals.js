// THE one definition of "have I played this?", "for how long?" and "when
// last?" — local orbit tracking and account-synced history (Steam etc.)
// TOGETHER. Pure & dependency-free (Node-tested: game-signals.test.mjs).
//
// Why one module: per-view copies of these three lines drifted account-blind
// four separate times (smart collections, collection suggestions, the home
// recommender, the hours: search filter) — a game with 100 h synced from
// Steam kept being offered as "never played". test_js_hygiene.py now fences
// off the raw field so every reader comes through here.

// Effective seconds played: the LARGER of locally-tracked vs synced-from-
// account time. The account total already includes orbit's own sessions, so
// MAX (never sum) avoids double-counting — mirrors games_repo.effective_playtime.
export function effectiveSecs(g) {
  return Math.max(Number(g.total_playtime_secs) || 0,
                  Number(g.account_playtime_secs) || 0);
}

// Any real history at all, local OR synced — so a game you only ever played
// on Steam is never called "unplayed".
export function playedAny(g) {
  return Boolean(effectiveSecs(g)
    || g.last_played_at || g.account_last_played_at);
}

// The newer of the two last-played dates (ISO strings compare by time), or
// null when there is no history on either side.
export function lastPlayedMax(g) {
  const a = g.last_played_at, b = g.account_last_played_at;
  return (a && b) ? (a > b ? a : b) : (a || b || null);
}

// "I FINISHED this one" — `beaten` or `completed`, and deliberately not
// `abandoned`, which is also over but is not an achievement. The Backlog has
// had exactly this set since the organization wave (its `pileCounts` ribbon)
// while `isFinished` there means the wider "done with it" used to leave the
// pile; two neighbouring names for two different questions is how a set like
// this ends up copied with one member's worth of drift. One definition, here,
// beside the other per-game signal reads.
const FINISHED = new Set(["beaten", "completed"]);
export function finishedGame(g) {
  return FINISHED.has(g && g.completion_status);
}
