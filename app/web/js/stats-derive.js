// Pure, dependency-free derivations for the cinematic Stats page — Node-testable
// like recommend.js / pick.js / smart-collections.js. Turns the raw games list
// into "the shape of your library": most-played, hours-by-genre, the taste
// fingerprint and the critically-acclaimed shelf. Everything returns REAL game
// objects so the view can paint REAL cover art (the design rule: art over
// charts), not gradients.

import { effectiveSecs, finishedGame, lastPlayedMax } from "./game-signals.js";
import { topGenres } from "./recommend.js";
import { isCustomSource } from "./labels.js";

function jsonList(g, field) {
  try { const a = JSON.parse(g[field] || "[]"); return Array.isArray(a) ? a : []; }
  catch { return []; }
}

export function genreList(g) { return jsonList(g, "genres").map((x) => String(x)); }

// Re-exported under this module's historical name (one source: game-signals.js).
export const effSecs = effectiveSecs;

/* ── how long something lasted, in words ─────────────────────────────────
   Whole MINUTES first, then split: splitting first and rounding the remainder
   is how 7170 s (119.5 min) printed "1 h 60 min" and 3570 s "60 min". The deck
   has one of these (the rhythm strip, the year squares, the longest sitting);
   text.js's formatPlaytime is the app-wide one but prints "2 h 0 min" on the
   hour and has no words for a day with nothing on it. */
export function clockHM(secs) {
  const mins = Math.round((Number(secs) || 0) / 60);
  return { h: Math.floor(mins / 60), m: mins % 60 };
}

export function spent(secs) {
  if (!(Number(secs) > 0)) return "nothing played";
  const { h, m } = clockHM(Math.max(60, Number(secs)));    // a few seconds is still "1 min"
  return h ? `${h} h${m ? ` ${m} min` : ""}` : `${m} min`;
}

/* "today" / "yesterday" / "17 days ago" / "11 mo ago" — by the CALENDAR.
   Counting 24-hour blocks made last night "today" every morning, and dividing
   days by 30 rounded 350-364 days to "12 mo ago". Days compare local dates;
   months compare calendar months, less one while this month's day is not yet
   reached. */
export function relDays(iso, now = Date.now()) {
  if (!iso) return null;
  const then = new Date(iso), today = new Date(now);
  if (!Number.isFinite(then.getTime())) return null;
  const midday = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate(), 12);
  const days = Math.round((midday(today) - midday(then)) / DAY_MS);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  if (days < 30) return `${days} days ago`;
  const months = (today.getFullYear() - then.getFullYear()) * 12
    + today.getMonth() - then.getMonth()
    - (today.getDate() < then.getDate() ? 1 : 0);
  if (months < 12) return `${Math.max(1, months)} mo ago`;
  return `${Math.floor(months / 12)} yr ago`;
}

// How many STORES a library spans — the sidebar's "Launchers", not "My
// folders": a scanned folder and the games you added by hand are your own, not
// a store (`labels.js` isCustomSource is what tells a folder source; nav.js
// draws the same line). "Across 7 stores" counted both on a 5-store library.
export function storeCount(games) {
  return new Set((games || []).map((g) => g && g.provider)
    .filter((p) => p && p !== "manual" && !isCustomSource(p))).size;
}

// 0–100 quality score: a hand rating (0–5 → ×20) wins, else IGDB/critic score.
export function score100(g) {
  return Math.max((Number(g.user_rating) || 0) * 20,
                  Number(g.rating) || 0, Number(g.critics_rating) || 0);
}

// ── the rhythm strip ────────────────────────────────────────────────────
// compute_stats' `daily` is one entry per day you actually played. Turn it
// into at most `maxBars` evenly-sized buckets covering the whole history —
// including the quiet days, because the gaps ARE the rhythm. Each bucket
// carries a human label so hovering a bar can say what it is (round 6 feedback:
// "the shape is beautiful but unreadable in numbers").
const DAY_MS = 86400000;
const MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                      "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function dayLabel(iso) {
  const d = new Date(`${iso}T12:00:00`);       // midday: never trips a DST edge
  return Number.isFinite(d.getTime())
    ? `${["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][d.getDay()]} `
      + `${d.getDate()} ${MONTHS_SHORT[d.getMonth()]}` : iso;
}

