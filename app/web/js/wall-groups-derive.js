// Grouping the cover wall, and the A–Z strip beside it.
// Pure, Node-tested (tests/js/wall-groups-derive.test.mjs); views/library.js
// paints what these return.
//
// The wall has 400+ games and could only SORT. "Group by" splits it under
// headings — Nothing (the default: the approved wall, untouched), Year, Store
// or Installed — and the sort still decides the order INSIDE each group.

export const GROUP_BYS = ["none", "year", "store", "installed"];
export const GROUP_LABELS = { none: "Nothing", year: "Year", store: "Store",
  installed: "Installed" };

/** The year a game came out — "Year" means RELEASE year: it belongs to the
 *  game, never moves as the user plays, and is what the list view's "Year" column
 *  and the "Release date" sort already mean. null when nobody knows. */
export function releaseYear(g) {
  const m = /^(\d{4})/.exec(String(g?.release_date ?? ""));
  return m ? m[1] : null;
}

// The order the groups come in, per kind. Newest year first (the way the
// Release date sort reads) with the unknown ones last; stores A–Z by their
// name; installed before not installed.
const GROUP_ORDER = {
  year: (a, b) => (a.key === "unknown") - (b.key === "unknown")
    || b.key.localeCompare(a.key),
  store: (a, b) => a.label.localeCompare(b.label),
  installed: (a, b) => (a.key === "no") - (b.key === "no"),
};

/**
 * The wall's tiles under headings: [{ key, label, tiles }], or null when the
 * wall is not grouped. Tiles keep the order they arrive in — the wall's sort
 * (or a search's relevance) — so a group is a slice of the same wall.
 * A game owned on several stores is ONE tile and sits under the store its
 * corner badge names (`provider`), never twice.
 */
export function groupTiles(tiles, by, { storeLabel = (p) => String(p ?? "") } = {}) {
  if (!GROUP_ORDER[by]) return null;
  const groups = new Map();
  const put = (key, label, g) => {
    let grp = groups.get(key);
    if (!grp) groups.set(key, (grp = { key, label, tiles: [] }));
    grp.tiles.push(g);
  };
  for (const g of tiles ?? []) {
    if (by === "year") {
      const y = releaseYear(g);
      put(y ?? "unknown", y ?? "Year unknown", g);
    } else if (by === "store") {
      put(String(g.provider ?? ""), storeLabel(g.provider), g);
    } else {
      put(g.installed ? "yes" : "no", g.installed ? "Installed" : "Not installed", g);
    }
  }
  return [...groups.values()].sort(GROUP_ORDER[by]);
}

// ---- the A–Z strip --------------------------------------------------------

export const LETTERS = ["#", ..."ABCDEFGHIJKLMNOPQRSTUVWXYZ"];

/** The strip's letter for a sort key: accents dropped ("Ōkami" is O), and
 *  anything that is not A–Z (a digit, a symbol) is "#". Called with the SAME
 *  key the title sort compares, so a run of letters is a run on the wall. */
export function letterOf(text) {
  const c = String(text ?? "").trim().normalize("NFD")
    .replace(/[̀-ͯ]/g, "").charAt(0).toUpperCase();
  return c >= "A" && c <= "Z" ? c : "#";
}

/**
 * Where each run of one letter starts, given the wall in order as
 * [{ letter, group }]: an index starts a run when its letter differs from the
 * one before it, or it is the first of its group. Ungrouped there is one run
 * per letter; grouped by store, "M" has one run in every store that has an M.
 */
export function runStarts(seq) {
  const out = [];
  seq.forEach((s, i) => {
    const prev = seq[i - 1];
    if (!prev || prev.letter !== s.letter || prev.group !== s.group) out.push(i);
  });
  return out;
}

/**
 * Which run a letter press goes to. A fresh press goes to the FIRST run of
 * that letter — "#" is the digits at the top of the wall, not whatever sorts
 * after Z further down. Pressing it again while that run is parked at the top
 * (`fromTop`: the line a jump parks a run on, in the same coordinates as
 * `top`) walks on to the next run of the letter, wrapping round — so grouped
 * by store, M, M, M visits Steam's Ms, then GOG's, then back.
 * `starts` is [{ letter, top }] in wall order; null when the letter is nowhere.
 */
export function nextRun(starts, letter, fromTop) {
  const mine = starts.filter((s) => s.letter === letter);
  if (!mine.length) return null;
  const here = mine.findIndex((s) => Math.abs(s.top - fromTop) <= 1);
  return here >= 0 ? mine[(here + 1) % mine.length] : mine[0];
}
