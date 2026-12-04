// "More like this — from your shelf" (wave 5) — pure, Node-tested
// (tests/js/similar.test.mjs). Owned games sharing genres/themes/keywords
// with the open game; strong overlap only, so the shelf hides rather than
// stretches.
import { effectiveSecs } from "./game-signals.js";

const list = (s) => { try { return JSON.parse(s || "[]"); } catch { return []; } };
const overlap = (a, b) => a.filter((x) => b.includes(x)).length;

export function similarShelf(game, all, cap = 10) {
  const g = { genres: list(game.genres), themes: list(game.themes),
              keywords: list(game.keywords) };
  return (all || [])
    .filter((o) => o.id !== game.id && !o.hidden)
    .map((o) => ({
      game: o,
      score: 2 * overlap(g.genres, list(o.genres))
           + 2 * overlap(g.themes, list(o.themes))
           + overlap(g.keywords, list(o.keywords)),
    }))
    .filter((x) => x.score >= 3)
    // ties: whichever you have spent more time in — local tracking AND account
    // history, through the one definition (game-signals.js), not the raw
    // account column that ignored every hour orbit itself timed (derive F10)
    .sort((a, b) => b.score - a.score
      || effectiveSecs(b.game) - effectiveSecs(a.game))
    .slice(0, cap)
    .map((x) => x.game);
}
