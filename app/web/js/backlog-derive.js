// Backlog / "Pile of Shame" — pure, Node-testable derivation (like pick.js /
// smart-collections.js). Decides what's in the pile, how the wall is ordered,
// the moods, merged store copies and the amnesty undo. No network, no DOM.
import { effectiveSecs, playedAny, lastPlayedMax,
         finishedGame } from "./game-signals.js";

const HOUR = 3600;
// Below this many hours a game is never treated as an "adopted main" (tunable;
// refined on real data in a later batch).
export const ACTIVE_MAIN_FLOOR_SECS = 20 * HOUR;

// Re-exported under this module's historical names (one source: game-signals.js).
export const effectivePlaytime = effectiveSecs;
export const played = playedAny;

// "Done with it" — off the pile for any reason, abandonment included. What
// "finished" means (beaten/completed, and NOT abandoned) is game-signals.js's
// `finishedGame`, shared with the year image.
const DONE_WITH = new Set(["beaten", "completed", "abandoned"]);
// "Done with it" and "finished it" are NOT the same list, and the difference is
// the whole point of the second one: `abandoned` leaves the pile (DONE_WITH)
// but it is not an achievement, so it never belongs on a wall of things the
// user finished. ONE definition — the Backlog ribbon's `finished` number and the
// library's Finished section both read this, rather than each spelling out
// ["beaten", "completed"] and drifting the day a third verdict exists.
export const FINISHED_STATUSES = ["beaten", "completed"];
export const isFinished = (g) => DONE_WITH.has(g.completion_status);

// Not a real backlog game: launcher tools, test/PTR servers, betas, demos —
// caught by name (Batch C adds provider "type" data). Conservative on purpose:
// only drops the obvious, so nothing real disappears.
const JUNK_RE =
  /\b(test server|public test|pts|ptr|closed beta|open beta|beta|alpha|demo|dedicated server|benchmark|soundtrack|wallpaper engine|sdk|server)\b/i;
export function isRealGame(g) {
  return !JUNK_RE.test(g.title || "");
}

// A game you've clearly adopted — not pile-of-shame. Lots of hours AND either no
// known ending (endless/live-service) or already past the main-story length.
export function isActiveMain(g) {
  const secs = effectivePlaytime(g);
  if (secs < ACTIVE_MAIN_FLOOR_SECS) return false;
  const hltb = g.hltb_main_secs || 0;
  return hltb <= 0 || secs >= hltb;
}

export function inPile(g) {
  return !g.hidden && !isFinished(g) && isRealGame(g) && !isActiveMain(g);
}

export function ratingScore(g) {
  return Math.max((g.user_rating || 0) * 20, g.rating || 0);
}

// The whole pile, best-first (rating). installedOnly narrows it.
export function pileGames(games, { installedOnly = false } = {}) {
  return games
    .filter((g) => inPile(g) && (!installedOnly || g.installed))
    .sort((a, b) => ratingScore(b) - ratingScore(a));
}

// Ribbon numbers. finished = owned real games you've marked beaten/completed.
export function pileCounts(games, opts = {}) {
  const pile = pileGames(games, opts);
  const neverStarted = pile.filter((g) => !played(g)).length;
  const inProgress = pile.length - neverStarted;
  const finished = games.filter(
    (g) => !g.hidden && isRealGame(g) && finishedGame(g)).length;
  return { total: pile.length, neverStarted, inProgress, finished };
}

// ---- How the wall is ordered ----
//
// The sorting was asked to be looked at. Every one of these is a real axis
// in a real library — no invented "relevance" score. What is deliberately
// ABSENT is "longest owned": `added_at` is when orbit IMPORTED a game (a
// whole library imported at once reads one date), not when it was bought, so
// that sort would look right and be a lie. Add it the day a real purchase date exists.
export const PILE_SORTS = [
  { id: "best", label: "Best first", note: "highest rated first" },
  { id: "new", label: "Never opened", note: "the ones you've never once launched" },
  { id: "cold", label: "Longest untouched",
    note: "you played these once and then never again" },
  { id: "quick", label: "Quickest to finish",
    note: "shortest first, of the ones with a known length" },
];

// Every comparator reads through game-signals (effectivePlaytime /
// lastPlayedMax), never a raw column — a per-view copy of that read has gone
// account-blind four times in this project.
const BY = {
  best: (a, b) => ratingScore(b) - ratingScore(a),
  new: (a, b) => (played(a) ? 1 : 0) - (played(b) ? 1 : 0)
    || ratingScore(b) - ratingScore(a),
  cold: (a, b) => {
    const la = lastPlayedMax(a), lb = lastPlayedMax(b);
    if (!la && !lb) return ratingScore(b) - ratingScore(a);
    if (!la) return 1;                       // never opened has no "since"
    if (!lb) return -1;
    return String(la).localeCompare(String(lb));
  },
  quick: (a, b) => {
    const ha = a.hltb_main_secs || 0, hb = b.hltb_main_secs || 0;
    if (!ha && !hb) return ratingScore(b) - ratingScore(a);
    if (!ha) return 1;                       // unknown length sorts last
    if (!hb) return -1;
    return ha - hb;
  },
};

