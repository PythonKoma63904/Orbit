// Unit tests for app/web/js/stats-derive.js (the cinematic Stats page's pure
// data layer). Run directly: `node tests/js/stats-derive.test.mjs`, or via pytest
// (test_stats_derive_js.py). No imports in the module, so it loads straight off
// disk — no data: URL rewrite needed (cf. pick.test.mjs which has to).
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const mod = await import(pathToFileURL(
  join(here, "../../app/web/js/stats-derive.js")).href);
const { effSecs, score100, mostPlayed, genresByTime,
        acclaimed, signatureGenre,
        daysPlayed, genreList, playstyleAxes, gamingStyleVerdict,
        guiltyPleasure, streakAnchor, rhythmBars,
        yearGrid, sessionShape, biggestMonth, yearStory, axisHit,
        spent, clockHM, relDays, storeCount } = mod;

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const H = 3600;
const GAMES = [
  { id: 1, title: "Terraria", provider: "steam", total_playtime_secs: 100 * H,
    account_playtime_secs: 60 * H, genres: '["Adventure","Sandbox"]',
    rating: 83, cover_path: "a.jpg" },                               // eff 100h
  { id: 2, title: "Witcher 3", provider: "gog", total_playtime_secs: 10 * H,
    account_playtime_secs: 40 * H, genres: '["Role-playing (RPG)"]',
    user_rating: 5, rating: 92 },                                    // eff 40h
  { id: 3, title: "Disco Elysium", provider: "steam", total_playtime_secs: 0,
    account_playtime_secs: 0, genres: '["Role-playing (RPG)"]',
    rating: 91 },                                                    // unplayed, acclaimed
  { id: 4, title: "Hades", provider: "epic", total_playtime_secs: 5 * H,
    genres: '["Adventure","Indie"]', rating: 93 },                   // eff 5h
  { id: 5, title: "Unrated Filler", provider: "steam", total_playtime_secs: 0,
    genres: '["Indie"]' },                                           // no score, unplayed
];

t("effSecs takes MAX(local, account) — never sums (no double count)", () => {
  assert.equal(effSecs(GAMES[0]), 100 * H);   // local 100 > account 60
  assert.equal(effSecs(GAMES[1]), 40 * H);    // account 40 > local 10
  assert.equal(effSecs({}), 0);
});

t("score100: hand rating (×20) beats critic score", () => {
  assert.equal(score100({ user_rating: 5, rating: 80 }), 100);
  assert.equal(score100({ rating: 91 }), 91);
  assert.equal(score100({}), 0);
});

t("mostPlayed ranks by real playtime, drops zero-played", () => {
  const top = mostPlayed(GAMES);
  assert.deepEqual(top.map((g) => g.id), [1, 2, 4]);   // 100h, 40h, 5h
});

t("genresByTime: hours per genre, top game, and each genre's share of ALL tracked hours", () => {
  const rows = genresByTime(GAMES, 6);
  const rpg = rows.find((r) => /rpg|role/i.test(r.name));
  assert.equal(rpg.secs, 40 * H);             // only Witcher 3 has RPG hours
  assert.equal(rpg.games, 2);                 // Witcher 3 + Disco Elysium own it
  assert.equal(rpg.top.id, 2);                // most-played RPG fronts the band
  const sandbox = rows.find((r) => r.name === "Sandbox");
  assert.equal(sandbox.top.id, 1);            // Terraria
  // genres with zero tracked hours never appear (pure "Indie" filler is dropped
  // unless an Indie game has hours — Hades does, so Indie shows with 5h)
  assert.ok(rows.every((r) => r.secs > 0));
  // "N% of your time" is a share of everything played (145 h here), never of
  // the top-six genres' summed hours. On a real library a genre holding well
  // over half of all hours read barely a fifth, because a game is counted
  // once per genre in that sum. Shares of one total may pass 100 together —
  // a Terraria hour is Adventure AND Sandbox — and that is the honest picture.
  const adv = rows.find((r) => r.name === "Adventure");
  assert.equal(adv.secs, 105 * H);            // Terraria 100 + Hades 5
  assert.equal(adv.pct, 72);                  // 105 of 145
  assert.equal(sandbox.pct, 69);              // 100 of 145
  assert.equal(rpg.pct, 28);                  // 40 of 145
  assert.ok(rows.reduce((n, r) => n + r.pct, 0) > 100);
  // the share does not depend on how many genres were asked for
  assert.equal(genresByTime(GAMES, 1)[0].pct, 72);
});

