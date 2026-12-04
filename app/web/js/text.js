// Pure text helpers. No DOM — Node-tested (text.test.mjs).
// esc: THE html escaper for every template literal in the app — single source
// (guarded by tests/test_js_hygiene.py; local copies once drifted 30-wide).
export function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

// cssUrl: a value safe inside `style="background-image:url('…')"`. esc() is
// WRONG there — the browser decodes &#39; back to a quote before CSS parses
// the value — so strip the quote/paren/backslash chars instead. Single source
// like esc() (guarded by tests/test_js_hygiene.py).
export function cssUrl(u) {
  return String(u ?? "").replace(/['"\\()]/g, "");
}

// firstSentence: the opening sentence of a summary (a complete thought for the
// hero pitch), else a ≤160-char slice; "" for empty/missing input. This is the
// rule the desktop Home banner has always used, now shared with couch mode so
// the couch hero shows a complete sentence instead of a 2-line-clamped paragraph.
export function firstSentence(summary) {
  const s = (summary ?? "").trim();
  if (!s) return "";
  const end = s.search(/[.!?](\s|$)/);
  return end === -1 ? s.slice(0, 160) : s.slice(0, end + 1);
}

// ---------------------------------------------------------------------------
// The house style for hours and dates (round 7). Before this the same number
// was written four ways — the Backlog "42.5h", the library list "1 h 23 min",
// couch mode "6.2h played", a collection "87 h played" — and one game page
// managed to print "1 Nov 2025" and "21/11/2025" at the same time.
//
// Rule for hours: minutes under an hour · "H h M min" under ten hours · whole
// hours above that. Exact when it matters, round when it doesn't.
// (Stats keeps its own long headline form — "2,345 hours, all-time" — on
// purpose; it's a headline, not a data point.)
// ---------------------------------------------------------------------------

/** Seconds → the app's playtime string, or null when there's nothing to say. */
export function formatPlaytime(secs) {
  const s = Number(secs) || 0;
  if (s <= 0) return null;
  // Whole minutes FIRST, then split into hours + minutes. Rounding the leftover
  // minutes on their own printed a clock with a sixty on it: 3599 s -> "60 min"
  // and 7170 s -> "1 h 60 min" (derive audit F6).
  const mins = Math.max(1, Math.round(s / 60));
  if (mins < 60) return `${mins} min`;
  const h = Math.floor(mins / 60);
  if (h < 10) return `${h} h ${mins % 60} min`;
  return `${Math.round(mins / 60).toLocaleString("en-GB")} h`;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** ISO string / Date / unix SECONDS → "21 Nov 2025", or null when there's no
 *  usable date.
 *  Built by hand rather than toLocaleDateString: that flips to "Nov 21, 2025"
 *  on a US locale and "21.11.2025" on a German one, so the app's dates would
 *  depend on Windows' region instead of being one house style.
 *
 *  The number case is Steam's (round 13): an achievement's `unlocked_at` is a
 *  unix SECOND when it came straight off Steam's snapshot and an ISO string
 *  when it was merged out of orbit's own unlocks table. Both shapes reach the
 *  frontend through one field, and `new Date(1600000000)` is 19 Jan 1970 —
 *  a wrong date that looks like a real one. One formatter, both shapes. */
export function formatDate(value) {
  if (!value) return null;
  const d = value instanceof Date ? value
    : typeof value === "number" ? new Date(value * 1000)
      : new Date(value);
  if (Number.isNaN(d.getTime())) return null;
  return `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
}

/** Same, plus the 24-hour clock — for "Last synced"-style stamps. */
export function formatDateTime(value) {
  const day = formatDate(value);
  if (!day) return null;
  const d = value instanceof Date ? value : new Date(value);
  const pad = (n) => String(n).padStart(2, "0");
  return `${day}, ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** A Date → "2026-11-01", the calendar day ON THIS MACHINE.
 *
 *  THE way to ask "what is today's date?". `new Date().toISOString().slice(0,
 *  10)` is the UTC date, which for the first hour or two after local midnight
 *  (anywhere east of UTC, e.g. UTC+1/+2) is still yesterday: the release
 *  calendar opened on last month on the 1st and ringed the wrong day, and
 *  Home's "Coming up" kept yesterday's release (V2-06 / derive F7). */
export function localIso(d = new Date()) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** One rating line for a game: YOUR stars when you have given any, else IGDB's
 *  blended score — and each names its own scale.
 *
 *  `user_rating` is out of 5 and `rating` (IGDB's users + critics blend) is out
 *  of 100. The "what should I play?" panel printed both behind the same ★ — a
 *  "★ 4" next to a "★ 7.4" reads as 4 against 7.4 (derive F13). Returns null
 *  when there is nothing to say. */
export function formatRating(g) {
  if (!g) return null;
  if (g.user_rating > 0) return `Your ★ ${g.user_rating}/5`;
  if (g.rating > 0) return `Rated ${(g.rating / 10).toFixed(1)}/10`;
  return null;
}