/** A COPY of `games`, ordered. Unknown id falls back to "best". */
export function sortPile(games, id = "best") {
  return [...games].sort(BY[id] || BY.best);
}

// ---- Batch B: "In the mood for…" ----

const jsonList = (s) => { try { return JSON.parse(s || "[]"); } catch { return []; } };
const genreAny = (g, names) => jsonList(g.genres).some((x) => names.includes(x));
const themeAny = (g, names) => jsonList(g.themes).some((x) => names.includes(x));
const kwAny = (g, subs) => jsonList(g.keywords)
  .some((k) => subs.some((s) => String(k).toLowerCase().includes(s)));

// Each chip is a coarse predicate over one game (IGDB genres/themes/keywords —
// deliberately broad; a mood is a vibe, not a taxonomy). Surprise is
// view-side (a random pile game), not a filter.
export const MOODS = [
  { id: "chill", label: "Chill", match: (g) =>
      genreAny(g, ["Puzzle", "Simulator", "Point-and-click", "Visual Novel",
                   "Card & Board Game", "Music"]) ||
      themeAny(g, ["Sandbox"]) },
  { id: "story", label: "Story", match: (g) =>
      genreAny(g, ["Role-playing (RPG)", "Adventure", "Visual Novel"]) ||
      kwAny(g, ["story rich", "narrative"]) },
  { id: "intense", label: "Intense", match: (g) =>
      genreAny(g, ["Shooter", "Fighting", "Racing",
                   "Hack and slash/Beat 'em up"]) ||
      themeAny(g, ["Action", "Horror", "Survival"]) },
  { id: "mindless", label: "Mindless", match: (g) =>
      genreAny(g, ["Arcade", "Platform", "Racing", "Sport",
                   "Hack and slash/Beat 'em up"]) && !kwAny(g, ["story rich"]) },
  // REAL co-op: IGDB's co-operative / split-screen verdict (`coop`, filled by
  // the metadata worker), or a LAN-co-op flag already on `multiplayer`. NOT
  // `multiplayer === "online"` — that is ANY online play (Skyward Realms Online,
  // Starfall Arena), which made this mood match most of a real library. A thin IGDB entry is missed; that is the
  // accepted price of the chip meaning something.
  { id: "coop", label: "Co-op", match: (g) =>
      g.coop === 1 || ["lan", "lan_online"].includes(g.multiplayer) },
  { id: "short", label: "Short", match: (g) =>
      (g.hltb_main_secs || 0) > 0 && g.hltb_main_secs <= 6 * HOUR },
];

// Filter a list by a mood id; unknown/null mood returns the list unchanged.
export function applyMood(list, moodId) {
  const mood = MOODS.find((m) => m.id === moodId);
  return mood ? list.filter(mood.match) : list;
}

// ---- Batch C: cross-provider copy merging (per-source hardening) ----

// Which status wins when two copies disagree. A verdict (finished or abandoned)
// beats everything, as it always has here; below that, a status the user SET beats
// "unset" — so merging can never make a "Plan to play" vanish because the
// untouched copy happened to come first (e.g. Lantern Drift: Epic "unset", Steam "plan").
const STATUS_RANK = { plan: 1, playing: 2, abandoned: 3, beaten: 4, completed: 5 };

// The fields that say WHICH copy a tile launches and installs from. Taken as a
// set from one row, never mixed across two.
const IDENTITY = ["id", "provider", "provider_game_id", "install_dir",
  "exe_path", "launch_uri", "installed", "owned", "store_url"];
// What one copy may have and another lack (a folder copy before its metadata).
const GAPS = ["cover_path", "background_path", "logo_path", "hltb_main_secs",
  "hltb_full_secs", "coop", "players_online", "players_local", "same_screen",
  "players_typed",
  // only the Steam copy is ever asked about Early Access (app/early_access.py),
  // and Home's banner must still find the game when another copy is the tile
  "left_early_access_at"];

