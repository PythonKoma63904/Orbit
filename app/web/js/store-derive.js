// Pure ranking for the Store "Coming soon" — order upcoming games by how much
// they match the genres the user already plays. No DOM, no imports.

// Steam's genre names are not IGDB's, and the two meet here: the user's library
// carries IGDB's ("Role-playing (RPG)", "Simulator", "Sport", "Turn-based
// strategy (TBS)") while the upcoming games carry Steam's ("RPG", "Simulation",
// "Sports", "Strategy"). Matched as raw strings a real library's two biggest
// genres matched nothing at all (derive audit F12). Both sides go through `genreKey`.
const ALIAS = {
  "role-playing": "rpg",
  "roleplaying": "rpg",
  "simulator": "simulation",
  "sport": "sports",
  // IGDB splits strategy into two sub-genres; Steam has just "Strategy"
  "real time strategy": "strategy",
  "turn-based strategy": "strategy",
};

/** A genre name in either vocabulary → one comparable key ("" for nothing). */
export function genreKey(name) {
  const k = String(name ?? "").toLowerCase()
    .replace(/\([^)]*\)/g, " ")          // "(RPG)", "(RTS)", "(TBS)"
    .replace(/\s+/g, " ").trim();
  return ALIAS[k] ?? k;
}

// Tally {genreKey: count} from the user's library (a game's `genres` is a JSON
// array string, e.g. '["RPG","Action"]'). A game votes ONCE per genre family: a
// turn-based strategy game is tagged "Strategy" and "Turn-based strategy (TBS)",
// and counting both spellings would double its weight.
export function genreCounts(games) {
  const counts = {};
  for (const g of games || []) {
    let list = [];
    try { list = JSON.parse(g.genres || "[]"); } catch { list = []; }
    const keys = new Set(list.map(genreKey).filter(Boolean));
    for (const key of keys) counts[key] = (counts[key] || 0) + 1;
  }
  return counts;
}

// Rank upcoming games by summed genre weight (highest first, stable on ties).
// Each result is annotated with `_score` and `_reason` (strongest matching genre,
// spelled the way the CARD spells it — "Because you play RPG").
export function rankUpcoming(upcoming, counts) {
  // `counts` normally comes from genreCounts() (already keyed); a hand-made
  // {name: n} map is folded the same way so both spellings keep working
  const c = {};
  for (const [name, n] of Object.entries(counts || {})) {
    const key = genreKey(name);
    c[key] = (c[key] || 0) + n;
  }
  return (upcoming || [])
    .map((g, i) => {
      let score = 0, reason = null, best = 0;
      for (const gen of g.genres || []) {
        const w = c[genreKey(gen)] || 0;
        score += w;
        if (w > best) { best = w; reason = gen; }
      }
      return { ...g, _score: score, _reason: reason, _i: i };
    })
    .sort((a, b) => b._score - a._score || a._i - b._i)
    .map(({ _i, ...g }) => g);
}

// Does a key-reseller price deserve a line on a store card? Only when it BEATS
// the card's sale price — and "beats" needs both prices in one currency: 4.50 USD
// is not cheaper than 4.99 EUR, it is simply a different number (derive F11).
// `p` = {amount, currency, url}; `finalCents` = the card's sale price in cents —
// null/NaN when the card never learnt it, and a real 0 for a FREE game, which no
// key price can beat (S23a: 0 used to read as "unknown" and a free game grew a
// "key €0.00" chip).
export function keyBeatsSale(p, finalCents, saleCurrency) {
  if (!p || !p.url || !Number.isFinite(p.amount)) return false;
  if (p.currency && saleCurrency && p.currency !== saleCurrency) return false;
  if (Number.isFinite(finalCents)) return Math.round(p.amount * 100) < finalCents;
  return true;                       // sale price unknown — the key line is still news
}
