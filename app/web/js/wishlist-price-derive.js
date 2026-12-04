// What a year of wishlist prices MEANS — the series, the all-time low, the
// "is this actually a good price?" verdict and the sparkline geometry.
//
// A derived value, so it lives in its own module with a Node suite rather than
// inline in a view, next to wishlist-sort.js. Pure: no DOM, no
// imports, no network — the views hand it rows and get numbers back.

const DAY = 86400000;

// How much history the card promises to show.
export const WINDOW_DAYS = 365;

// Below this it renders NOTHING (design rule: "a near-empty section is hidden,
// not shown empty"). Both floors have to be cleared, because they catch
// different kinds of nothing:
//   * MIN_POINTS — a game with two price points has no line, it has a slope.
//   * MIN_SPAN_DAYS — a game that had a busy fortnight and nothing else has
//     plenty of points and still cannot honour a card that says "the last
//     year". An unreleased game sits here forever, which
//     is the correct outcome: nothing to say, so nothing on screen.
export const MIN_POINTS = 5;
export const MIN_SPAN_DAYS = 45;

// Prices from different shops disagree by a cent or two on the same offer
// (currency conversion, regional rounding). Anything inside this is "the same
// price", so a one-cent difference is never announced as a new record.
const SAME_PRICE_CENTS = 2;

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const ms = (v) => {
  const t = typeof v === "number" ? v : Date.parse(v);
  return Number.isFinite(t) ? t : null;
};

/**
 * Raw ITAD events → the price the user could actually have PAID over time.
 *
 * Each event is one shop changing its price. Plotting them raw draws a
 * sawtooth: on a day Steam was 70% off, GreenManGaming's untouched full price
 * is an event too, and it would spike the line to €19.50. So this walks
 * forward holding each shop's current price and emits a point whenever the
 * MINIMUM across shops moves — the same "never surface the bigger price"
 * doctrine the rest of the price code already follows.
 *
 * THE LEFT EDGE IS A STATE, NOT A BLANK (derive audit F2). ITAD answers a
 * "since" request by stamping every shop's STANDING price at exactly `since`,
 * and the window then slides forward with the clock: an hour after every sync
 * those stamps are older than now − 365 d. They used to be thrown away with
 * the other old events, so the replay began knowing only the shops that had
 * moved since — a real row's lowest/highest collapsed to one flat price an
 * hour after its sync (most of the priced rows changed).
 * What a shop was charging at the window's edge is the newest event it had at
 * or before that moment, so each shop's newest pre-window price seeds the
 * replay, as ONE opening point sitting exactly on the edge.
 *
 * Returns [{t, cents}] oldest first, deduped: a shop twitching above the
 * cheapest offer changes nothing and produces no point.
 */
export function priceSeries(points, { now = Date.now(), days = WINDOW_DAYS } = {}) {
  const cutoff = now - days * DAY;
  const events = [];
  const standing = new Map();       // shop -> its newest event before the window
  for (const p of points || []) {
    const t = ms(p?.at);
    const cents = p?.cents;
    if (t === null || typeof cents !== "number" || !Number.isFinite(cents)) continue;
    // A €0.00 point is a GIVEAWAY, not a price this game has ever been sold
    // at, and it is a different kind of event from a discount. Found on
    // real data: a game had a free weekend, so its all-time
    // low was €0.00 — which made the panel read "It was cheaper in <month> —
    // €0.00", set a bar no sale can ever beat, and squashed a year of real
    // prices into the top sliver of the chart.
    if (cents <= 0) continue;
    if (t > now) continue;
    const shop = p.shop || "";
    if (t < cutoff) {
      const seen = standing.get(shop);
      if (!seen || t >= seen.t) standing.set(shop, { t, cents });
      continue;
    }
    events.push({ t, cents, shop });
  }
  events.sort((a, b) => a.t - b.t);
  // the window's opening state: every shop's standing price, all at the edge
  const opening = [...standing].map(([shop, e]) => ({ t: cutoff, cents: e.cents, shop }));

  const byShop = new Map();
  const out = [];
  for (const ev of [...opening, ...events]) {
    byShop.set(ev.shop, ev.cents);
    let best = Infinity;
    for (const c of byShop.values()) if (c < best) best = c;
    if (!Number.isFinite(best)) continue;
    const prev = out[out.length - 1];
    if (prev && prev.cents === best) continue;      // the cheapest didn't move
    if (prev && prev.t === ev.t) { prev.cents = best; continue; }
    out.push({ t: ev.t, cents: best });
  }
  return out;
}

