// Unit tests for app/web/js/wishlist-alert.js — the one price-alert prompt text,
// validator and summary the wishlist card's bell and the detail page share
// (audit V2-01). Run directly: `node tests/js/wishlist-alert.test.mjs`, or via
// pytest (test_wishlist_alert_js.py).
import assert from "node:assert/strict";
import { ALERT_HINT, ALERT_BAD_PRICE, parseAlertPrice, alertSummary, alertState,
         alertMoney, alertPausedTip, alertToday }
  from "../../app/web/js/wishlist-alert.js";

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

t("a plain price becomes whole cents, dot or comma", () => {
  assert.deepEqual(parseAlertPrice("19.99"), { ok: true, cents: 1999 });
  assert.deepEqual(parseAlertPrice("19,99"), { ok: true, cents: 1999 });
  assert.deepEqual(parseAlertPrice("40"), { ok: true, cents: 4000 });
  assert.deepEqual(parseAlertPrice(" 7.5 "), { ok: true, cents: 750 });
  assert.deepEqual(parseAlertPrice(".5"), { ok: true, cents: 50 });
  assert.deepEqual(parseAlertPrice("5."), { ok: true, cents: 500 });
  assert.equal(parseAlertPrice("19.999").cents, 2000);        // never a fractional cent
});

t("today's price starts the dialog's sentence, and an unknown one says nothing", () => {
  assert.equal(alertToday({ title: "Hades", last_price_cents: 999 }), '"Hades" is €9.99 today. ');
  assert.equal(alertToday({ title: "Hades", last_price_cents: null }), "");
  assert.equal(alertToday({ title: "Hades" }), "");
  assert.equal(alertToday({ title: "Hades", last_price_cents: 0 }), "", "never €0.00");
  assert.equal(alertToday(null), "");
});

t("empty is an answer: no price of the user's own", () => {
  assert.deepEqual(parseAlertPrice(""), { ok: true, cents: null });
  assert.deepEqual(parseAlertPrice("   "), { ok: true, cents: null });
  assert.deepEqual(parseAlertPrice(null), { ok: true, cents: null });
});

t("0 is accepted by BOTH views now — the server takes it (0 = only when free)", () => {
  // The card accepted 0 and the detail page rejected it; the server accepts it.
  assert.deepEqual(parseAlertPrice("0"), { ok: true, cents: 0 });
  assert.deepEqual(parseAlertPrice("0.00"), { ok: true, cents: 0 });
});

t("anything that is not a plain number is refused, never read as 'clear'", () => {
  // `Number("€40")` is NaN. On the detail page that once silently CLEARED the
  // alert and stopped the game being watched.
  for (const bad of ["€40", "40 EUR", "-5", "1e3", "abc", "12.5.3", "1,234.50", "NaN",
                     "Infinity", "0x10", "99999999999999999999"]) {
    assert.equal(parseAlertPrice(bad).ok, false, JSON.stringify(bad));
    assert.equal(parseAlertPrice(bad).cents, null);
  }
  assert.match(ALERT_BAD_PRICE, /19\.99/);
});

t("the hint is ONE sentence and true for both tiers", () => {
  // What the backend does with no price of the user's own (app/wishlist_prices.py):
  // Must rows alert on every real sale, Someday rows only at an all-time low.
  // It must never say "stop alerting" (it does not) or "any price drop" (a
  // Someday row ignores most of them).
  assert.match(ALERT_HINT, /Must/);
  assert.match(ALERT_HINT, /Someday/);
  assert.match(ALERT_HINT, /all-time low/);
  assert.doesNotMatch(ALERT_HINT, /stop/i);
  assert.doesNotMatch(ALERT_HINT, /any price drop/i);
  assert.equal((ALERT_HINT.match(/[.!?](\s|$)/g) || []).length, 1);
});

t("the summary says what the row WILL do, per tier", () => {
  assert.equal(alertSummary({ alert_below_cents: 1000 }), "alert below €10.00");
  assert.equal(alertSummary({ alert_below_cents: 0 }), "alert below €0.00");   // 0 is a price
  assert.equal(alertSummary({ tier: "must" }), "alerts on every real sale");
  assert.equal(alertSummary({}), "alerts on every real sale");                // Must is the default
  assert.equal(alertSummary({ tier: "someday" }), "alerts only at an all-time low");
  assert.equal(alertSummary(null), "alerts on every real sale");
  // never the old, wrong claim
  for (const tier of ["must", "someday", undefined]) {
    assert.doesNotMatch(alertSummary({ tier }), /no price alert/i);
  }
});


t("an alert lives in the currency it was typed in (r27)", () => {
  const eurAlert = { alert_below_cents: 1000 };                  // legacy: euros
  assert.equal(alertState(eurAlert), "on");
  assert.equal(alertMoney(eurAlert), "€10.00");
  const gbp = { alert_below_cents: 700, alert_currency: "GBP", alert_active: true };
  assert.equal(alertMoney(gbp), "£7.00");
  assert.equal(alertSummary(gbp), "alert below £7.00");
});

t("an alert in another currency than the prices is PAUSED, never converted", () => {
  const paused = { alert_below_cents: 1000, alert_active: false };
  assert.equal(alertState(paused), "paused");
  assert.match(alertSummary(paused), /paused/);
  assert.match(alertSummary(paused), /€10\.00/);                 // still says what it was
  assert.match(alertPausedTip(paused, "GBP"), /set in EUR.*GBP now.*paused/);
  assert.equal(alertState({ alert_below_cents: null }), "none");
  assert.equal(alertState(null), "none");
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
console.log("\nall wishlist-alert tests passed");