function shortLabel(iso) {
  const d = new Date(`${iso}T12:00:00`);
  return Number.isFinite(d.getTime())
    ? `${d.getDate()} ${MONTHS_SHORT[d.getMonth()]}` : iso;
}

// `localIso` (below, hoisted) and not a UTC slice: the walk starts from a LOCAL
// midday stamp, so converting it back through toISOString() lands on the
// previous calendar day for anyone east of UTC+12 — every bucket then looks up
// a key `daily` doesn't have and the whole strip reads flat zero. Same local
// rule as `yearGrid` and the server's `_local_day`; there is no second one.
export function rhythmBars(daily, { maxBars = 30 } = {}) {
  const days = (daily || []).filter((d) => d && d.date);
  if (!days.length) return [];
  const stamps = days.map((d) => Date.parse(`${d.date}T12:00:00`))
    .filter(Number.isFinite);
  if (!stamps.length) return [];
  const first = Math.min(...stamps), last = Math.max(...stamps);
  const span = Math.round((last - first) / DAY_MS) + 1;
  const size = Math.max(1, Math.ceil(span / maxBars));
  const byDay = new Map(days.map((d) => [d.date, d.secs || 0]));
  const bars = [];
  for (let start = 0; start < span; start += size) {
    let secs = 0;
    for (let k = 0; k < size && start + k < span; k++) {
      secs += byDay.get(localIso(new Date(first + (start + k) * DAY_MS))) || 0;
    }
    const from = localIso(new Date(first + start * DAY_MS));
    const toIdx = Math.min(start + size - 1, span - 1);
    const to = localIso(new Date(first + toIdx * DAY_MS));
    bars.push({ from, to, secs,
                label: size === 1 ? dayLabel(from)
                  : `${shortLabel(from)} – ${shortLabel(to)}` });
  }
  return bars;
}

/* ── the year grid (w3-heatmap) ──────────────────────────────────────────
   One square per calendar day for the last `weeks` weeks: columns are weeks,
   rows are weekdays (Monday at the top). `daily` only carries the days you
   actually played, so every quiet day in between is INVENTED here — the gaps
   are most of the picture.

   The heat level is a quartile of the days you PLAYED, never a fraction of the
   busiest one: a single 14-hour Sunday would otherwise paint a whole year of
   two-hour evenings in the palest shade there is.

   Local dates throughout — a UTC slice would file a late evening under the
   previous day, the same bug `_local_day` fixes on the server. `localIso` is
   the one day rule this module has; `rhythmBars` above uses it too. */