/** {low, lowAt, high, first, last} over a series. Empty → nulls, never 0 —
 *  a game with no history is not free (wishlist-sort.js's rule). */
export function priceStats(series) {
  const s = series || [];
  if (!s.length) {
    return { low: null, lowAt: null, high: null, first: null, last: null };
  }
  let low = s[0], high = s[0];
  for (const p of s) {
    if (p.cents < low.cents) low = p;
    if (p.cents > high.cents) high = p;
  }
  return { low: low.cents, lowAt: new Date(low.t).toISOString(),
           high: high.cents, first: s[0].cents, last: s[s.length - 1].cents };
}

/** Is there enough here to be worth drawing? See MIN_POINTS / MIN_SPAN_DAYS. */
export function hasEnoughHistory(series, { now = Date.now() } = {}) {
  const s = series || [];
  if (s.length < MIN_POINTS) return false;
  return (s[s.length - 1].t - s[0].t) >= MIN_SPAN_DAYS * DAY;
}

/**
 * "It was cheaper in June." — whether today's price is actually good by this
 * game's own history.
 *
 * → {kind: "best"|"matched"|"worse", text, lowCents, lowAt} or null when
 * there is not enough history to justify an opinion. Saying nothing is a real
 * answer here: a confident "best price ever!" derived from three points is
 * worse than silence, and the same mistake ("best price ever seen" falling
 * back to today's price) already shipped once on the detail page.
 */
export function saleVerdict(currentCents, series,
                            { now = Date.now(), fmt = (c) => (c / 100).toFixed(2) } = {}) {
  const s = series || [];
  if (typeof currentCents !== "number" || !Number.isFinite(currentCents)) return null;
  if (!hasEnoughHistory(s, { now })) return null;
  const { low, lowAt } = priceStats(s);
  if (low === null) return null;
  const d = new Date(lowAt);
  const when = `${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
  const euro = fmt;     // money.js's fmtMoney, handed in so this stays import-free

  if (currentCents < low - SAME_PRICE_CENTS) {
    return { kind: "best", lowCents: low, lowAt,
             text: `Cheapest it has ever been — under its ${euro(low)} low` };
  }
  if (currentCents <= low + SAME_PRICE_CENTS) {
    return { kind: "matched", lowCents: low, lowAt,
             text: `Matches its best price, last seen ${when}` };
  }
  return { kind: "worse", lowCents: low, lowAt,
           text: `It was cheaper in ${when} — ${euro(low)}` };
}

/**
 * Series → points inside a fixed pixel box, plus the SVG path and the marked
 * low. The view does no arithmetic; it just prints these.
 *
 * The box is given in explicit pixels by the caller and the SVG carries the
 * same numbers as width/height — no `aspect-ratio`, no intrinsic grid track
 * (WebView2 mispaints those).
 *
 * `targetCents` maps the user's own price onto the same scale, CLAMPED into the box:
 * a target far under anything ever seen would otherwise be drawn outside the
 * frame and simply vanish.
 */
export function sparkGeometry(series, { width, height, now = Date.now(),
                                        days = WINDOW_DAYS,
                                        targetCents = null } = {}) {
  const s = series || [];
  if (!s.length) return null;
  const t0 = now - days * DAY;
  const span = Math.max(1, now - t0);
  let lo = Infinity, hi = -Infinity;
  for (const p of s) { if (p.cents < lo) lo = p.cents; if (p.cents > hi) hi = p.cents; }
  // A price that never moved has no range to scale against; draw it as a flat
  // line down the middle rather than dividing by zero into NaN.
  const range = hi - lo;
  const y = (cents) => (range === 0
    ? height / 2
    : height - ((cents - lo) / range) * height);
  const clamp = (v) => Math.max(0, Math.min(height, v));

  const points = s.map((p) => ({
    x: Math.max(0, Math.min(width, ((p.t - t0) / span) * width)),
    y: clamp(y(p.cents)), cents: p.cents, t: p.t }));

  // A step line, not a diagonal: a price is the price until the day it
  // changes, and a smooth slope between two sales invents prices that were
  // never on sale anywhere.
  let d = `M ${points[0].x.toFixed(1)} ${points[0].y.toFixed(1)}`;
  for (let i = 1; i < points.length; i++) {
    d += ` H ${points[i].x.toFixed(1)} V ${points[i].y.toFixed(1)}`;
  }
  d += ` H ${width.toFixed(1)}`;

  let lowPt = points[0];
  for (const p of points) if (p.cents < lowPt.cents) lowPt = p;
  return { points, d, low: lowPt, min: lo, max: hi,
           targetY: targetCents == null ? null : clamp(y(targetCents)) };
}
