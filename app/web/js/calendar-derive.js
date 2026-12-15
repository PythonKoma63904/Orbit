// Release-calendar date math — pure, Node-tested
// (tests/js/calendar-derive.test.mjs). Monday-first month grids.
import { mediaUrl, WIDTHS } from "./game-art.js";

// "2026-07" -> cells for a Mon-first grid: leading nulls, then
// {iso: "2026-07-01", day: 1} per day.
export function monthCells(ym) {
  const [y, m] = ym.split("-").map(Number);
  const first = new Date(Date.UTC(y, m - 1, 1));
  const lead = (first.getUTCDay() + 6) % 7;            // Mon=0 … Sun=6
  const days = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const cells = Array(lead).fill(null);
  for (let d = 1; d <= days; d++) {
    cells.push({ iso: `${ym}-${String(d).padStart(2, "0")}`, day: d });
  }
  return cells;
}

export function shiftMonth(ym, delta) {
  const [y, m] = ym.split("-").map(Number);
  const d = new Date(Date.UTC(y, m - 1 + delta, 1));
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
}

export function monthLabel(ym) {
  const [y, m] = ym.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, 1))
    .toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });
}

// "October", or "October 2026" when `fromYm` is in another year: "Back to
// December" seen from January read as the December still to come
// (qa30-cal-today).
export function monthName(ym, fromYm) {
  const label = monthLabel(ym);
  return ym.slice(0, 4) === String(fromYm).slice(0, 4) ? label.split(" ")[0] : label;
}

// events: [{date: "2026-07-16", ...}] -> {iso: [event, ...]}
export function bucketByDate(events) {
  const out = {};
  for (const e of events || []) {
    if (!e || !e.date) continue;
    (out[e.date] = out[e.date] || []).push(e);
  }
  return out;
}

// A month with nothing in it is thirty-one empty boxes and
// a sentence apologising for them. When the month being shown is empty, find
// the nearest month in `dir` (+1 forward, -1 back) that actually holds
// something, so the page can offer to jump there instead of drawing the void.
//
// Returns {ym, event, monthsAway} or null — null means "draw the normal grid",
// either because this month has events or because there's nothing to jump to.
// `limit` bounds the walk so an empty wishlist can't spin forever.
export function nextMonthWithEvents(ym, byDate, dir = 1, limit = 18) {
  const monthOf = (iso) => String(iso).slice(0, 7);
  const dated = Object.entries(byDate || {})
    .filter(([, list]) => list && list.length);
  if (dated.some(([iso]) => monthOf(iso) === ym)) return null;  // not empty
  for (let step = 1; step <= limit; step++) {
    const target = shiftMonth(ym, dir * step);
    const hits = dated.filter(([iso]) => monthOf(iso) === target)
      .sort((a, b) => a[0].localeCompare(b[0]));
    if (hits.length) {
      return { ym: target, event: hits[0][1][0], monthsAway: step };
    }
  }
  return null;
}

// The Home "Coming up" strip: next `cap` events within `days` of today.
export function upcomingWindow(events, todayIso, { days = 60, cap = 8 } = {}) {
  const end = new Date(todayIso);
  end.setUTCDate(end.getUTCDate() + days);
  const endIso = end.toISOString().slice(0, 10);
  return (events || [])
    .filter((e) => e && e.date && e.date >= todayIso && e.date <= endIso)
    .sort((a, b) => a.date.localeCompare(b.date))
    .slice(0, cap);
}

/** The release calendar's events: the wishlist's unowned games with a date
 *  (into orbit: the wishlist game's page) and the studios' upcoming games (out
 *  to the store). `items` = getWishlist(), `up` = getStudiosUpcoming(). One
 *  derivation for the desktop Calendar and couch's. */
export function eventsOf(items = [], up = {}) {
  const events = [];
  for (const it of items) {
    if (it.release_date && !it.owned) {
      events.push({ date: it.release_date, title: it.title, kind: "wishlist",
                    cover: mediaUrl(it.cover_path, WIDTHS.card) || null,
                    href: `#/wl-game/${it.id}` });
    }
  }
  for (const u of (up.upcoming || [])) {
    events.push({ date: u.date, title: u.name, kind: "studio",
                  company: u.company, cover: u.cover_url,
                  url: `https://store.steampowered.com/search/?term=${encodeURIComponent(u.name)}` });
  }
  return events;
}