t("storeCount counts the stores, not the user's own folders or hand-added games", () => {
  // the sidebar's split: Launchers vs My folders (`manual` + folder sources)
  const games = ["steam", "steam", "gog", "manual", "folder-0123abcd", "epic"]
    .map((provider, id) => ({ id, provider }));
  assert.equal(storeCount(games), 3);
  assert.equal(storeCount([]), 0);
});

t("acclaimed: best-reviewed owned games, best first, drops unrated", () => {
  const list = acclaimed(GAMES);
  assert.equal(list[0].id, 2);                // user_rating 5 → 100
  assert.ok(!list.some((g) => g.id === 5));   // unrated filler excluded
  // descending score
  for (let i = 1; i < list.length; i++)
    assert.ok(score100(list[i - 1]) >= score100(list[i]));
});

t("signatureGenre = most HOURS (recommend.topGenres); falls back to most-owned", () => {
  assert.equal(signatureGenre(GAMES), "Adventure");   // 105h (Terraria+Hades)
  const cold = [{ genres: '["Puzzle"]' }, { genres: '["Puzzle"]' }, { genres: '["RPG"]' }];
  assert.equal(signatureGenre(cold), "Puzzle");       // no hours → most owned
  assert.equal(signatureGenre([]), null);
  // three short Indie games against one long Strategy one: the HOURS win —
  // the rule Home's "Because you like…" and the mood chips read too
  const lib = [
    { genres: '["Indie"]', total_playtime_secs: 1 * H },
    { genres: '["Indie"]', total_playtime_secs: 1 * H },
    { genres: '["Indie"]', total_playtime_secs: 1 * H },
    { genres: '["Strategy"]', total_playtime_secs: 50 * H },
  ];
  assert.equal(signatureGenre(lib), "Strategy");
});

t("daysPlayed rounds seconds to whole days; genreList is safe", () => {
  assert.equal(daysPlayed(2 * 86400 + 100), 2);
  assert.equal(daysPlayed(undefined), 0);
  assert.deepEqual(genreList({ genres: '["A","B"]' }), ["A", "B"]);
  assert.deepEqual(genreList({ genres: "not json" }), []);
});

t("empty library → everything empty, never throws", () => {
  assert.deepEqual(mostPlayed([]), []);
  assert.deepEqual(genresByTime([]), []);
  assert.deepEqual(acclaimed([]), []);
});

t("playstyleAxes: 6 fixed axes, 0..100, normalized; never empty", () => {
  const axes = playstyleAxes(GAMES);
  assert.equal(axes.length, 6);
  assert.deepEqual(axes.map((a) => a.axis),
    ["Action", "Strategy", "Story", "Competitive", "Co-op", "Explore"]);
  assert.ok(axes.every((a) => a.score >= 0 && a.score <= 100));
  // Adventure/RPG hours dominate → Story is the strongest axis (normalized to 100)
  assert.equal(axes.find((a) => a.axis === "Story").score, 100);
  // a never-played, count-only library still yields signal (no division by zero)
  const cold = playstyleAxes([{ genres: '["Strategy"]', total_playtime_secs: 0 }]);
  assert.equal(cold.find((a) => a.axis === "Strategy").score, 100);
});

t("playstyleAxes: Co-op and Competitive read the fields that carry a MODE", () => {
  // IGDB keeps game modes out of genres and themes. Across a real library of
  // a few hundred games not one genre or theme contains "co-op", "pvp",
  // "esport" or "ranked" (only a couple of dozen distinct words each), so
  // both axes were dead: Co-op a structural 0, Competitive = "owns a Fighting
  // game". A mode lives in `keywords`, and LAN co-op lives in `multiplayer` —
  // where `lan`/`lan_online` IS igdb's multiplayer_modes.lancoop.
  const lib = [
    { id: 1, title: "Factorio", total_playtime_secs: 400 * H,
      genres: '["Simulator","Strategy"]', themes: '["Sandbox"]',
      multiplayer: "lan_online" },
    { id: 2, title: "Skyward Realms Online", total_playtime_secs: 120 * H,
      genres: '["Shooter"]', themes: '["Action"]', multiplayer: "online",
      keywords: '["squad based","pvp","robots"]' },
  ];
  const by = Object.fromEntries(playstyleAxes(lib).map((a) => [a.axis, a.score]));
  assert.ok(by["Co-op"] > 0, "a LAN co-op game must move the Co-op axis");
  assert.ok(by.Competitive > 0, "a pvp game must move the Competitive axis");
});

