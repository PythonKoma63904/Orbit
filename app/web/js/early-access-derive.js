// "Out of Early Access" on Home. Pure, Node-tested
// (tests/js/early-access-derive.test.mjs).
//
// The scan cycle stamps `left_early_access_at` on the day Steam stops listing
// a game the user owns or played as Early Access (app/early_access.py). For a week
// from then that game leads Home's big banner — the day to come back — and
// after that it is an ordinary game again.

export const SPOTLIGHT_DAYS = 7;
const DAY = 24 * 3600 * 1000;

/** The games that reached 1.0 in the last week, the newest first. */
export function justOutOfEarlyAccess(games, now = Date.now()) {
  const at = (g) => Date.parse(g?.left_early_access_at ?? "");
  return (games ?? [])
    .filter((g) => {
      const t = at(g);
      // a stamp from the future is a clock that was wrong, not news
      return !Number.isNaN(t) && t <= now + DAY && now - t < SPOTLIGHT_DAYS * DAY;
    })
    .sort((a, b) => at(b) - at(a));
}
