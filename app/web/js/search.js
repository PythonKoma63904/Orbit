// Library search: fuzzy free-text matching + JQL-style field filters.
// Pure (only the shared game-signals helpers); runs over the already-loaded
// games array (instant, no network). Free text is fuzzy (typo/gap tolerant)
// and relevance-ranked; `field:value` tokens filter structured fields, e.g.
//   "witcher genre:rpg year:>2015 installed:yes platform:gog rating:>=4"
import { effectiveSecs } from "./game-signals.js";

// Combining diacritical marks (U+0300–U+036F), built as an ASCII RegExp so no
// invisible literal marks live in the source (encoding/CRLF-safe).
const COMBINING_MARKS = new RegExp("[\\u0300-\\u036f]", "g");

function norm(s) {
  // lower-case + strip accents so e.g. "pokemon" matches "Pokémon".
  return String(s ?? "").toLowerCase().normalize("NFD").replace(COMBINING_MARKS, "");
}

// Fuzzy subsequence score. >= 0 means the query matches; higher = better.
// A substring hit scores highest (word-start higher still); otherwise an
// in-order subsequence match, rewarding contiguous runs and word starts.
export function fuzzyScore(query, text) {
  const q = norm(query), t = norm(text);
  if (!q) return 0;
  const sub = t.indexOf(q);
  if (sub !== -1) {
    const wordStart = sub === 0 || /\s/.test(t[sub - 1]);
    return 1000 - sub + (wordStart ? 200 : 0);
  }
  let qi = 0, score = 0, run = 0, prev = -2;
  for (let ti = 0; ti < t.length && qi < q.length; ti++) {
    if (t[ti] === q[qi]) {
      run = ti === prev + 1 ? run + 1 : 1;
      const wordStart = ti === 0 || /\s/.test(t[ti - 1]);
      score += run * 5 + (wordStart ? 10 : 1);
      prev = ti; qi++;
    }
  }
  return qi === q.length ? score : -1;
}

function listField(v) {
  if (Array.isArray(v)) return v.map(norm);
  if (typeof v === "string" && v.trim().startsWith("[")) {
    try { return JSON.parse(v).map(norm); } catch { /* fall through */ }
  }
  return v == null ? [] : [norm(v)];
}

// Fields the JQL-style filters understand. Each returns a comparable value
// (boolean, number, string, or an array of strings).
const FIELDS = {
  // every store behind a merged library tile, like the Source facet
  provider: (g) => listField(g._providers ?? g.provider),
  installed: (g) => !!g.installed,
  owned: (g) => !!g.owned,
  year: (g) => (g.release_date ? Number(String(g.release_date).slice(0, 4)) : null),
  rating: (g) => g.user_rating ?? null,
  hours: (g) => Math.round(effectiveSecs(g) / 3600),   // local OR account-synced
  genre: (g) => listField(g.genres),
  theme: (g) => listField(g.themes),
  completion: (g) => g.completion_status ?? "unset",
  favorite: (g) => !!g.favorite,
  hltb: (g) => (g.hltb_main_secs ? Math.round(g.hltb_main_secs / 3600) : null),
  controller: (g) => g.controller_support ?? "unknown",
};
const ALIASES = {
  platform: "provider", launcher: "provider", store: "provider", source: "provider",
  released: "year", rating: "rating", stars: "rating",
  playtime: "hours", hrs: "hours", genres: "genre",
  status: "completion", fav: "favorite", beat: "hltb",
  pad: "controller", gamepad: "controller",
};
const canonicalField = (name) => {
  const n = name.toLowerCase();
  return ALIASES[n] ?? (n in FIELDS ? n : null);
};

const BOOLISH = {
  yes: true, true: true, 1: true, on: true, y: true,
  no: false, false: false, 0: false, off: false, n: false,
};

// Fields that are NUMBERS. Declared per field, not sniffed from the value: an
// unrated game or an unknown length is `null`, which has no type, and the text
// branch would then read `hltb:>5` as "contains a 5". A new numeric field goes
// here (and nowhere in matchFilter).
const NUMERIC = new Set(["year", "rating", "hours", "hltb"]);
const NUM = "-?\\d+(?:\\.\\d+)?";
const RANGE = new RegExp(`^(${NUM})\\.\\.(${NUM})$`);       // 2010..2020

// Parse "halo genre:shooter year:>2015" into { terms, filters, text }.
// Unknown fields (and bare words) fall back to free-text terms. A quoted
// phrase stays whole, bare ("wild hunt") or as a field's value
// (genre:"turn-based strategy" — the quote opens AFTER the colon, so the
// token has to be allowed a prefix).
export function parseQuery(input) {
  const terms = [], filters = [];
  const parts = String(input ?? "").match(/[^\s"]*"[^"]*"|\S+/g) ?? [];
  for (const raw of parts) {
    const m = raw.match(/^(\w+):(>=|<=|!=|>|<|=)?(.*)$/);
    const field = m ? canonicalField(m[1]) : null;
    if (m && field && m[3] !== "") {
      filters.push({ field, op: m[2] || "=", value: m[3].replace(/^"|"$/g, "") });
    } else {
      terms.push(raw.replace(/^"|"$/g, ""));
    }
  }
  return { terms, filters, text: terms.join(" ") };
}

function cmp(op, a, b) {
  switch (op) {
    case ">": return a > b;
    case "<": return a < b;
    case ">=": return a >= b;
    case "<=": return a <= b;
    case "!=": return a !== b;
    default: return a === b;
  }
}

function matchFilter(game, { field, op, value }) {
  const got = FIELDS[field](game);
  if (typeof got === "boolean") {                       // installed / owned / favorite
    const want = BOOLISH[norm(value)];
    if (want === undefined) return false;               // "installed:maybe" is not a yes
    return op === "!=" ? got !== want : got === want;
  }
  if (NUMERIC.has(field)) {
    if (got == null) return false;
    const range = RANGE.exec(value);
    if (range) {                                        // year:2010..2020, inclusive
      const inside = got >= Number(range[1]) && got <= Number(range[2]);
      return op === "!=" ? !inside : inside;
    }
    const n = Number(value);
    return Number.isNaN(n) ? false : cmp(op, got, n);
  }
  const want = norm(value);                             // provider / genre / theme
  const hay = Array.isArray(got) ? got : [norm(got)];
  const hit = hay.some((x) => x.includes(want));
  return op === "!=" ? !hit : hit;
}

// True if the game satisfies every filter and the free text fuzzy-matches.
export function matchGame(game, parsed) {
  for (const f of parsed.filters) if (!matchFilter(game, f)) return false;
  if (parsed.text) {
    return fuzzyScore(parsed.text, game.title) >= 0
      || fuzzyScore(parsed.text, game.sort_title) >= 0;
  }
  return true;
}

// Filter + (when free text is present) rank by relevance. `ranked` tells the
// caller whether the order is already meaningful (so it should skip its sort).
export function searchGames(games, input) {
  const parsed = parseQuery(input);
  const out = games.filter((g) => matchGame(g, parsed));
  if (parsed.text) {
    out.sort((a, b) =>
      fuzzyScore(parsed.text, b.title) - fuzzyScore(parsed.text, a.title)
      || a.sort_title.localeCompare(b.sort_title));
  }
  return { list: out, ranked: !!parsed.text };
}