t("playstyleAxes: the noisy keyword vocabulary stays out of the genre axes", () => {
  // Real IGDB keywords. "available on - apple arcade" and "the game awards -
  // best action game - nominee" both contain "arcade"/"action"; "martial
  // arts" contains "rts". Only the two mode axes read keywords, so a card game
  // stays a card game.
  const clean = { id: 1, genres: '["Card & Board Game"]', total_playtime_secs: 50 * H };
  const noisy = { ...clean, keywords: '["available on - apple arcade","martial arts",'
    + '"the game awards - best action game - nominee","story rich","roguelike"]' };
  assert.deepEqual(playstyleAxes([clean]), playstyleAxes([noisy]));
});

t("axisHit: ONE rule, so the covers can't disagree with the hexagon", () => {
  const g = { id: 1, genres: '["Simulator"]', multiplayer: "lan_online",
              keywords: '["ranked match"]' };
  assert.equal(axisHit(g, "Strategy"), true);      // genre "Simulator"
  assert.equal(axisHit(g, "Co-op"), true);         // lan_online == lancoop
  assert.equal(axisHit(g, "Competitive"), true);   // keyword "ranked match"
  assert.equal(axisHit(g, "Story"), false);
  // `online` alone cannot tell a co-op night from a ranked one, so it says nothing
  assert.equal(axisHit({ multiplayer: "online" }, "Co-op"), false);
});

t("gamingStyleVerdict names the top two axes", () => {
  const v = gamingStyleVerdict([
    { axis: "Story", score: 88 }, { axis: "Explore", score: 79 },
    { axis: "Strategy", score: 64 }, { axis: "Action", score: 52 },
    { axis: "Co-op", score: 41 }, { axis: "Competitive", score: 23 },
  ]);
  assert.match(v, /Story-driven/);
  assert.match(v, /Explorer/);
  assert.equal(gamingStyleVerdict([]), "An all-rounder");
});

t("gamingStyleVerdict: six zeroes is not a verdict", () => {
  // Six equal scores sort into declaration order, which used to be read as
  // "Action then Strategy" and printed "Methodical Action-first Strategist
  // player" — a confident fingerprint of a library with no tags in it.
  assert.equal(gamingStyleVerdict(playstyleAxes([])), "An all-rounder");
  assert.equal(gamingStyleVerdict(playstyleAxes([{ id: 1, title: "No tags at all" }])),
               "An all-rounder");
});

t("guiltyPleasure: lowest score among games with real hours", () => {
  const games = [
    { title: "Gem", rating: 95, total_playtime_secs: 50 * H },
    { title: "Comfort", rating: 58, total_playtime_secs: 90 * H },
    { title: "Brief", rating: 40, total_playtime_secs: 1 * H },   // < 8h floor → ignored
  ];
  assert.equal(guiltyPleasure(games).title, "Comfort");
  assert.equal(guiltyPleasure([]), null);
});

t("streakAnchor: most-played among recently-played games, with a safe fallback", () => {
  const games = [
    { title: "X", total_playtime_secs: 10 * H, last_played_at: "2026-06-01T00:00:00Z" },
    { title: "Y", total_playtime_secs: 99 * H, last_played_at: "2026-06-10T00:00:00Z" },
  ];
  assert.equal(streakAnchor(games).title, "Y");
  assert.equal(streakAnchor([]), null);
});

