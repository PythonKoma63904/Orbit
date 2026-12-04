// "Because you played X" — a tiny local recommender. Pure & dependency-free
// (Node-testable like search.js / filters.js): from the games the user actually
// plays or rates highly, find their top genres, then surface UNPLAYED games they
// already own that share those genres. No network, no tracking — pure local
// rediscovery of your own backlog.

import { effectiveSecs, playedAny } from "./game-signals.js";

function genreList(g) {
  try { return JSON.parse(g.genres || "[]"); } catch { return []; }
}

// THE answer to "what is your favourite genre", app-wide: the genres you have
// spent the most HOURS in (account-synced hours count — a Steam-heavy history
// IS demonstrated taste, game-signals), then — after every genre with hours —
// the ones you only rated well (4★+) and never played. Unplayed, unrated games
// don't vote.
//
// One rule, because there were two: this used to count PLAYED GAMES per genre,
// while the Stats deck and the smart collections ranked by hours. On a real
// library that was Indie (most games) against Strategy (most hours): Home said
// "Because you like Indie" two clicks from a Stats slide calling Strategy the
// defining genre. stats-derive's `signatureGenre` and smart-collections'
// `buildContext` both read this now.
export function topGenres(games) {
  const by = new Map();
  for (const g of games) {
    const secs = effectiveSecs(g);
    const liked = (g.user_rating ?? 0) >= 4 ? 1 : 0;
    if (!secs && !liked) continue;
    for (const gen of genreList(g)) {
      const e = by.get(gen) || { secs: 0, liked: 0 };
      e.secs += secs;
      e.liked += liked;
      by.set(gen, e);
    }
  }
  // a stable sort: an exact tie keeps the order the genres were first met in
  return [...by.entries()]
    .sort(([, a], [, b]) => b.secs - a.secs || b.liked - a.liked)
    .map(([gen]) => gen);
}

// → { genre, list }: the user's #1 genre + unplayed, non-hidden games that
// share one of their top genres, ranked by genre overlap then critic score.
export function recommend(games, limit = 18) {
  const top = topGenres(games);
  if (!top.length) return { genre: null, list: [] };
  const liked = new Set(top.slice(0, 3));
  const scored = games
    .filter((g) => !playedAny(g) && !g.hidden)
    .map((g) => ({ g, n: genreList(g).filter((x) => liked.has(x)).length }))
    .filter((x) => x.n > 0)
    .sort((a, b) => b.n - a.n || (b.g.rating ?? 0) - (a.g.rating ?? 0));
  return { genre: top[0], list: scored.slice(0, limit).map((x) => x.g) };
}
