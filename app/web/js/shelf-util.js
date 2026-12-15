// Pure helpers for couch shelves (Node-tested). No DOM.
//
// dedupeGames: one card per distinct game in a shelf. The same title owned on
// several stores (shared igdb_id) — or duplicate editions — used to show 2-4×
// in a couch row (the "ARK ×4" report). Collapse by igdb_id, falling back to a
// normalized title so edition dupes without a shared id still merge. Order is
// preserved (first occurrence wins).
export function dedupeGames(list) {
  const seen = new Set();
  const out = [];
  for (const g of list || []) {
    const key = g.igdb_id != null
      ? `i${g.igdb_id}`
      : `t${String(g.sort_title || g.title || "").trim().toLowerCase()}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(g);
  }
  return out;
}

function hashSeed(s) {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
  return h >>> 0;
}

// attractSlides: the slideshow deck — games that have
// hero art, deduped, seeded-shuffled (stable per session), capped. Each slide
// carries the art plus a logo (or the title as a caption fallback).
/**
 * `pool` picks WHICH games the idle slideshow may show
 * — "all" (default) | "favorites" | "backlog". It only ever narrows: a pool
 * that would leave nothing falls back to every game with art, because a black
 * screen is a worse answer than the wrong games.
 */
export function attractSlides(games, seed = "attract", cap = 40, pool = "all") {
  const arted = (games || []).filter((g) => g.background_path);
  const picked = pool === "favorites" ? arted.filter((g) => g.favorite)
    : pool === "backlog"
      ? arted.filter((g) => g.completion_status === "plan"
                         || g.completion_status === "playing")
      : arted;
  const withArt = dedupeGames(picked.length ? picked : arted);
  return shuffleSeeded(withArt, seed).slice(0, cap).map((g) => ({
    art: g.background_path, logo: g.logo_path || null, title: g.title || "",
    // the point the user chose on that picture rides along, so `focusOf(slide,
    // slide.art)` (game-art.js) crops the slideshow the way it crops the rest
    art_focus: g.art_focus || null,
  }));
}

// shuffleSeeded: deterministic Fisher-Yates from a seed (number or string), so a
// row's order is varied but STABLE within a session (no reshuffle-flicker on every
// keypress). Used to de-mirror genre sub-shelves that otherwise share one sort.
export function shuffleSeeded(list, seed) {
  const a = [...(list || [])];
  let s = typeof seed === "number" ? (seed >>> 0) : hashSeed(String(seed ?? ""));
  for (let i = a.length - 1; i > 0; i--) {
    s = (Math.imul(s, 1664525) + 1013904223) >>> 0;
    const j = s % (i + 1);
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}