t("streakAnchor: the game that anchored the STREAK, not the shelf's biggest", () => {
  // A streak can hold only a few hours of one
  // game spread over six days — and not one second of the all-time most-played
  // game (hundreds of hours), which is what the chapter named.
  const games = [
    { id: 1, title: "Terraria", total_playtime_secs: 480 * H,
      last_played_at: "2026-07-01T00:00:00Z" },
    { id: 2, title: "HELLDIVERS 2", total_playtime_secs: 90 * H,
      last_played_at: "2026-08-11T00:00:00Z" },
  ];
  const runs = [];
  for (const d of ["04", "05", "06", "07", "08", "09"]) {
    runs.push({ secs: 2400, game_id: 2, day: `2026-08-${d}` });
  }
  runs.push({ secs: 3600, game_id: 1, day: "2026-08-01" });   // a lone Terraria day
  assert.equal(streakAnchor(games, runs).title, "HELLDIVERS 2");
  // ties on days go to the game played longer inside the run
  assert.equal(streakAnchor(games, [
    { secs: 60, game_id: 1, day: "2026-08-04" },
    { secs: 9000, game_id: 2, day: "2026-08-04" }]).title, "HELLDIVERS 2");
  // no sessions to attribute (offline, or an all-account library) → old guess
  assert.equal(streakAnchor(games, []).title, "Terraria");
  assert.equal(streakAnchor(games).title, "Terraria");
  // the anchor is hidden or gone from the list → fall back, never return null
  assert.equal(streakAnchor([games[0]], runs).title, "Terraria");
  // …but if anyone ELSE played in that run, the medal goes to them, not to
  // the most-played game of all time (which may not have been there at all)
  const withSecond = [games[0], { id: 3, title: "Clockwork Captain 2",
    total_playtime_secs: 4 * H, last_played_at: "2026-08-08T00:00:00Z" }];
  const run2 = [...runs, { secs: 5000, game_id: 3, day: "2026-08-06" }];
  assert.equal(streakAnchor(withSecond, run2).title, "Clockwork Captain 2");
});

t("rhythmBars: one bar per day, quiet days included, labelled", () => {
  const bars = rhythmBars([{ date: "2026-07-01", secs: 3600 },
                           { date: "2026-07-04", secs: 7200 }]);
  assert.equal(bars.length, 4);                    // 1st … 4th, gaps and all
  assert.deepEqual(bars.map((b) => b.secs), [3600, 0, 0, 7200]);
  assert.match(bars[0].label, /1 Jul$/);
  assert.match(bars[3].label, /4 Jul$/);
});

t("rhythmBars: a long history buckets down to at most maxBars", () => {
  const daily = [];
  for (let d = 1; d <= 28; d++) {
    daily.push({ date: `2026-06-${String(d).padStart(2, "0")}`, secs: 600 });
  }
  const bars = rhythmBars(daily, { maxBars: 7 });
  assert.ok(bars.length <= 7, `got ${bars.length}`);
  assert.equal(bars.reduce((n, b) => n + b.secs, 0), 28 * 600);  // nothing lost
  assert.match(bars[0].label, /–/);                // a range, not one day
});

t("rhythmBars: empty input is empty output", () => {
  assert.deepEqual(rhythmBars([]), []);
  assert.deepEqual(rhythmBars(null), []);
  assert.deepEqual(rhythmBars([{ secs: 5 }]), []);   // no date = unusable
});

/* ── the year grid (w3-heatmap) ─────────────────────────────────────────── */

// A fixed "now" so the grid is the same picture on every machine and every day.
const END = new Date(2026, 8, 1, 12, 0, 0);            // Tue 1 Sep 2026, local
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1)
  .padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const daysBefore = (n) => iso(new Date(END.getTime() - n * 86400000));

t("yearGrid: 53 columns of 7 days, Monday first, ending this week", () => {
  const g = yearGrid([{ date: daysBefore(3), secs: 3600 }], { end: END });
  assert.equal(g.columns.length, 53);
  assert.ok(g.columns.every((c) => c.length === 7), "every column is a week");
  assert.match(g.columns[0][0].label, /^Mon /);        // rows are Mon..Sun
  assert.match(g.columns[0][6].label, /^Sun /);
  // the last column is the CURRENT week: today is in it, and nothing after it
  assert.ok(g.columns[52].some((c) => c.date === iso(END)), "today is on the grid");
});

