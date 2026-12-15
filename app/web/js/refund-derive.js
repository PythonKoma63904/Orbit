// "Still refundable on Steam" — the quiet line under a new game's
// Play button. Pure, Node-tested (tests/js/refund-derive.test.mjs).
//
// Steam refunds a game played for less than two hours, asked for within
// fourteen days of buying it (store.steampowered.com/steam_refunds). orbit
// never sees the purchase, only the moment its sync first saw the game arrive
// (`first_seen_at`, migration 0037 — every 6 hours, so up to that much late),
// so the days are "about" and the line says so. A game the user owned before orbit
// knew the library has no stamp and never shows it.
import { ownStoreSecs } from "./game-signals.js";
import { formatPlaytime } from "./text.js";

export const REFUND_DAYS = 14;
export const REFUND_PLAY_SECS = 2 * 3600;
const AMBER_PLAY_SECS = 15 * 60;            // the last 15 minutes of play…
const AMBER_MS = 24 * 3600 * 1000;          // …or the last day
const HOUR = 3600 * 1000;
const DAY = 24 * HOUR;

function timeLeft(ms) {
  if (ms >= 2 * DAY) return `about ${Math.floor(ms / DAY)} days`;
  if (ms >= DAY) return "about a day";
  if (ms >= 2 * HOUR) return `about ${Math.floor(ms / HOUR)} hours`;
  return ms >= HOUR ? "about an hour" : "under an hour";
}

/** null when the line has nothing to say; else what it says and how loudly. */
export function refundWindow(g, now = Date.now()) {
  if (!g || g.provider !== "steam" || !g.owned || !g.first_seen_at) return null;
  const seen = Date.parse(g.first_seen_at);
  if (Number.isNaN(seen)) return null;
  const msLeft = seen + REFUND_DAYS * DAY - now;
  // Steam's own clock (ownStoreSecs), not the game's summed hours: minutes
  // the user typed or played on Xbox were never on Steam's clock
  const playLeft = REFUND_PLAY_SECS - ownStoreSecs(g);
  if (msLeft <= 0 || playLeft <= 0) return null;
  return {
    amber: msLeft <= AMBER_MS || playLeft <= AMBER_PLAY_SECS,
    seenAt: seen,
    // "about 12 days and 57 min of play left"
    left: `${timeLeft(msLeft)} and ${formatPlaytime(playLeft)} of play left`,
  };
}

/** Steam's own help page for this game — where the refund is asked for. */
export const refundPage = (appid) =>
  `https://help.steampowered.com/en/wizard/HelpWithGame/?appid=${encodeURIComponent(appid)}`;
