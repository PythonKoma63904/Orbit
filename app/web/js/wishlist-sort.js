// How the wishlist is ordered (requested in round 14).
//
// A derived value, so it lives in its own module with a Node test rather than
// inline in the view. Pure: takes the rows, returns a new array.
//
// Every comparator falls back to the title, so two rows that tie never swap
// between renders — the same rule the achievements wall follows.

const byTitle = (a, b) =>
  String(a.title || "").localeCompare(String(b.title || ""), "en",
                                      { sensitivity: "base" });

/** A missing number sorts LAST in every direction, never as 0.
 *  A game orbit has no price for is not "free", and a wishlist sorted
 *  cheapest-first that opens with every unpriced game is useless. */
const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
const cmpNum = (x, y, dir) => {
  if (x === null && y === null) return 0;
  if (x === null) return 1;
  if (y === null) return -1;
  return dir * (x - y);
};

// Direction rides in `dir`; the arguments are NEVER swapped to reverse a sort.
// Swapping them also swaps which side the "missing sorts last" rule applies
// to, which quietly floated undated games to the top of newest-first.
const cmpDate = (a, b, dir) => {
  const t = (v) => {
    const ms = v ? Date.parse(v) : NaN;
    return Number.isNaN(ms) ? null : ms;
  };
  return cmpNum(t(a), t(b), dir);
};

export const WISHLIST_SORTS = [
  ["added", "Recently added"],
  ["title", "Title"],
  ["price", "Price: low to high"],
  ["discount", "Biggest discount"],
  ["release", "Release date"],
  ["tier", "Must play first"],
];

const COMPARATORS = {
  title: byTitle,
  added: (a, b) => cmpDate(a.added_at, b.added_at, -1) || byTitle(a, b),
  price: (a, b) =>
    cmpNum(num(a.last_price_cents), num(b.last_price_cents), 1) || byTitle(a, b),
  discount: (a, b) =>
    cmpNum(num(a.last_price_cut), num(b.last_price_cut), -1) || byTitle(a, b),
  release: (a, b) => cmpDate(a.release_date, b.release_date, -1)
    || byTitle(a, b),
  // "someday" is the only other tier, so must-plays come first and the rest
  // keep a stable alphabetical order underneath.
  tier: (a, b) =>
    (a.tier === "someday" ? 1 : 0) - (b.tier === "someday" ? 1 : 0)
    || byTitle(a, b),
};

/** Return a NEW array in the chosen order. An unknown key falls back to the
 *  default rather than throwing — a stored setting can outlive its option. */
export function sortWishlist(items, key) {
  const cmp = COMPARATORS[key] || COMPARATORS.added;
  return [...(items || [])].sort(cmp);
}