t("yearGrid: a played day keeps its seconds, the quiet days are invented", () => {
  const g = yearGrid([{ date: daysBefore(10), secs: 2 * 3600 },
                      { date: daysBefore(40), secs: 3600 }], { end: END });
  const flat = g.columns.flat();
  assert.equal(flat.length, 371);
  assert.equal(flat.find((c) => c.date === daysBefore(10)).secs, 2 * 3600);
  assert.equal(flat.find((c) => c.date === daysBefore(11)).secs, 0);
  assert.equal(flat.find((c) => c.date === daysBefore(11)).level, 0);
  assert.equal(g.activeDays, 2);
  assert.equal(g.secs, 3 * 3600);
  assert.equal(g.best.date, daysBefore(10));
});

t("yearGrid: the squares from before orbit was counting are marked", () => {
  // A real library: orbit had been installed a few weeks earlier, so most of
  // the 371 squares are "nothing was watching" — NOT "you played nothing", which is a
  // claim the grid has no data for and must not make.
  const g = yearGrid([{ date: daysBefore(60), secs: 3600 },
                      { date: daysBefore(3), secs: 7200 }], { end: END });
  const flat = g.columns.flat();
  assert.equal(g.since, daysBefore(60));
  assert.ok(flat.find((c) => c.date === daysBefore(300)).before);
  assert.equal(flat.find((c) => c.date === daysBefore(60)).before, false);
  assert.equal(flat.find((c) => c.date === daysBefore(10)).before, false);
  assert.ok(flat.filter((c) => c.before).length > 300);
  // a library with years of history claims none of it
  const old = yearGrid([{ date: daysBefore(400), secs: 60 },
                        { date: daysBefore(2), secs: 60 }], { end: END });
  assert.equal(old.columns.flat().some((c) => c.before), false);
  assert.equal(yearGrid([], { end: END }).since, null);
});

t("yearGrid: days after today are marked, never counted", () => {
  const g = yearGrid([{ date: iso(END), secs: 3600 }], { end: END });
  const flat = g.columns.flat();
  const future = flat.filter((c) => c.future);
  assert.ok(future.length > 0 && future.length < 7, `got ${future.length}`);
  assert.ok(future.every((c) => c.secs === 0 && c.level === 0));
  assert.equal(flat.find((c) => c.date === iso(END)).future, false);
});

t("yearGrid: one huge day does not flatten a year of normal evenings", () => {
  // 1h,1h,2h,2h,3h,3h,4h,4h + one 14-hour marathon. The marathon must be the
  // darkest square WITHOUT dragging the 3h and 4h evenings down to the palest
  // shade — the reason levels are quartiles of the days played rather than
  // a fraction of the busiest one (it has to read as a picture).
  const hours = [1, 1, 2, 2, 3, 3, 4, 4, 14];
  const g = yearGrid(hours.map((h, i) => ({ date: daysBefore(i + 1),
                                            secs: h * 3600 })), { end: END });
  const at = (i) => g.columns.flat().find((c) => c.date === daysBefore(i + 1));
  assert.equal(at(8).level, 4, "the 14-hour day is the darkest");
  assert.ok(at(6).level > 1, `a 4-hour evening reads as ${at(6).level}, not 1`);
  assert.ok(at(4).level > 1, `a 3-hour evening reads as ${at(4).level}, not 1`);
  assert.equal(at(0).level, 1, "the quietest played day is the palest played");
  // never a shade darker for less time
  const flat = g.columns.flat().filter((c) => c.secs > 0);
  for (const a of flat) {
    for (const b of flat) {
      if (a.secs < b.secs) assert.ok(a.level <= b.level, "levels track hours");
    }
  }
});

t("yearGrid: month labels, one per month, in order", () => {
  const g = yearGrid([{ date: daysBefore(5), secs: 60 }], { end: END });
  assert.ok(g.months.length >= 12 && g.months.length <= 14, g.months.length);
  const cols = g.months.map((m) => m.col);
  assert.deepEqual(cols, [...cols].sort((a, b) => a - b));
  assert.equal(new Set(g.months.map((m) => m.month)).size, g.months.length);
  assert.match(g.months[0].label, /^[A-Z][a-z]{2}$/);
});

