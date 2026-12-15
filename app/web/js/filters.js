// Structured, multi-facet library filter model — composes with the free-text
// fuzzy search in search.js. Pure & dependency-free (Node-testable like search.js).
//
// model = {
//   providers: [id…], tags: [tagId…], completion: [status…],
//   multiplayer: [value…], genres: [name…],
//   players: ["2"|"3"|"4"|"5"|"9"|"unknown"…],   // "how many of you" (players-derive)
//   installed: null | true | false,   // tri-state (null = any)
//   favorite:  null | true,           // null = any, true = favorites only
//   text: "free text (may contain field:value handled by search.js)"
// }
// Facets combine with AND across facets, OR within a facet (GOG-style).
import { searchGames } from "./search.js";
import { playerBuckets } from "./players-derive.js";

export function emptyModel() {
  return { providers: [], tags: [], completion: [], multiplayer: [],
           genres: [], controller: [], players: [], installed: null, favorite: null,
           text: "" };
}

export function isEmpty(m) {
  return !(m.providers?.length || m.tags?.length || m.completion?.length
    || m.multiplayer?.length || m.genres?.length || m.controller?.length
    || m.players?.length
    || m.installed != null || m.favorite != null
    || (m.text && m.text.trim()));
}

// The "genres" facet matches across IGDB genres + themes + keywords, so broad
// terms (RPG, Strategy, Survival) and granular ones (roguelike, tower defense)
// all live in one picker.
function genreList(g) {
  const out = [];
  for (const field of ["genres", "themes", "keywords"]) {
    try {
      for (const x of JSON.parse(g[field] || "[]")) out.push(String(x).toLowerCase());
    } catch { /* skip bad json */ }
  }
  return out;
}

// Every store a game is owned on. A library tile can stand for the same game
// on several stores (backlog-derive mergeCopies, `_providers`), and its own
// `provider` is only the copy it launches — asking that alone hid every Steam
// game the user happens to have installed from Epic from "Source: Steam".
const storesOf = (game) => game._providers ?? [game.provider];

export function matchModel(game, m) {
  if (m.providers?.length && !storesOf(game).some((p) => m.providers.includes(p))) return false;
  if (m.tags?.length) {
    const ids = game.tag_ids ?? [];
    if (!m.tags.some((t) => ids.includes(t))) return false;
  }
  if (m.completion?.length
      && !m.completion.includes(game.completion_status ?? "unset")) return false;
  if (m.multiplayer?.length && !m.multiplayer.includes(game.multiplayer)) return false;
  if (m.genres?.length) {
    const gg = genreList(game);
    if (!m.genres.some((name) => gg.includes(String(name).toLowerCase()))) return false;
  }
  if (m.controller?.length
      && !m.controller.includes(game.controller_support ?? "unknown")) return false;
  // "4" = takes at least four; OR within the facet like every other one, so
  // ticking "4" and "Not known yet" shows the fours AND the ones to fill in
  if (m.players?.length) {
    const has = playerBuckets(game);
    if (!m.players.some((b) => has.includes(String(b)))) return false;
  }
  if (m.installed === true && !game.installed) return false;
  if (m.installed === false && game.installed) return false;
  if (m.favorite === true && !game.favorite) return false;
  return true;
}

// Filter + (when free text present) rank by relevance, then apply the structured
// facets. Returns { list, ranked } like searchGames.
export function applyFilters(games, model) {
  const { list, ranked } = searchGames(games, model.text || "");
  return { list: list.filter((g) => matchModel(g, model)), ranked };
}

// The values one game contributes to a facet. One game can land in several
// buckets of the same facet (tags, genres) — that's why this returns a list.
function facetValues(game, facet) {
  switch (facet) {
    case "providers":   return storesOf(game);
    case "tags":        return game.tag_ids ?? [];
    case "completion":  return [game.completion_status ?? "unset"];
    case "multiplayer": return [game.multiplayer];
    case "genres":      return genreList(game);          // already lowercased
    case "controller":  return [game.controller_support ?? "unknown"];
    case "players":     return playerBuckets(game);
    default:            return [];
  }
}

// How many games each option would put on the wall — the number shown beside
// every checkbox.
//
// A facet is counted against every OTHER active facet but NEVER against
// itself. That is the whole trick: options inside one facet OR together, so
// ticking Steam must not make GOG read 0 — ticking GOG as well would ADD
// those games. Counting a facet against itself is the bug that makes every
// number in a panel collapse to 0 the moment you touch anything.
//
// `games` is the list the wall is already scoped to (section, tab and free
// text applied); this only reasons about the structured facets.
export function facetCounts(games, model) {
  const out = { providers: {}, tags: {}, completion: {}, multiplayer: {},
                genres: {}, controller: {}, players: {},
                installed: { yes: 0, no: 0 }, favorite: { yes: 0 } };
  const bump = (bucket, key) => { bucket[key] = (bucket[key] ?? 0) + 1; };
  for (const facet of Object.keys(out)) {
    // the model with THIS facet switched off
    const rest = { ...model,
      [facet]: Array.isArray(model[facet]) ? [] : null, text: "" };
    for (const g of games) {
      if (!matchModel(g, rest)) continue;
      if (facet === "installed") bump(out.installed, g.installed ? "yes" : "no");
      else if (facet === "favorite") { if (g.favorite) bump(out.favorite, "yes"); }
      else for (const v of facetValues(g, facet)) {
        if (v != null && v !== "") bump(out[facet], v);
      }
    }
  }
  return out;
}

// Active facet values for the removable-chip bar. `labeller(facet, value)` maps
// to a display label (provider→pretty name, tag→tag name, etc.).
export function activeChips(model, labeller = (f, v) => `${f}: ${v}`) {
  const chips = [];
  const push = (facet, value) => chips.push({ facet, value, label: labeller(facet, value) });
  for (const p of model.providers ?? []) push("providers", p);
  for (const t of model.tags ?? []) push("tags", t);
  for (const c of model.completion ?? []) push("completion", c);
  for (const mp of model.multiplayer ?? []) push("multiplayer", mp);
  for (const g of model.genres ?? []) push("genres", g);
  for (const c of model.controller ?? []) push("controller", c);
  for (const n of model.players ?? []) push("players", n);
  if (model.installed != null) {
    chips.push({ facet: "installed", value: model.installed,
                 label: model.installed ? "Installed" : "Not installed" });
  }
  if (model.favorite === true) chips.push({ facet: "favorite", value: true, label: "Favorites" });
  return chips;
}

// Remove one chip's value from the model (returns a NEW model).
export function removeChip(model, facet, value) {
  const m = { ...model };
  if (Array.isArray(m[facet])) m[facet] = m[facet].filter((x) => x !== value);
  else m[facet] = null;
  return m;
}

// Saved-view (de)serialization — versioned per the Plan-4 guardrail.
export function serializeView(model, sort, sortDir) {
  const { text, ...facets } = model;          // free text is session, not saved
  return { v: 1, filter: facets, sort: { by: sort, dir: sortDir } };
}

export function deserializeView(json) {
  const data = typeof json === "string" ? JSON.parse(json) : json;
  return {
    model: { ...emptyModel(), ...(data.filter || {}), text: "" },
    sort: data.sort?.by || "title",
    sortDir: data.sort?.dir ?? 1,
  };
}
