// "How many of you tonight?" — the ONE answer to "can N people
// play this together?". The Backlog's player chips, the Library's Players
// filter, the game page's count and couch mode's two rows ("Tonight, N of
// you" and the sofa row a second controller brings in) all read it from here,
// so no surface can come to a different answer. Pure, Node-tested
// (tests/js/players-derive.test.mjs).
//
// The columns (migration 0036): `players_online` and `players_local` are
// IGDB's biggest numbers (NULL under 2), `same_screen` is 1 when two or more
// can play on one screen (NULL = IGDB never asked), and `players_typed` is the
// user's number from the game page, which beats IGDB's whenever it is there.
import { effectiveSecs } from "./game-signals.js";

// The chips. `n` is the smallest party the chip stands for: "5–8" asks for a
// game that takes at least five, "9+" for one that takes at least nine.
export const PLAYER_CHIPS = [
  { n: 2, label: "2" }, { n: 3, label: "3" }, { n: 4, label: "4" },
  { n: 5, label: "5–8" }, { n: 9, label: "9+" },
];

// `multiplayer`'s whole domain is lan|lan_online|online|none|unknown — it is
// never empty, so it is asked by value, never for truth.
const MULTI = new Set(["lan", "lan_online", "online"]);

/** Played WITH someone, by any answer orbit has. */
export function isMultiplayer(g) {
  return g.coop === 1 || g.same_screen === 1 || MULTI.has(g.multiplayer);
}

/** The most who can play together: the user's typed number first, else the bigger of
 *  IGDB's online and one-PC numbers. null = nobody knows. A typed 1 is the
 *  user's word that it is a game for one, and stays 1. */
export function maxPlayers(g) {
  if (g.players_typed != null && Number(g.players_typed) >= 1) return Number(g.players_typed);
  const n = Math.max(Number(g.players_online) || 0, Number(g.players_local) || 0);
  return n >= 2 ? n : null;
}

/**
 * known   — orbit has a number (IGDB's or the user's)
 * unknown — played with others, IGDB was asked and had no number: the "?"
 *           the user types once on the game's page (an unmatched game cannot be
 *           asked, so it is "unknown" from the start)
 * pending — played with others, but the light backfill has not asked IGDB
 *           yet; it will, so it is not a "?" to be filled in by hand
 * none    — not a game you play with others
 */
export function playersState(g) {
  if (maxPlayers(g) != null) return "known";
  if (!isMultiplayer(g)) return "none";
  return g.same_screen != null || g.igdb_id == null ? "unknown" : "pending";
}

/** Does it take at least `n` players? Only a KNOWN number answers yes. */
export function fitsPlayers(g, n) {
  const max = maxPlayers(g);
  return max != null && max >= n;
}

/** The Library's Players facet: every chip the game answers yes to, or
 *  "unknown" for the "?" games, so the user can find the ones to fill in. */
export function playerBuckets(g) {
  const state = playersState(g);
  if (state === "unknown") return ["unknown"];
  if (state !== "known") return [];
  return PLAYER_CHIPS.filter((c) => fitsPlayers(g, c.n)).map((c) => String(c.n));
}

/** "4", "5–8", "9 or more" — the party a chip stands for, in words. */
export function partyWords(n) {
  if (n >= 9) return "9 or more";
  if (n >= 5) return "5–8";
  return String(n);
}

/** What the game page and its tip say about one game. */
export function playersLabel(g) {
  const max = maxPlayers(g);
  if (max == null) return playersState(g) === "unknown" ? "? players" : "";
  if (max === 1) return "1 player";
  return max > 16 ? "16+ players" : `Up to ${max} players`;
}

// Most-played first (the games a group actually reaches for), then A–Z, so a
// row never shuffles between two renders.
function byHours(list) {
  return [...list].sort((a, b) => effectiveSecs(b) - effectiveSecs(a)
    || String(a.title || "").localeCompare(String(b.title || "")));
}

/** "Tonight, N of you": every game that takes at least `n`, most-played first. */
export function tonightGames(games, n) {
  return n >= 2 ? byHours((games || []).filter((g) => fitsPlayers(g, n))) : [];
}

/** Two or more can play it on ONE screen, by IGDB (`same_screen`, 0036) —
 *  unless the user has typed 1 ("a game for one"). The sofa row and the "Co-op couch
 *  night" smart collection both ask this. */
export function onOneScreen(g) {
  return g.same_screen === 1 && Number(g.players_typed) !== 1;
}

/** The sofa row: games `pads` people can play on ONE screen. IGDB's one-PC
 *  number decides when it has one (the user's typed number when it hasn't); with no
 *  number at all a same-screen game still takes two, so it shows for two pads
 *  and is left out from three. A typed 1 is the user's "this is a game for one". */
export function sofaGames(games, pads) {
  if (pads < 2) return [];
  return byHours((games || []).filter((g) => {
    if (!onOneScreen(g)) return false;
    const local = g.players_local ?? g.players_typed;
    return local == null ? pads <= 2 : local >= pads;
  }));
}

// ---- "tonight" lasts for tonight -----------------------------------------
// Couch's "Tonight we're: 4" is an answer about one evening. Kept forever it
// would greet the user with "Tonight, 4 of you" on a Tuesday when they are alone, so it
// runs out at the first 6 a.m. after it was picked (local time).

/** When a pick made at `at` (ms) stops being "tonight". */
export function tonightUntil(at) {
  const d = new Date(at);
  const end = new Date(d.getFullYear(), d.getMonth(), d.getDate(), 6, 0, 0, 0);
  if (end.getTime() <= at) end.setDate(end.getDate() + 1);
  return end.getTime();
}

/** The party size still in force at `now`, or 0. `pick` is `{ n, at }`. */
export function tonightCount(pick, now) {
  return pick && pick.n >= 2 && now < tonightUntil(pick.at) ? pick.n : 0;
}

/** The menu's cycle: just me → 2 → 3 → 4 → 5–8 → 9+ → just me. */
export function nextParty(n) {
  const order = [0, ...PLAYER_CHIPS.map((c) => c.n)];
  return order[(order.indexOf(n) + 1) % order.length] ?? 0;
}