t("yearGrid: a month label never sits within two columns of the next", () => {
  // The grid starts on a Monday 52 weeks back, so its first column often holds
  // the last days of a month: "Oct" landed one 14.9px column before "Nov" and
  // the two words printed over each other. Every end date of a year is tried.
  for (let k = 0; k < 400; k++) {
    const end = Date.parse("2026-01-01T12:00:00") + k * 86400000;
    const ms = yearGrid([], { end }).months;
    for (let i = 1; i < ms.length; i++) {
      assert.ok(ms[i].col - ms[i - 1].col >= 3,
        `${new Date(end).toDateString()}: ${ms[i - 1].label}@${ms[i - 1].col} `
        + `crowds ${ms[i].label}@${ms[i].col}`);
    }
  }
});

t("yearGrid: no history is still a whole empty year, never a crash", () => {
  const g = yearGrid([], { end: END });
  assert.equal(g.columns.length, 53);
  assert.equal(g.activeDays, 0);
  assert.equal(g.secs, 0);
  assert.ok(g.columns.flat().every((c) => c.level === 0));
  assert.equal(yearGrid(null, { end: END }).activeDays, 0);
});

/* ── how long a sitting lasts (w3-session-shape) ────────────────────────── */

t("sessionShape: buckets sittings into the five human bands", () => {
  const s = sessionShape([
    { secs: 600, game_id: 1 },        // under 30 min
    { secs: 1500, game_id: 1 },       // under 30 min
    { secs: 2400, game_id: 2 },       // 30–60
    { secs: 5400, game_id: 2 },       // 1–2 h
    { secs: 5000, game_id: 2 },       // 1–2 h
    { secs: 9000, game_id: 3 },       // 2–4 h
    { secs: 5 * 3600, game_id: 4 },   // 4 h+
  ]);
  assert.deepEqual(s.bands.map((b) => b.count), [2, 1, 2, 1, 1]);
  assert.deepEqual(s.bands.map((b) => b.label),
    ["under 30 min", "30–60 min", "1–2 hours", "2–4 hours", "4 hours or more"]);
  assert.equal(s.total, 7);
  assert.equal(s.bands.reduce((n, b) => n + b.count, 0), 7);
  assert.equal(s.bands[0].pct, 29);                    // 2 of 7
});

t("sessionShape: band edges land in the band below, not above", () => {
  const s = sessionShape([{ secs: 1800 }, { secs: 3600 },
                          { secs: 7200 }, { secs: 4 * 3600 }]);
  assert.deepEqual(s.bands.map((b) => b.count), [0, 1, 1, 1, 1]);
});

t("sessionShape: median, typical band and the longest sitting", () => {
  const s = sessionShape([
    { secs: 1200, game_id: 7 }, { secs: 3000, game_id: 7 },
    { secs: 5400, game_id: 8 }, { secs: 6000, game_id: 8 },
    { secs: 6600, game_id: 8 }, { secs: 6 * 3600, game_id: 9 },
  ]);
  assert.equal(s.median, Math.round((5400 + 6000) / 2));   // the middle pair
  assert.equal(s.typical.label, "1–2 hours");          // three of six
  assert.equal(s.majority, false);    // three of six is the most common, not "mostly"
  assert.equal(s.longest.secs, 6 * 3600);
  assert.equal(s.longest.gameId, 9);                   // the poster to paint
});

t("sessionShape: majority is a strict majority of sittings", () => {
  // a typical record: under half an hour is the largest band without being a majority
  const mk = (n, secs) => Array.from({ length: n }, () => ({ secs, game_id: 1 }));
  const shape = sessionShape([...mk(26, 600), ...mk(15, 2400), ...mk(12, 5000),
                            ...mk(7, 9000), ...mk(3, 20000)]);
  assert.equal(shape.typical.label, "under 30 min");
  assert.equal(shape.majority, false);
  assert.equal(sessionShape([...mk(4, 600), ...mk(3, 5000)]).majority, true);
});

t("spent / clockHM round to whole MINUTES first, so an hour never reads 60 min", () => {
  // 7170 s is 119.5 minutes: the old split printed "1 h 60 min"
  assert.equal(spent(7170), "2 h");
  assert.equal(spent(3570), "1 h");                 // was "60 min"
  assert.equal(spent(5400), "1 h 30 min");
  assert.equal(spent(13265), "3 h 41 min");         // a long sitting
  assert.equal(spent(2039), "34 min");
  assert.equal(spent(10), "1 min");                 // played, if briefly
  assert.equal(spent(0), "nothing played");
  assert.deepEqual(clockHM(7170), { h: 2, m: 0 });
  assert.deepEqual(clockHM(22980), { h: 6, m: 23 }); // a long day
});