// The same game owned on several stores is 2+ rows (e.g. a Steam copy with the
// hours and an untouched Ubisoft copy) — counting both inflates the pile AND
// misclassifies the untouched copy as "never started". Collapse by igdb_id
// (fallback: normalized title): the INSTALLED copy stays the launch target (with
// nothing installed, an OWNED one — its install link is the one that works),
// playtime/last-played take the group max, the strongest status wins, and what
// the user set on ANY copy — a heart, a rating, a tag — belongs to the game.
//
// THE merge, app-wide (V18): the library wall, Home and the Backlog all read
// it. The wall used to carry its own copy that keyed on IGDB id only and let
// the installed row overwrite favourite and status wholesale. A tile carries
// `_ids` (every row behind it — a write to the tile goes to all of them, or the
// other copy takes the tile over on the next refresh), `_providers` (every
// store it is owned on) and `_statuses` (each row's OWN status: the tile shows
// the strongest, but an undo has to put back what each row really held — see
// amnestyPlan). Reading those back from the input makes merging an
// already-merged list a no-op. Pure + order-preserving; originals untouched.
export function mergeCopies(games) {
  const byKey = new Map();
  const out = [];
  for (const g of games || []) {
    const key = g.igdb_id != null ? `i${g.igdb_id}`
      : `t${String(g.sort_title || g.title || "").trim().toLowerCase()}`;
    const ids = g._ids ?? [g.id];
    const stores = g._providers ?? [g.provider];
    const own = g._statuses ?? { [g.id]: g.completion_status };
    const prev = byKey.get(key);
    if (!prev) {
      const copy = { ...g, _ids: [...ids], _providers: [...stores],
                     _statuses: { ...own } };
      byKey.set(key, copy);
      out.push(copy);
      continue;
    }
    for (const id of ids) if (!prev._ids.includes(id)) prev._ids.push(id);
    for (const p of stores) if (!prev._providers.includes(p)) prev._providers.push(p);
    Object.assign(prev._statuses, own);
    if ((g.installed && !prev.installed)
        || (!g.installed && !prev.installed && g.owned && !prev.owned)) {
      for (const f of IDENTITY) prev[f] = g[f];
    }
    // Hours ADD (a game's hours are every launcher, summed). Each
    // copy's orbit sessions, typed hours and imports are filed on that row
    // alone, so the tile adds them. A copy's own store (its account number,
    // or Galaxy's reading of that same store — once, the larger) can't share
    // the tile's one account column, so it joins the imported sum.
    prev.total_playtime_secs = (prev.total_playtime_secs || 0)
      + (g.total_playtime_secs || 0);
    prev.manual_playtime_secs = (prev.manual_playtime_secs || 0)
      + (g.manual_playtime_secs || 0);
    prev.imported_playtime_secs = (prev.imported_playtime_secs || 0)
      + (g.imported_playtime_secs || 0)
      + Math.max(g.account_playtime_secs || 0, g.store_import_secs || 0);
    // a source the user picked on ANY copy is the user's choice for the game (the first
    // one wins), together with the number it names
    if (!prev.playtime_pick && g.playtime_pick) {
      prev.playtime_pick = g.playtime_pick;
      prev.picked_import_secs = g.picked_import_secs;
    }
    for (const f of ["last_played_at", "account_last_played_at",
                     "imported_last_played_at"]) {
      if (g[f] && (!prev[f] || g[f] > prev[f])) prev[f] = g[f];
    }
    if ((STATUS_RANK[g.completion_status] || 0)
        > (STATUS_RANK[prev.completion_status] || 0)) {
      prev.completion_status = g.completion_status;
    }
    if (g.favorite) prev.favorite = g.favorite;
    if ((g.user_rating || 0) > (prev.user_rating || 0)) prev.user_rating = g.user_rating;
    if (g.tag_ids?.length) {
      prev.tag_ids = [...new Set([...(prev.tag_ids ?? []), ...g.tag_ids])];
    }
    for (const f of GAPS) prev[f] = prev[f] || g[f];
  }
  return out;
}

// The list every Backlog surface should derive from: copies merged unless the
// user turned the app-wide "merge duplicates" display setting off.
export function backlogPool(games, display = {}) {
  return display.merge_duplicates !== false ? mergeCopies(games) : games;
}

// ---- Amnesty: taking MANY games off the pile at once ---------------------
//
// Same write as the single-game "take it off the pile" (`completion_status`),
// same two verdicts — this only decides which games, and what it would take to
// put them back.
//
// The undo is the reason this is derived rather than inline: the games did not
// all hold the same status before. Most are "unset", but the ones the user had
// started are "plan" or "playing", and restoring the whole selection to one
// value would quietly rewrite the second group while calling itself an undo.
// So the plan carries one group per previous status, each restorable in a
// single bulk call.
//
// A merged tile is ONE game with several rows, so `ids`/`count` stay what the
// user picked and sees, `writes` is every row behind them (the app-wide rule: a
// write to a tile goes to all its copies), and the undo groups read each row's
// OWN status — never the tile's, which is the strongest of the copies and
// would put "plan" back on an untouched row that never held it.
export function amnestyPlan(games, ids, status) {
  const byId = new Map((games || []).map((g) => [g.id, g]));
  const chosen = [];
  const seen = new Set();
  for (const raw of ids || []) {
    const id = Number(raw);
    // The count is what the confirm dialog shows the user before an irreversible
    // write, so a duplicate or a stale id may never inflate it.
    if (seen.has(id) || !byId.has(id)) continue;
    seen.add(id);
    chosen.push(byId.get(id));
  }
  const groups = new Map();
  const writes = [];
  for (const g of chosen) {
    for (const id of g._ids ?? [g.id]) {
      writes.push(id);
      const was = (g._statuses ? g._statuses[id] : g.completion_status) || "unset";
      if (was === status) continue;            // nothing to put back
      if (!groups.has(was)) groups.set(was, []);
      groups.get(was).push(id);
    }
  }
  return {
    ids: chosen.map((g) => g.id),
    writes,
    titles: chosen.map((g) => g.title),
    count: chosen.length,
    restore: [...groups.entries()].map(([s, gids]) => ({ status: s, ids: gids })),
  };
}