function localIso(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`
    + `-${String(d.getDate()).padStart(2, "0")}`;
}

export function yearGrid(daily, { end = Date.now(), weeks = 53 } = {}) {
  const byDay = new Map((daily || []).filter((d) => d && d.date)
    .map((d) => [d.date, Number(d.secs) || 0]));
  const today = new Date(end);
  today.setHours(12, 0, 0, 0);          // midday: adding whole days never trips DST
  const todayIso = localIso(today);
  // The day the record STARTS. Everything before it is "orbit wasn't counting
  // yet", which is not the same statement as "you played nothing" — and on a
  // young install that is most of the grid (measured on a real library: most
  // of the 371 squares). A day-grid that says you played nothing for months is a
  // confident picture drawn on absent data, which is worse than no picture.
  const since = [...byDay.keys()].sort()[0] || null;
  // walk on to the Sunday that closes this week, so the LAST column is the
  // current one and every column holds a full Mon–Sun
  const toSunday = 6 - ((today.getDay() + 6) % 7);
  const last = today.getTime() + toSunday * DAY_MS;
  const cells = [];
  for (let i = weeks * 7 - 1; i >= 0; i--) {
    const d = new Date(last - i * DAY_MS);
    const date = localIso(d);
    cells.push({ date, secs: byDay.get(date) || 0, future: date > todayIso,
                 before: since ? date < since : true, label: dayLabel(date) });
  }
  const played = cells.filter((c) => c.secs > 0).map((c) => c.secs)
    .sort((a, b) => a - b);
  const at = (p) => played[Math.min(played.length - 1,
                                    Math.floor(played.length * p))];
  // "one shade darker for every quartile you beat" — comparing with `>` (not
  // `<` against the boundary) is what keeps a run of identical days on ONE
  // shade instead of splitting ties across two.
  const cuts = [at(0.25), at(0.5), at(0.75)];
  for (const c of cells) {
    c.level = c.secs <= 0 ? 0
      : 1 + cuts.reduce((n, cut) => n + (c.secs > cut ? 1 : 0), 0);
  }
  const columns = [];
  for (let w = 0; w < weeks; w++) columns.push(cells.slice(w * 7, w * 7 + 7));
  const months = [];
  columns.forEach((col, i) => {
    const m = Number(col[0].date.slice(5, 7)) - 1;
    if (!months.length || months[months.length - 1].month !== m) {
      months.push({ col: i, month: m, label: MONTHS_SHORT[m] });
    }
  });
  // The grid opens on a Monday 52 weeks back, so its first column is often the
  // tail of a month: "Oct" one 14.9px column before "Nov", the two words
  // printed over each other. A label needs three columns of its own (a 6px
  // square at the narrowest window); a stub month too short for that goes
  // unlabelled — only the first can be, every later month spans four weeks.
  if (months.length > 1 && months[1].col - months[0].col < 3) months.shift();
  return {
    columns, months, since,
    activeDays: cells.filter((c) => c.secs > 0).length,
    secs: cells.reduce((n, c) => n + c.secs, 0),
    best: cells.reduce((a, c) => (c.secs > a.secs ? c : a), cells[0]),
  };
}

/* ── how long a sitting actually is (w3-session-shape) ───────────────────
   `session_lengths` is one entry per timed session ({ secs, game_id }).
   Bucketed into five human bands — the approved question was "am I a
   45-minute player or a 4-hour one", so the bands are the answer's units and
   not a computed histogram whose edges mean nothing. */
export const SESSION_BANDS = [
  { label: "under 30 min", max: 30 * 60 },
  { label: "30–60 min", max: 60 * 60 },
  { label: "1–2 hours", max: 2 * 3600 },
  { label: "2–4 hours", max: 4 * 3600 },
  { label: "4 hours or more", max: Infinity },
];

export function sessionShape(sessions) {
  const list = (sessions || [])
    .map((s) => ({ secs: Number(s && s.secs) || 0,
                   gameId: s && (s.game_id != null ? s.game_id : s.gameId) }))
    .filter((s) => s.secs > 0);
  if (!list.length) return null;
  const bands = SESSION_BANDS.map((b) => ({ label: b.label, count: 0, pct: 0 }));
  for (const s of list) {
    bands[SESSION_BANDS.findIndex((b) => s.secs < b.max)].count += 1;
  }
  for (const b of bands) b.pct = Math.round((b.count / list.length) * 100);
  const secs = list.map((s) => s.secs).sort((a, b) => a - b);
  const mid = secs.length >> 1;
  const typical = bands.reduce((a, b) => (b.count > a.count ? b : a), bands[0]);
  return {
    bands,
    total: list.length,
    median: secs.length % 2 ? secs[mid]
      : Math.round((secs[mid - 1] + secs[mid]) / 2),
    typical,
    // `typical` is the LARGEST band, which is not the same claim as "most of
    // them": e.g. under-30-min with 24 of 60 sittings (40%). The view may say
    // "mostly" only when this is true, and "most often" otherwise.
    majority: typical.count * 2 > list.length,
    longest: list.reduce((a, s) => (s.secs > a.secs ? s : a), list[0]),
  };
}

// Most-played games (real playtime > 0), highest first.
export function mostPlayed(games, n = 6) {
  return games.filter((g) => effSecs(g) > 0)
    .sort((a, b) => effSecs(b) - effSecs(a)).slice(0, n);
}

// Hours grouped by genre → [{ name, secs, games, top, pct }] highest-hours first.
// `top` is the single most-played game in that genre (its cover fronts the card
// and links through). Only genres with tracked hours are returned.
// `pct` is that genre's share of ALL your hours — every hour of every game in
// `games`, each counted once. It used to be a share of the RETURNED rows'
// summed hours, where a game tagged with three genres counts three times: one
// library's Strategy read "22% of your time" over more than half its hours. Shares of
// one total can add up past 100 — a Terraria hour is Adventure AND Sandbox —
// and that is the honest picture, not a bug to normalise away.
export function genresByTime(games, n = 6) {
  const by = new Map();
  let all = 0;
  for (const g of games) {
    all += effSecs(g);
    const s = effSecs(g);
    for (const name of genreList(g)) {
      let e = by.get(name);
      if (!e) { e = { name, secs: 0, count: 0, cands: [] }; by.set(name, e); }
      e.secs += s;
      e.count += 1;
      if (s > 0) e.cands.push(g);
    }
  }
  const rows = [...by.values()].filter((e) => e.secs > 0)
    .sort((a, b) => b.secs - a.secs || b.count - a.count || a.name.localeCompare(b.name))
    .slice(0, n);
  // Assign a DISTINCT top game per genre so the cards don't all show the same cover
  // (a broadly-tagged favourite otherwise tops every genre). Fall back to the true
  // top when every candidate is already claimed by a higher-ranked genre.
  const used = new Set();
  for (const e of rows) {
    e.cands.sort((a, b) => effSecs(b) - effSecs(a));
    e.top = e.cands.find((g) => !used.has(g.id)) || e.cands[0] || null;
    if (e.top) used.add(e.top.id);
  }
  return rows.map((r) => ({ name: r.name, secs: r.secs, games: r.count,
                            top: r.top, pct: Math.round((r.secs / (all || 1)) * 100) }));
}

// Critically acclaimed = the best-reviewed games you own, best first.
export function acclaimed(games, n = 12) {
  return games.filter((g) => score100(g) > 0)
    .sort((a, b) => score100(b) - score100(a)
      || String(a.sort_title || a.title || "").localeCompare(String(b.sort_title || b.title || "")))
    .slice(0, n);
}

// The genre you've sunk the most HOURS into ("your signature") — the app's one
// answer to that question, `recommend.topGenres`, which Home's "Because you
// like…" and the mood chips read too. Falls back to the genre you OWN the most
// of when nothing has been played or rated yet.
export function signatureGenre(games) {
  const fav = topGenres(games)[0];
  if (fav) return fav;
  const by = new Map();
  for (const g of games)
    for (const name of genreList(g)) by.set(name, (by.get(name) || 0) + 1);
  let best = null;
  for (const [name, count] of by) if (!best || count > best.count) best = { name, count };
  return best ? best.name : null;
}

// Whole-number "days lived in other worlds" from a seconds total.
export function daysPlayed(secs) { return Math.round((Number(secs) || 0) / 86400); }

/* ── Playstyle radar + fingerprint (the all-time Stats scrollytelling page) ── */

function themeList(g) { return jsonList(g, "themes").map((x) => String(x)); }

// The six fixed "how you play" axes the hexagon radar plots.
const PLAYSTYLE_AXES = ["Action", "Strategy", "Story", "Competitive", "Co-op", "Explore"];
export const AXIS_TOKENS = {
  Action: ["shooter", "fighting", "hack", "beat 'em", "platform", "arcade", "action"],
  Strategy: ["strategy", "tactical", "rts", "turn-based", "moba", "tower defense", "4x", "management", "builder", "simulator"],
  Story: ["role-playing", "rpg", "adventure", "visual novel", "narrative", "story", "drama"],
  Competitive: ["pvp", "competitive", "versus", "esport", "battle royale", "ranked", "fighting"],
  "Co-op": ["co-op", "cooperative", "mmo", "online co-op", "split screen", "multiplayer"],
  Explore: ["open world", "sandbox", "survival", "exploration", "metroidvania", "roguelike"],
};

/* Four of the six axes are GENRES — the words above really do appear in
   `genres` and `themes`. Two of them are not: "Co-op" and "Competitive" are
   game MODES, and IGDB keeps modes out of both those fields. Measured on a
   real library of a few hundred games: the genre vocabulary is 22 words
   long and the theme vocabulary 21, and not ONE of `co-op`, `cooperative`,
   `mmo`, `multiplayer`, `split screen`, `pvp`, `competitive`, `versus`,
   `esport`, `battle royale` or `ranked` occurs in either. So the Co-op axis
   scored a structural, permanent **0** — one vertex of the hexagon collapsed on
   a library holding hundreds of hours of Terraria and Factorio and dozens of
   Deep Rock Galactic — and "Competitive" only ever meant "owns a game with the
   Fighting genre": Battlefield 1, Gwent: The Witcher Card Game and Sea of
   Thieves all scored zero on it.

   The `multiplayer` fallback could not save either one. That column's whole
   domain is `lan | lan_online | online | none | unknown`
   (`app/metadata/igdb.py` `derive_multiplayer`) — it can never contain the
   strings "co-op", "coop", "cooperative", "pvp", "versus" or "competitive", so
   both of those tests were unreachable from the day they were written.

   The two mode axes therefore read the fields that DO carry a mode:
   · `keywords` — where IGDB files "online co-op", "pvp", "esports", "ranked
     match", "multiplayer online battle arena" (most games in a real library
     have it);
   · `multiplayer` mapped to its real domain — `lan`/`lan_online` IS
     `multiplayer_modes.lancoop`, i.e. genuinely co-op, so it counts. Plain
     `online` does not: it also comes from onlinemax>1 and the MULTI/MMO/
     BATTLE_ROYALE modes, so it cannot tell a co-op night from a ranked one.

   The four genre axes deliberately do NOT read keywords. That vocabulary is
   1375 words of noise ("available on - apple arcade", "arcade cabinet", "the
   game awards - best action game - nominee", "martial arts" — which contains
   "rts") and letting it near a substring match moved Balatro and Stardew Valley
   onto Action. Their scores are bit-identical before and after this change. */
export const AXIS_KEYWORDS = {
  Competitive: ["pvp", "competit", "esport", "ranked", "battle royale", "battle arena"],
  "Co-op": ["co-op", "cooperative", "split screen"],
};
const LAN_COOP = new Set(["lan", "lan_online"]);   // igdb multiplayer_modes.lancoop

// Does this game lean on this axis? THE one rule — the radar scores with it and
// the Stats view picks "the games that shaped it" with it, so the covers under
// the hexagon can never disagree with the hexagon.
export function axisHit(g, axis) {
  const tags = [...genreList(g), ...themeList(g)].map((x) => x.toLowerCase());
  if ((AXIS_TOKENS[axis] || []).some((tk) => tags.some((t) => t.includes(tk)))) return true;
  const kws = AXIS_KEYWORDS[axis];
  if (!kws) return false;
  const words = jsonList(g, "keywords").map((x) => String(x).toLowerCase());
  return kws.some((tk) => words.some((w) => w.includes(tk)))
    || (axis === "Co-op" && LAN_COOP.has(String(g.multiplayer || "").toLowerCase()));
}

// Hours-weighted score (0–100, normalized to the strongest axis) for each of the six
// playstyle axes. Falls back to per-game COUNT weighting when nothing has been played
// yet, so the radar is never empty.
export function playstyleAxes(games) {
  const raw = Object.fromEntries(PLAYSTYLE_AXES.map((a) => [a, 0]));
  for (const g of games) {
    const secs = effSecs(g);
    const w = secs > 0 ? secs : 1;
    for (const axis of PLAYSTYLE_AXES) if (axisHit(g, axis)) raw[axis] += w;
  }
  const max = Math.max(...PLAYSTYLE_AXES.map((a) => raw[a]), 1);
  return PLAYSTYLE_AXES.map((axis) => ({ axis, score: Math.round((raw[axis] / max) * 100) }));
}

const STYLE_WORD = { Story: "Story-driven", Explore: "Explorer", Action: "Action-first",
  Strategy: "Strategist", Competitive: "Competitor", "Co-op": "Co-op" };
const STYLE_PREFIX = { Strategy: "Methodical", Explore: "Curious", Story: "Patient",
  Action: "Restless", Competitive: "Ruthless", "Co-op": "Sociable" };

// "A methodical Story-driven Explorer" — the PlayStation-style verdict from the top two axes.
export function gamingStyleVerdict(axes) {
  const sorted = [...axes].sort((a, b) => b.score - a.score);
  const a = sorted[0] && sorted[0].axis, b = sorted[1] && sorted[1].axis;
  // No axis scored at all — a library with no genres, or no library. The sort
  // of six equal zeroes is just the declaration order, so this used to hand
  // back "Methodical Action-first Strategist player": a confident verdict about
  // a player we know nothing about. `playstyleAxes` normalizes to the strongest
  // axis, so a top score of 0 means every axis is 0 and nothing else.
  if (!a || !sorted[0].score) return "An all-rounder";
  const prefix = STYLE_PREFIX[b] || STYLE_PREFIX[a] || "A versatile";
  const lead = STYLE_WORD[a] || a;
  const noun = b === "Explore" ? "Explorer"
    : (STYLE_WORD[b] && b !== a) ? STYLE_WORD[b].replace(/-(first|driven)$/, "") + " player"
    : "player";
  return `${prefix} ${lead} ${noun}`.replace(/\s+/g, " ").trim();
}

// The lowest-scored game you still sank real hours into (≥ ~8h) — your "guilty pleasure".
export function guiltyPleasure(games, minSecs = 8 * 3600) {
  return games
    .filter((g) => effSecs(g) >= minSecs && score100(g) > 0)
    .sort((a, b) => score100(a) - score100(b) || effSecs(b) - effSecs(a))[0] || null;
}

/**
 * The game that actually anchored your longest streak.
 *
 * The rhythm chapter paints this game's cover under a medal reading LONGEST
 * STREAK and says "Anchored by <title>". It used to answer a different question
 * entirely — "the most-played of the games you've played at all" — which on a
 * real library named the all-time favourite for a streak that can hold not one
 * second of it, because a run of days can be made of other games entirely.
 * "Most played of all time" already has its own chapter; this one is about a
 * week.
 *
 * The per-session attribution the old comment deferred to a backend follow-up
 * is no longer needed: `session_lengths` has carried `day` and `game_id` since
 * the year image shipped, so the honest answer is a pure function of a payload
 * the deck already holds. Find the longest run of consecutive days, then the
 * game that turned up on the most of them — ties to the one you spent longest
 * on inside the run.
 *
 * `sessions` is optional and the old approximation is still the fallback, for
 * the offline case and for a library whose whole history is account-synced
 * (Steam hours, no orbit-timed sittings): with nothing to attribute, "the one
 * you keep coming back to" is the best guess there is.
 *
 * @param sessions compute_stats' `session_lengths` ({ secs, game_id, day })
 */
const nextDay = (iso) => localIso(new Date(Date.parse(`${iso}T12:00:00`) + DAY_MS));

export function streakAnchor(games, sessions) {
  const list = games || [];
  const rows = (sessions || []).filter((s) => s && s.day && Number(s.secs) > 0);
  const days = [...new Set(rows.map((s) => s.day))].sort();
  let best = [], run = [];
  for (const d of days) {
    run = run.length && nextDay(run[run.length - 1]) === d ? [...run, d] : [d];
    if (run.length > best.length) best = run;
  }
  if (best.length) {
    const inRun = new Set(best);
    const by = new Map();
    for (const s of rows) {
      if (!inRun.has(s.day)) continue;
      const id = s.game_id != null ? s.game_id : s.gameId;
      if (id == null) continue;
      const e = by.get(id) || { days: new Set(), secs: 0 };
      e.days.add(s.day);
      e.secs += Number(s.secs) || 0;
      by.set(id, e);
    }
    // Every game of the run, best first — and the first one you can still see.
    // The winner may be hidden or gone; the medal then goes to the next game
    // that was actually THERE, not to the most-played game of all time, which
    // may not have been played once in that week.
    const ranked = [...by.entries()].sort(([, a], [, b]) =>
      b.days.size - a.days.size || b.secs - a.secs);
    for (const [id] of ranked) {
      const g = list.find((x) => x.id === id);
      if (g) return g;
    }
  }
  const recent = list.filter((g) => lastPlayedMax(g) && effSecs(g) > 0)
    .sort((a, b) => effSecs(b) - effSecs(a));
  return recent[0] || mostPlayed(list, 1)[0] || null;
}

/* ── the year, as one shareable picture (w3-year-image) ──────────────────
   `yearStory` is the whole poster in one object: every panel names a media
   PATH, never a colour or a shape, because the server that paints the PNG
   only ever draws your own artwork. It is here — not in the view and not in
   Python — because these are the same numbers the Stats deck is already
   showing, and a second implementation of "your most played" would be the
   fifth playtime formatter all over again. */

const MONTHS_LONG = ["January", "February", "March", "April", "May", "June",
                     "July", "August", "September", "October", "November",
                     "December"];
const p2 = (n) => String(n).padStart(2, "0");

/**
 * The fullest month of the last year: how long, over how many days, and the
 * game that made it.
 *
 * Returns null rather than a weak claim. "Your biggest month" out of a single
 * month of history is not a fact about the year, it is the only row there is;
 * and a winner under an hour is a headline about an evening.
 *
 * @param daily    compute_stats' one-entry-per-played-day list
 * @param sessions compute_stats' `session_lengths` ({ secs, game_id, day })
 */
export function biggestMonth(daily, sessions = [],
                             { end = Date.now(), months = 12 } = {}) {
  const now = new Date(end);
  const from = new Date(now.getFullYear(), now.getMonth() - (months - 1), 1);
  const floor = `${from.getFullYear()}-${p2(from.getMonth() + 1)}`;
  const ceil = `${now.getFullYear()}-${p2(now.getMonth() + 1)}`;
  const secsBy = new Map(), daysBy = new Map();
  for (const d of daily || []) {
    const secs = Number(d && d.secs) || 0;
    if (!d || !d.date || secs <= 0) continue;
    const m = String(d.date).slice(0, 7);
    if (m < floor || m > ceil) continue;
    secsBy.set(m, (secsBy.get(m) || 0) + secs);
    daysBy.set(m, (daysBy.get(m) || 0) + 1);
  }
  if (secsBy.size < 2) return null;
  let month = null, secs = 0;
  for (const [m, n] of secsBy) {
    // ties go to the later month — the more recent one is the one you remember
    if (n > secs || (n === secs && m > month)) { month = m; secs = n; }
  }
  if (secs < 3600) return null;
  const byGame = new Map();
  for (const s of sessions || []) {
    const id = s && (s.game_id != null ? s.game_id : s.gameId);
    const n = Number(s && s.secs) || 0;
    if (id == null || n <= 0 || String((s && s.day) || "").slice(0, 7) !== month)
      continue;
    byGame.set(id, (byGame.get(id) || 0) + n);
  }
  let gameId = null, gameSecs = 0;
  for (const [id, n] of byGame) if (n > gameSecs) { gameId = id; gameSecs = n; }
  return { month, label: MONTHS_LONG[Number(month.slice(5, 7)) - 1],
           year: Number(month.slice(0, 4)), secs, days: daysBy.get(month) || 0,
           gameId, gameSecs };
}

// One game as the poster needs it: a name and three art paths, each falling
// back to the other so a game with only a cover still fills a full-bleed band.
const storyArt = (g) => ({
  title: g.title || "",
  cover: g.cover_path || g.background_path || "",
  art: g.background_path || g.cover_path || "",
  logo: g.logo_path || "",
});

/**
 * Everything the year image paints, derived from the same two payloads the
 * Stats deck already has. Null when you have played nothing at all — a poster
 * about no games is not a poster.
 *
 * Every section is optional and simply absent when it would be a heading over
 * a gap: no second month of history means no "biggest month" band, and fewer
 * than three finished games with art means no "what you finished" wall.
 */
export function yearStory(games, stats, { now = Date.now(), top = 5,
                                          finished = 12 } = {}) {
  const list = (games || []).filter((g) => g && !g.hidden);
  const t = (stats && stats.totals) || {};
  const daily = (stats && stats.daily) || [];
  const ranked = mostPlayed(list, top);
  if (!ranked.length) return null;
  const grid = yearGrid(daily, { end: now });
  const month = biggestMonth(daily, (stats && stats.session_lengths) || [],
                             { end: now });
  const byId = new Map(list.map((g) => [g.id, g]));
  const monthGame = month && month.gameId != null ? byId.get(month.gameId) : null;
  // Most recently played first: "what you finished" reads as a year in order,
  // and the games you closed last month are the ones you'd point at.
  const done = list.filter(finishedGame).sort((a, b) =>
    String(lastPlayedMax(b) || "").localeCompare(String(lastPlayedMax(a) || ""))
    || effSecs(b) - effSecs(a));
  const doneArt = done.filter((g) => g.cover_path || g.background_path)
    .slice(0, finished);
  return {
    year: new Date(now).getFullYear(),
    hours: Math.round((Number(t.playtime_secs) || 0) / 3600),
    games: Number(t.games) || list.length,
    days: grid.activeDays,
    style: gamingStyleVerdict(playstyleAxes(list)),
    genre: signatureGenre(list),
    top: ranked.map((g) => ({ ...storyArt(g),
                              hours: Math.round(effSecs(g) / 3600) })),
    month: month ? { label: month.label, year: month.year, days: month.days,
                     hours: Math.round(month.secs / 3600),
                     game: monthGame ? storyArt(monthGame) : null } : null,
    finished: doneArt.length >= 3
      ? { count: done.length, games: doneArt.map(storyArt) } : null,
  };
}