t("relDays counts calendar days and calendar months, not 24-hour blocks", () => {
  const now = new Date(2026, 9, 29, 9, 0).getTime();          // Thu 29 Oct, 09:00
  const at = (y, m, d, h = 12) => new Date(y, m, d, h).toISOString();
  assert.equal(relDays(at(2026, 9, 29, 7), now), "today");
  assert.equal(relDays(at(2026, 9, 28, 23), now), "yesterday");  // 10 h ago, last night
  assert.equal(relDays(at(2026, 9, 12), now), "17 days ago");
  assert.equal(relDays(at(2025, 10, 9), now), "11 mo ago");       // 354 days: was "12 mo ago"
  assert.equal(relDays(at(2025, 9, 20), now), "1 yr ago");
  assert.equal(relDays(null, now), null);
});

t("sessionShape: nothing timed, nothing claimed", () => {
  assert.equal(sessionShape([]), null);
  assert.equal(sessionShape(null), null);
  assert.equal(sessionShape([{ secs: 0, game_id: 1 }]), null);
  const one = sessionShape([{ secs: 900, game_id: 3 }]);
  assert.equal(one.total, 1);
  assert.equal(one.median, 900);
  assert.equal(one.typical.label, "under 30 min");
});

/* ── biggestMonth + yearStory (w3-year-image) ───────────────────────────── */

const MAY = "2026-05", JUN = "2026-06", AUG = "2026-08";
const NOW = Date.parse("2026-09-02T12:00:00");
const DAILY = [
  { date: `${MAY}-04`, secs: 2 * H },
  { date: `${JUN}-10`, secs: 5 * H },
  { date: `${JUN}-11`, secs: 4 * H },
  { date: `${AUG}-01`, secs: 3 * H },
  { date: `${AUG}-02`, secs: 3 * H },
  { date: `${AUG}-03`, secs: 4 * H },     // August 10h over 3 days — the winner
];
const SESSIONS = [
  { secs: 2 * H, game_id: 1, day: `${JUN}-10` },
  { secs: 1 * H, game_id: 2, day: `${AUG}-01` },
  { secs: 4 * H, game_id: 4, day: `${AUG}-03` },   // the game that made August
  { secs: 2 * H, game_id: 2, day: `${AUG}-02` },
];

t("biggestMonth: the fullest month, its days, and the game that made it", () => {
  const m = biggestMonth(DAILY, SESSIONS, { end: NOW });
  assert.equal(m.month, AUG);
  assert.equal(m.label, "August");
  assert.equal(m.year, 2026);
  assert.equal(m.secs, 10 * H);
  assert.equal(m.days, 3);              // days PLAYED, not days in August
  assert.equal(m.gameId, 4);            // 4h beats game 2's 3h across two days
});

t("biggestMonth: nothing to beat, nothing claimed", () => {
  assert.equal(biggestMonth([], [], { end: NOW }), null);
  assert.equal(biggestMonth(null, null, { end: NOW }), null);
  // one month of history has no "biggest" — it is the only one there is
  assert.equal(biggestMonth([{ date: `${AUG}-01`, secs: 9 * H }], [],
                            { end: NOW }), null);
  // and a month nobody could call big is not a headline
  assert.equal(biggestMonth([{ date: `${JUN}-01`, secs: 120 },
                             { date: `${AUG}-01`, secs: 300 }], [],
                            { end: NOW }), null);
});

t("biggestMonth only looks at the last twelve months", () => {
  const old = [{ date: "2025-01-05", secs: 40 * H },   // 20 months ago
               ...DAILY];
  const m = biggestMonth(old, SESSIONS, { end: NOW });
  assert.equal(m.month, AUG, "a huge month two years back is not THIS year");
});

t("biggestMonth: sessions with no day (or another month) never attribute", () => {
  const m = biggestMonth(DAILY, [{ secs: 9 * H, game_id: 7 },
                                 { secs: 9 * H, game_id: 8, day: `${JUN}-10` }],
                         { end: NOW });
  assert.equal(m.month, AUG);
  assert.equal(m.gameId, null);
});

