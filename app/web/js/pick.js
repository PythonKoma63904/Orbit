// "What should I play?" — a smart, EXPLAINABLE pick-for-me. Pure & Node-testable
// (like recommend.js / smart-collections.js): scores the games you could play
// right now and returns a ranked list WITH human reasons, optionally narrowed by
// how long you've got (minutes), a mood (a genre/theme term), installed-only, or
// controller-only. The UI (whattoplay.js) shows the top pick and offers "try
// another" (via `exclude`). No network, no tracking — local decision help over
// your own backlog. Distinct from the topbar dice, which is a blind random throw.
import { topGenres } from "./recommend.js";
import { playedAny } from "./game-signals.js";

function jsonList(g, field) {
  try { return JSON.parse(g[field] || "[]").map((x) => String(x)); } catch { return []; }
}
function genres(g) { return jsonList(g, "genres").map((x) => x.toLowerCase()); }
function moodTerms(g) {            // genres + themes + keywords, lowercased
  const out = [];
  for (const f of ["genres", "themes", "keywords"])
    for (const x of jsonList(g, f)) out.push(x.toLowerCase());
  return out;
}
function ratingScore(g) { return Math.max((g.user_rating ?? 0) * 20, g.rating ?? 0); }
// "Played" = any real history, local OR synced from the account — so a game you
// already sank Steam hours into never gets a false "never played, rediscover it".
const played = playedAny;
function hoursMain(g) { return g.hltb_main_secs ? g.hltb_main_secs / 3600 : null; }

/**
 * How long a game should be for the time you've got, in main-story hours.
 * Round 9: `minutes` used to add a small BONUS and nothing else, so the same
 * game won every preset — measured on a real library, all four time chips
 * returned the same game from an identical pool of 85. Worse, "An hour or two" (90)
 * matched neither of the two branches that existed, so it did nothing at all.
 * A band that actually excludes is what makes the chips mean something.
 */
export function timeBand(minutes) {
  if (minutes == null) return null;
  // Non-overlapping on purpose: bands that share a range hand the same game to
  // two different chips, which is the "all showed the same" that was reported.
  if (minutes <= 45) return { max: 3, label: "a quick session" };
  if (minutes <= 120) return { min: 3, max: 14, label: "an evening" };
  return { min: 14, label: "a long session" };
}

// Display-cased top library genres, for the mood chips.
export function moods(games, n = 6) { return topGenres(games).slice(0, n); }

/**
 * @param games  the library (non-hidden are considered)
 * @param opts   { minutes:number|null, mood:string|null, installedOnly:bool,
 *                 controllerOnly:bool, exclude:Set<id>|id[] }
 * @returns { topGenre, list:[{ g, score, reasons:[string] }] } sorted best-first
 */
export function pickForMe(games, opts = {}) {
  const { minutes = null, mood = null, installedOnly = false,
          controllerOnly = false, exclude } = opts;
  const excludeSet = exclude instanceof Set ? exclude : new Set(exclude || []);
  const ranked = topGenres(games);
  const topGenre = ranked[0] || null;
  const liked = new Set(ranked.slice(0, 3).map((s) => s.toLowerCase()));
  const moodLc = mood ? String(mood).toLowerCase() : null;

  const list = [];
  for (const g of games) {
    if (g.hidden) continue;
    if (excludeSet.has(g.id)) continue;
    if (installedOnly && !g.installed) continue;
    if (controllerOnly && g.controller_support !== "full") continue;
    if (moodLc && !moodTerms(g).includes(moodLc)) continue;

    let score = 0;
    const reasons = [];
    // "what do I play right now" rewards something you can actually launch now.
    if (g.installed) score += 25; else score -= 40;
    // backlog intent
    if (g.completion_status === "playing") { score += 40; reasons.push("You're partway through"); }
    else if (g.completion_status === "plan") { score += 26; reasons.push("On your backlog"); }
    // your demonstrated taste
    if (genres(g).some((x) => liked.has(x))) {
      score += 18;
      reasons.push(topGenre && genres(g).includes(topGenre.toLowerCase())
        ? `In your favorite genre (${topGenre})` : "In a genre you love");
    }
    // rediscover something you own but never started
    if (!played(g)) { score += 14; reasons.push("Never played — rediscover it"); }
    if (g.controller_support === "full") score += 6;
    if (moodLc) reasons.push(`Matches your ${mood} mood`);

    // Time fit. A game whose known length is outside the band is EXCLUDED —
    // that is what makes the chips change the answer. A game already in
    // progress is never excluded (you can always carry on with it), and a game
    // with no known length is kept but outranked by one that actually fits, so
    // the games with no HLTB data (over half of a real library) don't vanish.
    const h = hoursMain(g);
    const band = timeBand(minutes);
    if (band) {
      const inProgress = g.completion_status === "playing";
      if (h == null) {
        // no opinion — kept in the pool, but a game that demonstrably fits
        // should outrank it, or every chip returns the same unknown-length
        // favourite (which is exactly what was seen)
        score -= 12;
      } else if ((band.min != null && h < band.min)
                 || (band.max != null && h > band.max)) {
        // Out, even if you're partway through it. Asking for 30 minutes and
        // being handed the 25-hour game you're mid-way through is the "didnt
        // really fit" half of the bug report; the in-progress bonus below
        // used to override the band entirely and win every chip.
        continue;
      } else {
        score += 30;
        reasons.push(`About right for ${band.label} (~${Math.round(h)}h)`);
      }
      if (inProgress) { score += 14; reasons.push("Good to jump back into"); }
    }
    score += ratingScore(g) / 20;          // quality nudge (≤ +5)
    list.push({ g, score, reasons });
  }
  list.sort((a, b) => b.score - a.score || ratingScore(b.g) - ratingScore(a.g));
  return { topGenre, list };
}

/** "Not tonight" — the panel remembers a game you turned down and stops
 *  offering it for a while (r9d-pick). The store is a plain
 *  `{ gameId: expiresAtMs }` map that the view keeps in localStorage; this is
 *  the pure half, so it can be tested and so junk from an older build (or a
 *  hand-edited value) can never take the picker down with it.
 *  @returns {{kept: object, ids: Set<number>}} the map minus anything that has
 *  expired, and the ids to exclude right now. */
export function pruneSnoozed(store, nowMs) {
  const kept = {};
  const ids = new Set();
  if (!store || typeof store !== "object") return { kept, ids };
  for (const [id, until] of Object.entries(store)) {
    const n = Number(id), t = Number(until);
    if (!Number.isFinite(n) || !Number.isFinite(t) || t <= nowMs) continue;
    kept[id] = t;
    ids.add(n);
  }
  return { kept, ids };
}
