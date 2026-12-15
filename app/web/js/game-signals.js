// THE one definition of "have I played this?", "for how long?" and "when
// last?" — local orbit tracking, account-synced history (Steam etc.) and
// imported hours (GOG Galaxy) TOGETHER. Pure & dependency-free (Node-tested:
// game-signals.test.mjs).
//
// Why one module: per-view copies of these three lines drifted account-blind
// four separate times (smart collections, collection suggestions, the home
// recommender, the hours: search filter) — a game with 100 h synced from
// Steam kept being offered as "never played". test_js_hygiene.py now fences
// off the raw field so every reader comes through here.

// THE seconds a game has been played — the mirror of
// games_repo.effective_playtime, and both are run over ONE case table
// (tests/js/fixtures/playtime-cases.json), so the two cannot drift.
// The SUM of every launcher: what orbit timed, the hours the user typed, the
// game's own store, and every
// other launcher an import reports (GOG Galaxy's Xbox / Epic hours). One
// launcher read twice — Steam's account number and Galaxy's reading of Steam —
// is one clock, so the store counts once, the larger reading. `playtime_pick`
// is the user's per-game choice of ONE source (the game page); a pick whose source
// the game no longer has falls back to the sum.
const present = (v) => v !== null && v !== undefined;
const secs = (v) => Number(v) || 0;
const PICKED = { account: "account_playtime_secs", manual: "manual_playtime_secs" };
export function effectiveSecs(g) {
  const pick = g.playtime_pick;
  if (pick === "orbit") return secs(g.total_playtime_secs);
  if (pick) {
    const v = g[PICKED[pick] ?? "picked_import_secs"];
    if (present(v)) return secs(v);
  }
  return secs(g.total_playtime_secs) + secs(g.manual_playtime_secs)
    + Math.max(secs(g.account_playtime_secs), secs(g.store_import_secs))
    + secs(g.imported_playtime_secs);
}

/** The "Counts everywhere" choice (gp-hours): null when there is nothing to
 *  choose — one source and no pick made — else the options, "All added up"
 *  (value "") first. `secs` is each option's own number. Desktop and couch
 *  both build it here (views/game.js hoursPick). */
export function hoursPickOptions(g) {
  const pick = g.playtime_pick || "";
  const local = Number(g.total_playtime_secs) || 0;
  const typed = Number(g.manual_playtime_secs) || 0;
  const options = [];
  if (local > 0 || pick === "orbit") options.push({ value: "orbit", secs: local });
  if (typed > 0 || pick === "manual") options.push({ value: "manual", secs: typed });
  if (g.account_playtime_secs != null)
    options.push({ value: "account", secs: g.account_playtime_secs });
  for (const s of g.playtime_sources || []) options.push({ value: s.source, secs: s.secs });
  if (options.length < 2 && !pick) return null;
  return [{ value: "", secs: effectiveSecs({ ...g, playtime_pick: null }) }, ...options];
}

// The one raw field the 'Add hours' prompt writes (the desktop and couch both use it).
export const TYPED_HOURS_FIELD = "manual_playtime_secs";

// How long the game's OWN store has clocked it — a different question from
// "how long have I played it" (effectiveSecs), asked by Steam's refund rule
// ("under two hours on Steam"). Steam's own number, Galaxy's reading of Steam,
// or what orbit timed (orbit starts a store game through its store, so those
// minutes are on the store's clock too, and fresher than the last sync):
// the largest of the three, never their sum and never another launcher's.
export function ownStoreSecs(g) {
  return Math.max(secs(g.total_playtime_secs), secs(g.account_playtime_secs),
                  secs(g.store_import_secs));
}

// Any real history at all, local, synced OR imported — so a game you only
// ever played on Steam (or on Xbox, through GOG Galaxy) is never called
// "unplayed". Asked of EVERY source: picking orbit's 0 h as the number that
// counts does not make a game played on Xbox a stranger.
export function playedAny(g) {
  return Boolean(effectiveSecs({ ...g, playtime_pick: null }) || lastPlayedMax(g));
}

// The newest last-played date of orbit's, the account's and any import's
// (ISO strings compare by time), or null when there is no history anywhere —
// the mirror of games_repo.effective_last_played. The hours pick does not
// choose this: the newest date is the newest wherever it was played.
export function lastPlayedMax(g) {
  let best = null;
  for (const d of [g.last_played_at, g.account_last_played_at,
                   g.imported_last_played_at]) {
    if (d && (!best || d > best)) best = d;
  }
  return best;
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