const STORY_GAMES = [
  { id: 1, title: "Terraria", provider: "steam", account_playtime_secs: 500 * H,
    cover_path: "covers/1.png", background_path: "backgrounds/1.png",
    logo_path: "logos/1.png", genres: '["Adventure"]' },
  { id: 2, title: "Factorio", provider: "steam", account_playtime_secs: 400 * H,
    cover_path: "covers/2.png", genres: '["Strategy"]' },
  { id: 4, title: "Helldivers", provider: "steam", total_playtime_secs: 30 * H,
    cover_path: "covers/4.png", genres: '["Shooter"]' },
  { id: 5, title: "Balatro", provider: "steam", total_playtime_secs: 20 * H,
    completion_status: "completed", cover_path: "covers/5.png",
    last_played_at: "2026-08-20T10:00:00+00:00" },
  { id: 6, title: "Lantern Drift", provider: "steam", total_playtime_secs: 6 * H,
    completion_status: "beaten", cover_path: "covers/6.png",
    last_played_at: "2026-08-25T10:00:00+00:00" },
  { id: 7, title: "Inscryption", provider: "steam", total_playtime_secs: 9 * H,
    completion_status: "completed", cover_path: "covers/7.jpg",
    last_played_at: "2026-07-01T10:00:00+00:00" },
  { id: 8, title: "Dropped It", provider: "steam", total_playtime_secs: 2 * H,
    completion_status: "abandoned", cover_path: "covers/8.png" },
  { id: 9, title: "Hidden", provider: "steam", total_playtime_secs: 999 * H,
    hidden: 1, cover_path: "covers/9.png" },
];
const STATS = {
  totals: { games: 8, playtime_secs: 965 * H },
  daily: DAILY, session_lengths: SESSIONS,
};

t("yearStory: real art paths, top five, biggest month, what was finished", () => {
  const s = yearStory(STORY_GAMES, STATS, { now: NOW });
  assert.equal(s.year, 2026);
  assert.equal(s.hours, 965);
  assert.equal(s.days, 6);                       // days lit in the year grid
  assert.deepEqual(s.top.map((g) => g.title),
                   ["Terraria", "Factorio", "Helldivers", "Balatro", "Inscryption"]);
  // the artwork IS the content: every panel carries a media path, never a name
  assert.equal(s.top[0].cover, "covers/1.png");
  assert.equal(s.top[0].art, "backgrounds/1.png");
  assert.equal(s.top[0].logo, "logos/1.png");
  assert.equal(s.top[0].hours, 500);
  // a game with no background falls back to its cover, and vice versa
  assert.equal(s.top[1].art, "covers/2.png");
  assert.equal(s.month.label, "August");
  assert.equal(s.month.hours, 10);
  assert.equal(s.month.days, 3);
  assert.equal(s.month.game.title, "Helldivers");
  assert.equal(s.finished.count, 3);             // abandoned is NOT finished
  assert.deepEqual(s.finished.games.map((g) => g.title),
                   ["Lantern Drift", "Balatro", "Inscryption"]);   // newest first
  assert.ok(!JSON.stringify(s).includes("Hidden"), "hidden games stay hidden");
});

t("yearStory: a section with nothing in it is left out, not framed empty", () => {
  const bare = STORY_GAMES.filter((g) => g.id < 5);          // nothing finished
  const s = yearStory(bare, { totals: { games: 4, playtime_secs: 930 * H },
                              daily: [], session_lengths: [] }, { now: NOW });
  assert.equal(s.finished, null);
  assert.equal(s.month, null);
  assert.ok(s.top.length === 3);
  // two finished games is a gap with a heading over it, not a shelf
  const two = yearStory(STORY_GAMES.filter((g) => g.id !== 7), STATS, { now: NOW });
  assert.equal(two.finished, null);
});

t("yearStory: nothing played at all → no story to tell", () => {
  assert.equal(yearStory([], STATS, { now: NOW }), null);
  assert.equal(yearStory([{ id: 1, title: "Untouched" }], STATS, { now: NOW }),
               null);
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
else console.log("\nall stats-derive tests passed");
