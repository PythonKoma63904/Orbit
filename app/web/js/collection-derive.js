// Pure, Node-testable data layer for the collection page (mirrors stats-derive.js
// / recommend.js). Decides the adaptive layout from the member count and derives
// the hero genres, the lead game, and "more like this" picks from the already-
// loaded library. No DOM, no network.
import { effectiveSecs as effSecs, playedAny, lastPlayedMax } from "./game-signals.js";

function genreList(g) {
  try { return JSON.parse(g.genres || "[]"); } catch { return []; }
}

// Effective hours played: max(local, account), never summed (no double count).
export function effHours(g) {
  return Math.round(effSecs(g) / 3600);
}

// Which layout to render for a collection of `count` owned games.
//   0     -> empty (a hand-made collection you just created: say so, and show
//                   the Add games button — V10)
//   1     -> solo  (one full-width cinematic feature)
//   2..4  -> few   (big feature cards sharing the row)
//   5..9  -> some  (lead feature + cover grid)
//   else  -> many  (cover grid)
export function collectionLayout(count) {
  if (!count) return "empty";
  if (count === 1) return "solo";
  if (count >= 2 && count <= 4) return "few";
  if (count >= 5 && count <= 9) return "some";
  return "many";
}

// Grid columns for the big-feature tiers: 1->1, 2->2, 3->3, 4->2 (wraps to 2x2).
export function featureColumns(count) {
  if (count >= 4) return 2;
  return Math.max(1, count);
}

// The collection's dominant genres (most frequent across members), up to `max`.
export function collectionGenres(owned, max = 3) {
  const counts = new Map();
  for (const g of owned) {
    for (const raw of genreList(g)) {
      const k = String(raw);
      counts.set(k, (counts.get(k) || 0) + 1);
    }
  }
  return [...counts.entries()]
    .sort((a, b) => b[1] - a[1])
    .slice(0, max)
    .map(([g]) => g);
}

// The headline game for the `some` tier: most effective hours, ties by rating.
export function leadGame(owned) {
  return [...owned].sort((a, b) =>
    effSecs(b) - effSecs(a) || (b.rating ?? 0) - (a.rating ?? 0))[0] || null;
}

// One ordered "series checklist": owned games + the missing rest of the series
// merged and release-sorted, each cell { year, owned, game }. Owned years come
// from release_date, missing from IGDB's `year`. Pure — the view renders cells.
export function seriesWall(owned, missing) {
  const yearOf = (g) => {
    const t = g.release_date ? Date.parse(g.release_date) : NaN;
    return Number.isNaN(t) ? null : new Date(t).getUTCFullYear();
  };
  const cells = [
    ...owned.map((g) => ({ year: yearOf(g), owned: true, game: g })),
    ...missing.map((m) => ({ year: m.year ?? null, owned: false, game: m })),
  ];
  cells.sort((a, b) => (a.year ?? 9999) - (b.year ?? 9999));
  return cells;
}

// ---- Each collection remembers its own order (idea-per-collection-sort) ----
//
// The chosen key is stored per collection in the database (`user_collections.
// sort`, migration 0027), so this list is half of a vocabulary the server also
// holds (`collections_repo.COLLECTION_SORTS`); tests/test_collection_sort.py
// fails if the two drift apart.
//
// Same labels as the library's own sort menu, minus "Recently added": the join
// table records no date, and `added_at` is when orbit imported the game, so
// that option would sort by nothing the user recognises.
export const COLLECTION_SORTS = [
  ["title", "Title"],
  ["last_played", "Last played"],
  ["playtime", "Playtime"],
  ["release", "Release date"],
  ["my_rating", "My rating"],
];

// Every comparator ends in the title so two equal rows never swap between
// renders, and the play signals are read through game-signals (a game with 300
// account hours and none local must not sort as "never played").
const byTitle = (a, b) =>
  String(a.sort_as || a.sort_title || a.title || "")
    .localeCompare(String(b.sort_as || b.sort_title || b.title || ""), "en",
                   { sensitivity: "base" });

const newestFirst = (x, y) => String(y ?? "").localeCompare(String(x ?? ""));

const COLLECTION_BY = {
  title: byTitle,
  last_played: (a, b) => newestFirst(lastPlayedMax(a), lastPlayedMax(b))
    || byTitle(a, b),
  playtime: (a, b) => effSecs(b) - effSecs(a) || byTitle(a, b),
  release: (a, b) => newestFirst(a.release_date, b.release_date) || byTitle(a, b),
  my_rating: (a, b) => (b.user_rating ?? 0) - (a.user_rating ?? 0) || byTitle(a, b),
};

/** A COPY of `list`, ordered. An unknown or empty key falls back to the
 *  default rather than throwing — a stored choice can outlive its option, and
 *  the column can hold anything a hand-edited database put there. */
export function sortCollectionGames(list, key) {
  return [...(list || [])].sort(COLLECTION_BY[key] || COLLECTION_BY.title);
}

// "More like this — from your library": owned, non-member, non-hidden games that
// share one of the collection's genres; unplayed first, then by genre overlap,
// then critic rating. Pure rediscovery of the user's own backlog (no network).
export function moreLikeThis(owned, allGames, limit = 12) {
  const memberIds = new Set(owned.map((g) => g.id));
  const genres = new Set(collectionGenres(owned, 5).map((s) => s.toLowerCase()));
  if (!genres.size) return [];
  const played = playedAny;   // incl. account-synced history (game-signals)
  return allGames
    .filter((g) => !memberIds.has(g.id) && !g.hidden)
    .map((g) => ({ g, n: genreList(g).filter((x) => genres.has(String(x).toLowerCase())).length }))
    .filter((x) => x.n > 0)
    .sort((a, b) =>
      (played(a.g) - played(b.g))            // unplayed (0) before played (1)
      || b.n - a.n                           // more genre overlap first
      || (b.g.rating ?? 0) - (a.g.rating ?? 0))
    .slice(0, limit)
    .map((x) => x.g);
}
