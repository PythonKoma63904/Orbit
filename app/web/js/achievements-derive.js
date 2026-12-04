// The achievements wall's ordering — pure, Node-tested
// (tests/js/achievements-derive.test.mjs), like stats-derive.js / pick.js.
// The view paints; this file decides what "closest to done" means.
//
// ── Why the order is not just unlocked ÷ total ──────────────────────────────
// A four-achievement game needs one tick to look 25% done; a hundred-item list
// needs twenty-five. Sorted on the raw percentage, the top of the wall fills
// with four-item curiosities and the games the user has actually worked at fall off
// the first screen — 3 of 4 would outrank 90 of 100, which is not what "nearly
// finished" means to anyone.
//
// So the percentage is DAMPED by how long the list is: it counts for about
// half on a list of eight and almost fully by a hundred. The one exception is
// a game the user has finished — done is done, at any length, so it scores a flat 1
// and the completed games lead the wall.
const SHORT_LIST = 8;         // the length at which a list counts for half

export function completionScore(progress) {
  const total = Number(progress?.total) || 0;
  const unlocked = Number(progress?.unlocked) || 0;
  if (total <= 0) return -1;                 // no list → not on the wall
  if (unlocked >= total) return 1;           // finished is finished
  return (unlocked / total) * (total / (total + SHORT_LIST));
}

/**
 * The wall: one entry per game orbit has an achievement list for, ordered
 * closest-to-done first.
 *
 * `progress` is /api/achievements/summary's `games` map, so its keys arrive
 * from JSON as STRINGS. Games with no list at all are left out entirely —
 * a screen of empty cards is the failure mode here, and a near-empty section
 * is hidden, not shown empty.
 */
export function achievementWall(games, progress) {
  const out = [];
  for (const game of games || []) {
    if (game.hidden) continue;
    const p = (progress || {})[game.id] ?? (progress || {})[String(game.id)];
    const total = Number(p?.total) || 0;
    if (total <= 0) continue;
    const unlocked = Math.min(Number(p?.unlocked) || 0, total);
    out.push({
      game,
      unlocked,
      total,
      pct: Math.round((unlocked / total) * 100),
      done: unlocked >= total,
      score: completionScore({ unlocked, total }),
    });
  }
  // Ties (every untouched game scores 0) break on the longer list first — the
  // bigger list is the bigger undertaking — and then alphabetically, so the
  // wall doesn't reshuffle between two renders of the same data.
  return out.sort((a, b) => b.score - a.score
    || b.total - a.total
    || String(a.game.title || "").localeCompare(String(b.game.title || "")));
}

/** The one honest line above the wall: how much of all of it the user has. */
export function wallTotals(wall) {
  return {
    games: wall.length,
    unlocked: wall.reduce((n, w) => n + w.unlocked, 0),
    total: wall.reduce((n, w) => n + w.total, 0),
    done: wall.filter((w) => w.done).length,
  };
}
