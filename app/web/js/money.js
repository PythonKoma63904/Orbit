// The ONE place a price becomes text (r27, "follow Windows").
//
// Until round 27 every screen wrote its own `€${(c / 100).toFixed(2)}` — nine
// of them — and every store reply was assumed to be euros. The currency now
// comes from the region orbit shows prices for (app/region.py, GET /api/region,
// loaded once at start-up and again whenever Settings changes it), and a price
// that carries its own currency (a store card, an ITAD offer) says so.
//
// No imports on purpose: Node-tested straight off disk (tests/js/money.test.mjs).
// "en" formatting keeps the look that was always here — symbol first, a dot for
// decimals ("€9.99", "£9.99", "$9.99") — and writes a currency with no short
// symbol of its own by code or by a distinguishing symbol ("CA$", "PLN").

const DEFAULT = { country: "DE", currency: "EUR", cheap_cap: 5 };
let region = { ...DEFAULT };

/** Adopt the region the server reports (from `GET /api/region`). */
export function setRegion(r) {
  region = { ...DEFAULT, ...(r || {}) };
  if (!/^[A-Z]{3}$/.test(region.currency)) region.currency = DEFAULT.currency;
}

export function getRegion() { return region; }
export function regionCurrency() { return region.currency; }

const formatters = new Map();
function formatter(currency, whole) {
  const key = `${currency}|${whole}`;
  let f = formatters.get(key);
  if (!f) {
    try {
      f = new Intl.NumberFormat("en", {
        style: "currency", currency,
        ...(whole ? { minimumFractionDigits: 0 } : {}),
      });
    } catch {                       // a code Intl has never heard of
      f = new Intl.NumberFormat("en", { style: "currency", currency: "EUR",
        ...(whole ? { minimumFractionDigits: 0 } : {}) });
    }
    formatters.set(key, f);
  }
  return f;
}

/**
 * "€9.99" from cents. `currency` defaults to the chosen region's; a price that
 * knows its own passes it. `whole: true` drops ".00" ("below your €10").
 * "" for a missing price - callers decide what an absent one looks like.
 */
export function fmtMoney(cents, currency, { whole = false } = {}) {
  if (cents == null || cents === "" || !Number.isFinite(Number(cents))) return "";
  const cur = /^[A-Za-z]{3}$/.test(currency || "")
    ? currency.toUpperCase() : region.currency;
  const major = Number(cents) / 100;
  // `whole` only when it IS whole: "€9.50" must not become "€10"
  return formatter(cur, whole && Number.isInteger(major)).format(major);
}

/** The bare symbol ("€", "£", "$") for a currency - an input's prefix. */
export function currencySymbol(currency) {
  const cur = /^[A-Za-z]{3}$/.test(currency || "")
    ? currency.toUpperCase() : region.currency;
  const part = formatter(cur, false).formatToParts(0)
    .find((p) => p.type === "currency");
  return part ? part.value : cur;
}
