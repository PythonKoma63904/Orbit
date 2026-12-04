// Unit tests for app/web/js/money.js — the one formatter every price goes
// through (r27). Run directly or via pytest (test_money_js.py would be the
// node_suites runner; see tests/node_suites.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const src = readFileSync(join(here, "../../app/web/js/money.js"), "utf8");
const m = await import("data:text/javascript," + encodeURIComponent(src));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

t("before any region is known it is Germany's euros, as it always was", () => {
  assert.equal(m.fmtMoney(999), "€9.99");
  assert.equal(m.fmtMoney(0), "€0.00");
  assert.equal(m.fmtMoney(123456), "€1,234.56");
});

t("a price that names its own currency is written in it", () => {
  assert.equal(m.fmtMoney(999, "GBP"), "£9.99");
  assert.equal(m.fmtMoney(999, "USD"), "$9.99");
  assert.equal(m.fmtMoney(999, "EUR"), "€9.99");
  assert.equal(m.fmtMoney(1999, "CAD"), "CA$19.99");
});

t("the region decides when a price does not say", () => {
  m.setRegion({ country: "GB", currency: "GBP" });
  assert.equal(m.fmtMoney(999), "£9.99");
  assert.equal(m.fmtMoney(999, "EUR"), "€9.99");        // its own wins
  m.setRegion({ country: "JP", currency: "JPY" });
  assert.equal(m.fmtMoney(198000), "¥1,980");            // no decimals in yen
  assert.equal(m.fmtMoney(198000, "JPY", { whole: true }), "¥1,980");
  m.setRegion({ country: "DE", currency: "EUR" });
});

t("whole drops .00 and only .00", () => {
  assert.equal(m.fmtMoney(1000, "EUR", { whole: true }), "€10");
  assert.equal(m.fmtMoney(950, "EUR", { whole: true }), "€9.50");
});

t("a missing price is an empty string, never 'NaN' or '€0.00'", () => {
  for (const v of [null, undefined, "", NaN, "abc"]) assert.equal(m.fmtMoney(v), "");
});

t("a currency Intl has never heard of cannot blank a price", () => {
  assert.equal(m.fmtMoney(500, "EURO"), "€5.00");
  m.setRegion({ currency: "nonsense" });
  assert.equal(m.getRegion().currency, "EUR");
  m.setRegion({ country: "DE", currency: "EUR" });
});

t("currencySymbol follows the same rules", () => {
  assert.equal(m.currencySymbol("EUR"), "€");
  assert.equal(m.currencySymbol("GBP"), "£");
  assert.equal(m.currencySymbol(), "€");
});

if (failed) { console.error(`${failed} failed`); process.exit(1); }
