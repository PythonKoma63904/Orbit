// Unit tests for app/web/js/wishlist-price-derive.js — the price-history
// series, the "is this actually a good price?" verdict, and the sparkline
// geometry. Run directly: `node tests/js/wishlist-price-derive.test.mjs`, or
// via pytest (test_wishlist_price_derive_js.py). No imports in the module, so
// it loads straight off disk.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(
  join(here, "../../app/web/js/wishlist-price-derive.js"), "utf8");
const { priceSeries, priceStats, saleVerdict, sparkGeometry,
        hasEnoughHistory, MIN_POINTS, MIN_SPAN_DAYS } =
  await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const DAY = 86400000;
const NOW = Date.parse("2026-09-01T12:00:00Z");
const ago = (d) => new Date(NOW - d * DAY).toISOString();

// ---------------------------------------------------------------- priceSeries

t("the series is the CHEAPEST shop at each moment, not every raw event", () => {
  // The app's price doctrine everywhere else is "min across all shops, never
  // surface the bigger one". Plotting raw events would draw GreenManGaming's
  // full price as a spike on a day Steam was 70% off.
  const pts = [
    { at: ago(300), cents: 2000, shop: "Steam" },
    { at: ago(299), cents: 1950, shop: "GMG" },
    { at: ago(200), cents: 600, shop: "Steam" },   // Steam goes on sale
    { at: ago(150), cents: 1900, shop: "GMG" },    // GMG twitches, irrelevant
  ];
  const s = priceSeries(pts, { now: NOW });
  assert.deepEqual(s.map((p) => p.cents), [2000, 1950, 600]);
});

t("a shop leaving its sale lifts the line back to the next cheapest", () => {
  const pts = [
    { at: ago(100), cents: 2000, shop: "Steam" },
    { at: ago(90), cents: 500, shop: "GOG" },
    { at: ago(80), cents: 2100, shop: "GOG" },     // GOG's sale ends
  ];
  assert.deepEqual(priceSeries(pts, { now: NOW }).map((p) => p.cents),
                   [2000, 500, 2000]);
});

t("events are sorted by time even when the feed arrives newest-first", () => {
  // ITAD /games/history/v2 returns newest first — verified live 2026-09-01.
  const pts = [
    { at: ago(10), cents: 500, shop: "S" },
    { at: ago(100), cents: 2000, shop: "S" },
  ];
  assert.deepEqual(priceSeries(pts, { now: NOW }).map((p) => p.cents),
                   [2000, 500]);
});

t("an event older than the window is not plotted — but it is what WAS standing", () => {
  // Used to be "anything older than the window is dropped", and that is the
  // F2 bug: a price from before the window is not noise, it is the price in
  // effect at the window's left edge. Dropping it left the replay not knowing
  // what the shop was charging until the shop's next change.
  const pts = [
    { at: ago(900), cents: 9999, shop: "S" },
    { at: ago(10), cents: 500, shop: "S" },
  ];
  const s = priceSeries(pts, { now: NOW, days: 365 });
  assert.equal(s.length, 2);
  assert.equal(s[0].t, NOW - 365 * DAY, "it opens exactly at the window's edge");
  assert.equal(s[0].cents, 9999);
  assert.equal(s[1].cents, 500);
  // …and the 900-day-old EVENT itself never appears as a point of its own
  assert.equal(s.some((p) => p.t < NOW - 365 * DAY), false);
});

t("the window opens on what each shop was charging, not on a blank (F2)", () => {
  // Three shops all priced before the window; only ONE of them moves inside it.
  // Without the opening state the replay saw only the shop that moved, so the
  // chart started at ITS price and showed a "cheapest" nobody could have paid.
  const pts = [
    { at: ago(500), cents: 1479, shop: "Steam" },
    { at: ago(500), cents: 377, shop: "GamersGate" },    // the cheap one
    { at: ago(400), cents: 1479, shop: "Humble" },
    { at: ago(200), cents: 1349, shop: "Humble" },       // the only mover
  ];
  const s = priceSeries(pts, { now: NOW });
  assert.deepEqual(s.map((p) => p.cents), [377],
                   "GamersGate's 3.77 stays the cheapest all year");
  assert.equal(s[0].t, NOW - 365 * DAY);
});

