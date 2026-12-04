// The Home shelf order, declarative (the agreed spec). No DOM — Node-tested
// (home-order.test.mjs). renderHome builds each shelf into a key→element map and
// appends them in this single order, so the layout reads top-to-bottom here and a
// future reorder is one line, not a tangle of insertBefore() calls.
//
// The requirement: your own Collections lead the shelves (under the hero), then
// your library, with Favourites at the 5th row and the Steam sale just under it:
//   1 hero · 2 Collections · 3 Jump back in · 4 You haven't touched these yet ·
//   5 Favourites · 6 Free to grab · 7 On sale now · Steam · then the rest.
export const HOME_ROW_ORDER = [
  "collections",      // Collections           (row 2 — leads the shelves)
  "continue_playing", // Jump back in          (row 3)
  "untouched",        // You haven't touched these yet (row 4)
  "favorites",        // Favourites            (row 5)
  "free",             // Free to grab          (row 6 — highlighted, above the sale)
  "deals",            // On sale now · Steam   (row 7 — just under Free to grab)
  "wishlist_drops",   // Price drops — from your wishlist (only when a drop exists)
  "coming_up",        // Coming up — wishlist + studio release dates (wave 4; hidden when empty)
  "coming",           // Coming soon · for you (taste-ranked teaser)
  "backlog",          // Make a dent — from your pile (Backlog teaser, Batch B)
  "top_rated",        // Top rated in your library
  "updated",          // Freshly updated
  "added",            // Recently added
  "recommended",      // Because you like …
];

// orderRows(present, custom): the subset of HOME_ROW_ORDER whose key is
// present, in the canonical order — absent rows (toggled off / empty / no
// deals) drop out and the rest close up. `present` may be a Set, an array of
// keys, or an object map (key → element/flag); a falsy value in a map counts
// as absent. `custom` (wave 8, Settings → Home drag order) reorders: its
// known keys lead, anything it doesn't mention follows canonically — so a
// new shelf added later never vanishes from a saved order.
// The shelves that are DISCOVERY feeds — different angles on the same pool, so
// the same game legitimately qualifies for several. Measured on a real
// Home (round 7): "Make a dent — from your pile" held 12 games and all 12 were
// also in "Top rated in your library" right below it; "You haven't touched
// these yet" shared 9 with "Recently added".
//
// NOT in here on purpose: "Jump back in" and "Favorites" are identity shelves —
// their whole point is showing those exact games — and the store rows
// (free/deals/coming/wishlist_drops) aren't library games at all.
export const DEDUPE_SHELVES = [
  "untouched", "backlog", "top_rated", "updated", "added", "recommended",
];

/**
 * Thin the discovery shelves so no game appears twice on Home.
 * `shelves` is [{key, list}] IN DISPLAY ORDER; returns the same shape.
 * A shelf left with fewer than `min` games is dropped rather than shown as a
 * lonely stub — and a dropped shelf releases its claim, so the rows below it
 * aren't thinned by a row that never rendered.
 */
export function dedupeShelves(shelves, { min = 3 } = {}) {
  const seen = new Set();
  const out = [];
  for (const shelf of shelves || []) {
    const list = shelf?.list || [];
    if (!DEDUPE_SHELVES.includes(shelf?.key)) {
      // identity shelf: never thinned, but it still claims its games so the
      // discovery rows underneath don't repeat them
      for (const g of list) seen.add(g.id);
      out.push(shelf);
      continue;
    }
    const kept = list.filter((g) => !seen.has(g.id));
    if (kept.length < min) continue;           // too little left — drop the row
    for (const g of kept) seen.add(g.id);
    out.push({ ...shelf, list: kept });
  }
  return out;
}

export function orderRows(present, custom = null) {
  const has = present instanceof Set ? (k) => present.has(k)
    : Array.isArray(present) ? (k) => present.includes(k)
    : (k) => Boolean(present && present[k]);
  let order = HOME_ROW_ORDER;
  if (Array.isArray(custom) && custom.length) {
    const known = custom.filter((k) => HOME_ROW_ORDER.includes(k));
    order = [...known, ...HOME_ROW_ORDER.filter((k) => !known.includes(k))];
  }
  return order.filter(has);
}
