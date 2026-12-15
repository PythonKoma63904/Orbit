// The couch wall's sources, sort, filter and grouping — ONE model for every
// shell. Pure: no DOM, no api. Node suite:
// tests/js/couch-library-derive.test.mjs.
//
// A wall source is the `source` of a couch-nav-derive destination: all ·
// favorites · installed · finished · hidden · recent · provider:<id> ·
// collection:<key> · tag:<id> · view:<id> · genre:<name> · studio:<developer>. `wallSpec` says what each one shows
// and where its games come from. Rail's rail, Bands' bar and Guide's ring ask
// the same question, so a place is reachable in all three or in none.
//
// The desktop's own modules do the work: library-sort.js (SORTS), filters.js
// (applyFilters, matchModel, deserializeView) and wall-groups-derive.js
// (groupTiles). This file only composes them for the wall.
import { applyFilters, matchModel, emptyModel, deserializeView } from "./filters.js";
import { sortGames, SORT_LABELS } from "./library-sort.js";
import { groupTiles, GROUP_BYS, GROUP_LABELS } from "./wall-groups-derive.js";

/** The completion statuses a tool line can cycle through ("" = any). */
export const STATUS_KEYS = ["", "plan", "playing", "beaten", "completed"];
export const STATUS_WORDS = { "": "Any", plan: "Plan to play", playing: "Playing",
  beaten: "Beaten", completed: "100%" };
export const INSTALLED_KEYS = [null, true, false];
export const INSTALLED_WORDS = { null: "Any", true: "Installed", false: "Not installed" };
export const SORT_KEYS = Object.keys(SORT_LABELS);

/** The next value after `cur` in `list`, wrapping; an unknown `cur` starts at the first. */
export function cycle(list, cur, step = 1) {
  const i = Math.max(0, list.indexOf(cur));
  return list[(i + step + list.length) % list.length];
}

/** What a wall source shows: { base: "all"|"hidden", filter, sort? } — `sort`
 *  is a saved view's own order, which the wall adopts when it opens. null when
 *  the source is not a wall (a page, a store, backlog, an unknown id).
 *  ctx: { collections: [{key, games}], views: [{id, filter_json}] } */
export function wallSpec(source, ctx = {}) {
  const s = String(source ?? "");
  if (s === "all") return { base: "all", filter: () => true };
  if (s === "favorites") return { base: "all", filter: (g) => !!g.favorite };
  if (s === "installed") return { base: "all", filter: (g) => !!g.installed };
  if (s === "finished") return { base: "all", filter: (g) =>
    g.completion_status === "beaten" || g.completion_status === "completed" };
  if (s === "hidden") return { base: "hidden", filter: () => true };
  // Recently added: the whole library, newest first — the desktop's own
  // "Recently added" sort (library-sort `added`), so the two never disagree.
  if (s === "recent") return { base: "all", filter: () => true, sort: { by: "added", dir: 1 } };
  const cut = s.indexOf(":");
  if (cut < 0) return null;
  const kind = s.slice(0, cut), key = s.slice(cut + 1);
  if (kind === "provider") return { base: "all", filter: (g) => (g._providers ?? [g.provider]).includes(key) };
  if (kind === "collection") {
    const found = (ctx.collections ?? []).find((k) => String(k.key) === key);
    if (!found) return null;
    const ids = new Set(found.games.map((g) => g.id));
    return { base: "all", filter: (g) => ids.has(g.id) };
  }
  if (kind === "tag") return { base: "all", filter: (g) => (g.tag_ids ?? []).map(String).includes(key) };
  // A studio: the library's games whose developer is that name (the game
  // page's developer line is the way in, as the desktop's studio link is).
  if (kind === "studio") {
    const want = key.trim().toLowerCase();
    return { base: "all", filter: (g) => String(g.developer ?? "").trim().toLowerCase() === want };
  }
  if (kind === "genre") {
    const model = { ...emptyModel(), genres: [key] };
    return { base: "all", filter: (g) => matchModel(g, model) };
  }
  if (kind === "view") {
    const v = (ctx.views ?? []).find((x) => String(x.id) === key);
    if (!v) return null;
    const saved = deserializeView(v.filter_json);
    return { base: "all", filter: (g) => matchModel(g, saved.model),
             sort: { by: saved.sort, dir: saved.sortDir } };
  }
  return null;
}

/** A fresh set of wall tools: the sort, the grouping and the facets. */
export function freshTools() {
  return { sort: "title", dir: 1, group: "none", pick: false, model: emptyModel() };
}

/** What the wall shows for `list` under `tools`: the facets, then the sort,
 *  then the grouping (null when ungrouped). `storeLabel` names a store. The
 *  default sort keeps the arrival order, which is the library's own. */
export function wallShow(list, tools, { storeLabel } = {}) {
  const model = tools.model;
  const filtered = model && (model.providers?.length || model.tags?.length || model.completion?.length
    || model.genres?.length || model.installed != null || model.favorite != null || model.text)
    ? applyFilters(list, model).list : list;
  // The default order (title, A to Z) is the order the library arrives in, so
  // it is left alone: the approved wall and every sub-wall keep what they had.
  const tiles = tools.sort === "title" && tools.dir === 1
    ? filtered : sortGames(filtered, tools.sort, tools.dir);
  const groups = GROUP_BYS.includes(tools.group) && tools.group !== "none"
    ? groupTiles(tiles, tools.group, { storeLabel }) : null;
  return { tiles, groups };
}

/** The stores that have at least one game, for the Store line. */
export function storesIn(games) {
  const out = new Set();
  for (const g of games) for (const p of g._providers ?? [g.provider]) if (p) out.add(p);
  return [...out].sort();
}

/** Plain words for the tool lines. */
export const SORT_WORD = (key) => SORT_LABELS[key] ?? "Title";
export const DIR_WORD = (dir) => (dir < 0 ? "Z to A" : "A to Z");
export const GROUP_WORD = (by) => GROUP_LABELS[by] ?? "Nothing";
export { GROUP_BYS };