t("only the NEWEST pre-window price per shop counts", () => {
  const pts = [
    { at: ago(700), cents: 100, shop: "S" },
    { at: ago(500), cents: 900, shop: "S" },             // this one stands at the edge
    { at: ago(100), cents: 800, shop: "S" },
  ];
  assert.deepEqual(priceSeries(pts, { now: NOW }).map((p) => p.cents), [900, 800]);
});

t("a shop with nothing before the window adds no phantom opening", () => {
  const pts = [{ at: ago(300), cents: 700, shop: "S" },
               { at: ago(100), cents: 500, shop: "S" }];
  const s = priceSeries(pts, { now: NOW });
  assert.deepEqual(s.map((p) => p.cents), [700, 500]);
  assert.equal(s[0].t, NOW - 300 * DAY, "it starts where the data starts");
});

t("a pre-window giveaway does not become the opening price", () => {
  const pts = [{ at: ago(500), cents: 1699, shop: "GOG" },
               { at: ago(450), cents: 0, shop: "Epic" },
               { at: ago(100), cents: 525, shop: "GOG" }];
  const s = priceSeries(pts, { now: NOW });
  assert.equal(s.some((p) => p.cents === 0), false);
  assert.deepEqual(s.map((p) => p.cents), [1699, 525]);
});

t("a free giveaway is not an all-time low", () => {
  // Found on REAL data during headless verification: a wishlisted game had
  // been given away, so ITAD holds a €0.00 point. Kept, it made the
  // panel say "It was cheaper in Jun 2026 — €0.00", set a bar no future sale
  // could ever beat, and flattened a year of €5–€17 prices into a sliver.
  const pts = [
    { at: ago(300), cents: 1699, shop: "GOG" },
    { at: ago(250), cents: 0, shop: "Epic" },     // free weekend
    { at: ago(200), cents: 525, shop: "GOG" },
    { at: ago(100), cents: 1699, shop: "GOG" },
    { at: ago(40), cents: 599, shop: "Steam" },
  ];
  const s = priceSeries(pts, { now: NOW });
  assert.equal(s.some((p) => p.cents === 0), false, "€0 must not be a point");
  assert.equal(priceStats(s).low, 525);
});

t("junk rows never become a price", () => {
  // a missing price is not "free" — the same rule wishlist-sort.js follows
  const s = priceSeries(
    [{ at: ago(5), cents: null, shop: "S" }, { at: "", cents: 100 },
     { at: ago(4), cents: 700, shop: "S" }], { now: NOW });
  assert.deepEqual(s.map((p) => p.cents), [700]);
  assert.deepEqual(priceSeries(null, { now: NOW }), []);
  assert.deepEqual(priceSeries(undefined, { now: NOW }), []);
});

// ----------------------------------------------------------------- priceStats

t("stats find the all-time low and when it happened", () => {
  const pts = [
    { at: ago(300), cents: 2000, shop: "S" },
    { at: ago(200), cents: 525, shop: "S" },
    { at: ago(100), cents: 2000, shop: "S" },
  ];
  const st = priceStats(priceSeries(pts, { now: NOW }));
  assert.equal(st.low, 525);
  assert.equal(st.high, 2000);
  assert.equal(st.last, 2000);
  assert.equal(new Date(st.lowAt).toISOString().slice(0, 10),
               new Date(NOW - 200 * DAY).toISOString().slice(0, 10));
});

t("stats on an empty series are null, never 0", () => {
  const st = priceStats([]);
  assert.equal(st.low, null);
  assert.equal(st.high, null);
});

// ------------------------------------------------------- hasEnoughHistory

t("a game with two price points renders NOTHING", () => {
  // "A near-empty section is hidden, not shown empty". A sad
  // two-point chart is exactly the gimmick panel that loses to real art.
  const two = priceSeries([{ at: ago(200), cents: 2000, shop: "S" },
                           { at: ago(10), cents: 1000, shop: "S" }],
                          { now: NOW });
  assert.equal(two.length, 2);
  assert.equal(hasEnoughHistory(two, { now: NOW }), false);
});

