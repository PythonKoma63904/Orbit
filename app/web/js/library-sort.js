// How the Library orders games — ONE definition for the desktop wall/list
// (views/library.js imports SORTS from here) and couch's wall tools sheet
// (lib-sort). Pure: no DOM, no api. Node suite: tests/js/library-sort.test.mjs.
import { effectiveSecs, lastPlayedMax } from "./game-signals.js";

// Every string a sort compares goes through `str`: one row with a null
// `added_at` (or no sort title) threw inside Array.sort and blanked the wall.
export const str = (v) => String(v ?? "");
export const titleKey = (g) => str(g.sort_as || g.sort_title || g.title);

// Each comparator is the key's natural direction (dir 1); the desktop flips it
// with its own sortDir.
export const SORTS = {
  title: (a, b) => titleKey(a).localeCompare(titleKey(b)),
  // playtime/last-played include account-synced history (game-signals) — a
  // Steam-only 300 h game must not sort as "never played".
  last_played: (a, b) => str(lastPlayedMax(b)).localeCompare(str(lastPlayedMax(a))),
  playtime: (a, b) => effectiveSecs(b) - effectiveSecs(a),
  release: (a, b) => str(b.release_date).localeCompare(str(a.release_date)),
  added: (a, b) => str(b.added_at).localeCompare(str(a.added_at)),
  my_rating: (a, b) => (b.user_rating ?? 0) - (a.user_rating ?? 0),
  provider: (a, b) => str(a.provider).localeCompare(str(b.provider))
    || titleKey(a).localeCompare(titleKey(b)),
};

// The desktop's own words for each key: the "Sort by" select, and the list
// view's column header for the one key the select doesn't offer.
export const SORT_LABELS = {
  title: "Title",
  last_played: "Last played",
  playtime: "Playtime",
  release: "Release date",
  added: "Recently added",
  my_rating: "My rating",
  provider: "Provider",
};

/** A new array of `list` in `key` order (`dir` -1 reverses); an unknown key
 *  falls back to title so a stale saved sort can never blank a wall. */
export function sortGames(list, key, dir = 1) {
  const cmp = SORTS[key] || SORTS.title;
  return [...list].sort((a, b) => cmp(a, b) * dir);
}
