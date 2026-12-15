// Built-in, self-maintaining "smart" collections — rule-driven groupings curated
// automatically from the library (no DB, no network). Pure & Node-testable like
// recommend.js / filters.js / search.js. Each definition computes its members from
// fields already on a game (genres, completion, controller, multiplayer, hltb…),
// so they recompute live as the library changes. Surfaced in the sidebar, the
// library, and couch home.
import { topGenres } from "./recommend.js";
import { playedAny } from "./game-signals.js";
import { onOneScreen } from "./players-derive.js";

// Genres only (lowercased) — kept consistent with recommend.topGenres, which
// ranks the user's taste from `genres` alone. Matching on themes/keywords too
// would over-broaden "your top genre" (a stray keyword pulls in unrelated games).
function coreGenres(g) {
  try { return JSON.parse(g.genres || "[]").map((x) => String(x).toLowerCase()); }
  catch { return []; }
}
// 0–100 score from whichever rating signal exists (user stars weigh first).
function ratingScore(g) { return Math.max((g.user_rating ?? 0) * 20, g.rating ?? 0); }
// "played" includes account-synced history (game-signals) — a game with 100 h
// on Steam but never launched through orbit is NOT an unplayed pick.
const played = playedAny;

// Each def: match(game, ctx) → in/out; score(game, ctx) → higher sorts first.
export const SMART_COLLECTIONS = [
  {
    id: "unplayed-top-genre",
    icon: "dice",
    label: (ctx) => ctx.topGenre ? `Unplayed ${ctx.topGenre}` : "Unplayed picks",
    describe: (ctx) => ctx.topGenre
      ? `Never-played games in your most-played genre (${ctx.topGenre}).`
      : "Never-played games in the genres you play most.",
    match: (g, ctx) => !played(g) && !g.hidden
      && coreGenres(g).some((x) => ctx.likedGenres.has(x)),
    score: (g, ctx) =>
      coreGenres(g).filter((x) => ctx.likedGenres.has(x)).length * 1e6 + ratingScore(g),
  },
  {
    id: "coop-couch-night",
    icon: "users",
    label: () => "Co-op couch night",
    describe: () => "Full controller support + local multiplayer — grab a second pad.",
    // ONE screen, which is what "grab a second pad" means. It used to read
    // `multiplayer ∈ {lan, lan_online}`, and `lan` is IGDB's `lancoop` —
    // co-op over a local NETWORK, a second PC each (Factorio, Terraria), which
    // no second pad can join. IGDB's same-screen answer (0036) is the question.
    match: (g) => g.controller_support === "full" && onOneScreen(g),
    score: (g) => ratingScore(g),
  },
  {
    id: "beaten-classics",
    icon: "trophy",
    label: () => "Beaten classics",
    describe: () => "Games you finished AND rate highly — your hall of fame.",
    // P12: a "classic" is beaten/completed AND well-regarded (rating floor), so it
    // reads as curated, not "every game you ever finished".
    match: (g) => ["beaten", "completed"].includes(g.completion_status)
      && ratingScore(g) >= 70,
    score: (g) => ratingScore(g),
  },
  {
    id: "quick-sessions",
    icon: "clock",
    label: () => "Quick sessions",
    describe: () => "Beatable in an afternoon (≤5h main story, via HowLongToBeat).",
    match: (g) => g.hltb_main_secs > 0 && g.hltb_main_secs <= 5 * 3600,
    score: (g) => -g.hltb_main_secs,    // shortest first
  },
];

const BY_ID = new Map(SMART_COLLECTIONS.map((c) => [c.id, c]));

// Library-derived context, computed once per render and shared across collections.
// P12: "your top genre" = the genre you've sunk the most ACTUAL HOURS into (not
// the one with the most games), so "Unplayed <genre>" matches your real taste
// instead of feeling random. That is `recommend.topGenres` — the app's ONE
// answer, which Home and the Stats deck name too (this file used to keep its
// own copy of the hours sum beside it). Uses the single top genre so membership
// matches the label (top-3 would pull broad Indie/Adventure into it).
export function buildContext(games) {
  const top = topGenres(games)[0] || null;
  return {
    topGenre: top,
    likedGenres: new Set(top ? [String(top).toLowerCase()] : []),
  };
}

// The sorted member list for one smart collection.
export function gamesFor(id, games, ctx) {
  const def = BY_ID.get(id);
  if (!def) return [];
  ctx = ctx || buildContext(games);
  return games.filter((g) => def.match(g, ctx))
    .sort((a, b) => def.score(b, ctx) - def.score(a, ctx));
}

// Every collection that currently has ≥1 member, with display metadata + a cover
// (drives the sidebar Smart section and the couch shelves). Empty ones are omitted
// so a sparse signal (e.g. no HLTB data yet) never shows a broken shelf.
export function smartSummaries(games) {
  const ctx = buildContext(games);
  const out = [];
  for (const def of SMART_COLLECTIONS) {
    const list = gamesFor(def.id, games, ctx);
    if (!list.length) continue;
    out.push({
      id: def.id, icon: def.icon, label: def.label(ctx), describe: def.describe(ctx),
      count: list.length,
      cover_path: (list.find((g) => g.cover_path) || {}).cover_path || null,
    });
  }
  return out;
}

export function smartLabel(id, games) {
  const def = BY_ID.get(id);
  return def ? def.label(buildContext(games)) : null;
}
export function smartDescribe(id, games) {
  const def = BY_ID.get(id);
  return def ? def.describe(buildContext(games)) : null;
}