t("enough points over a long enough span does render", () => {
  const pts = [];
  for (let i = 0; i < MIN_POINTS; i++) {
    pts.push({ at: ago(300 - i * 40), cents: 2000 - i * 100, shop: "S" });
  }
  const s = priceSeries(pts, { now: NOW });
  assert.equal(s.length >= MIN_POINTS, true);
  assert.equal(hasEnoughHistory(s, { now: NOW }), true);
});

t("many points crammed into one week is still not a year of history", () => {
  // A game that had a busy fortnight has points but no STORY — the card
  // promises "roughly the last year", so a 5-day span must stay hidden.
  const pts = [];
  for (let i = 0; i < 12; i++) {
    pts.push({ at: ago(10 - i * 0.4), cents: 2000 - i * 10, shop: "S" });
  }
  const s = priceSeries(pts, { now: NOW });
  assert.equal(s.length >= MIN_POINTS, true);
  assert.equal(hasEnoughHistory(s, { now: NOW }), false,
               `a ${MIN_SPAN_DAYS}-day span is the floor`);
});

// ----------------------------------------------------------------- saleVerdict

const longRun = (lowCents) => priceSeries([
  { at: ago(330), cents: 2000, shop: "S" },
  { at: ago(250), cents: lowCents, shop: "S" },
  { at: ago(240), cents: 2000, shop: "S" },
  { at: ago(120), cents: 1400, shop: "S" },
  { at: ago(60), cents: 2000, shop: "S" },
], { now: NOW });

t("cheaper than it has ever been = best", () => {
  const v = saleVerdict(400, longRun(525), { now: NOW });
  assert.equal(v.kind, "best");
  assert.match(v.text, /ever/i);
});

t("exactly its old low = matched, and says so rather than claiming a record", () => {
  const v = saleVerdict(525, longRun(525), { now: NOW });
  assert.equal(v.kind, "matched");
  assert.match(v.text, /matches/i);
});

t("worse than before names the month it was cheaper", () => {
  // The card's whole promise: "It was cheaper in June."
  const v = saleVerdict(900, longRun(525), { now: NOW });
  assert.equal(v.kind, "worse");
  assert.equal(v.lowCents, 525);
  assert.match(v.text, /Dec/,
               "expected the month of the €5.25 low (250 days before Sep 1)");
});

t("a tiny rounding difference does not get called a new record", () => {
  // ITAD prices wobble by a cent between shops and currencies; "best price
  // ever!!" for one cent under is a lie a user would catch immediately.
  assert.equal(saleVerdict(524, longRun(525), { now: NOW }).kind, "matched");
});

t("no verdict without enough history to justify one", () => {
  assert.equal(saleVerdict(500, [], { now: NOW }), null);
  const thin = priceSeries([{ at: ago(9), cents: 900, shop: "S" },
                            { at: ago(3), cents: 500, shop: "S" }],
                           { now: NOW });
  assert.equal(saleVerdict(500, thin, { now: NOW }), null);
});

t("no verdict without a current price", () => {
  assert.equal(saleVerdict(null, longRun(525), { now: NOW }), null);
});

// --------------------------------------------------------------- sparkGeometry

t("the sparkline stays inside its box and marks the low", () => {
  const s = longRun(525);
  const g = sparkGeometry(s, { width: 200, height: 40, now: NOW });
  assert.equal(g.points.length, s.length);
  for (const p of g.points) {
    assert.ok(p.x >= 0 && p.x <= 200, `x ${p.x} escaped the box`);
    assert.ok(p.y >= 0 && p.y <= 40, `y ${p.y} escaped the box`);
  }
  // cheapest sits at the BOTTOM of the box, dearest at the top
  const low = g.points.reduce((a, b) => (b.cents < a.cents ? b : a));
  const high = g.points.reduce((a, b) => (b.cents > a.cents ? b : a));
  assert.ok(low.y > high.y, "a cheaper price must be drawn lower");
  assert.equal(g.low.cents, 525);
  assert.ok(g.d.startsWith("M"), "d should be a path");
});

t("a dead-flat price does not divide by zero", () => {
  const flat = priceSeries([
    { at: ago(300), cents: 1000, shop: "S" },
    { at: ago(200), cents: 1000, shop: "S" },
    { at: ago(100), cents: 1000, shop: "S" },
  ], { now: NOW });
  const g = sparkGeometry(flat, { width: 100, height: 30, now: NOW });
  for (const p of g.points) {
    assert.ok(Number.isFinite(p.x) && Number.isFinite(p.y),
              `NaN in ${JSON.stringify(p)}`);
    assert.ok(p.y >= 0 && p.y <= 30);
  }
});

t("geometry of an empty series is null, not a crash", () => {
  assert.equal(sparkGeometry([], { width: 100, height: 30, now: NOW }), null);
});

t("the target price maps onto the same scale as the line", () => {
  const s = longRun(525);
  const g = sparkGeometry(s, { width: 200, height: 40, now: NOW,
                               targetCents: 1000 });
  assert.ok(g.targetY > 0 && g.targetY < 40);
  // a target UNDER everything ever seen still stays inside the box
  const g2 = sparkGeometry(s, { width: 200, height: 40, now: NOW,
                                targetCents: 1 });
  assert.ok(g2.targetY >= 0 && g2.targetY <= 40, `targetY ${g2.targetY}`);
});

// --------------------------------------------- a real shape (derive audit F2)

// One real wishlist row exactly as the app stores it: twelve shops stamped
// at sync - 365 d (that is how ITAD answers "since"), then every change since.
const REAL = JSON.parse(readFileSync(
  join(here, "fixtures/price-history-sample.json"), "utf8"));
const SYNC = Date.parse(REAL.sync);

t("REAL DATA: an hour after a sync the chart still opens where it opened (F2)", () => {
  // ITAD stamps every shop's standing price at EXACTLY sync - 365 d, and the
  // client kept only points newer than now - 365 d — so one hour after every
  // sync the twelve opening prices fell out of the window. Most rows
  // changed; this one's lowest/highest went 3.37 / 11.51 -> 13.49 / 13.49
  // because the replay then began with a single shop's price.
  const at = priceSeries(REAL.points, { now: SYNC });
  const later = priceSeries(REAL.points, { now: SYNC + 3600e3 });
  assert.deepEqual(priceStats(later), { ...priceStats(at),
    lowAt: priceStats(later).lowAt },                 // same numbers…
    "first / high / low / last must not move because an hour passed");
  assert.equal(priceStats(at).first, 337, "opens on the cheapest standing price");
  const v = (series) => saleVerdict(REAL.last_price_cents, series, { now: SYNC });
  assert.equal(v(later).text, v(at).text);
  assert.equal(v(later).kind, v(at).kind);
});

t("REAL DATA: the opening price is the cheapest one standing at the window's edge, any day", () => {
  // Checked against an independent brute force rather than against the same
  // loop: for every `now` through the year, the first point must be the
  // cheapest of each shop's newest price at/before the cutoff.
  for (let k = 0; k <= 330; k += 15) {
    const now = SYNC + k * DAY;
    const cutoff = now - 365 * DAY;
    const newest = new Map();
    for (const p of REAL.points) {
      const tm = Date.parse(p.at);
      if (tm > cutoff || p.cents <= 0) continue;
      const prev = newest.get(p.shop);
      if (!prev || tm >= prev.tm) newest.set(p.shop, { tm, cents: p.cents });
    }
    const s = priceSeries(REAL.points, { now });
    if (!newest.size) continue;                       // nothing stood yet
    const expected = Math.min(...[...newest.values()].map((e) => e.cents));
    assert.equal(s[0].cents, expected, `day +${k}`);
    assert.equal(s[0].t, cutoff, `day +${k}: the opening sits at the edge`);
  }
});

console.log(failed ? `\n${failed} test(s) failed` : "\nall passed");
process.exit(failed ? 1 : 0);
