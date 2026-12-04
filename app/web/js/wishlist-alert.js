// The price alert a wishlist row can carry — ONE sentence, ONE validator and ONE
// prompt, shared by the card's bell and the detail page's button.
//
// They used to be two hand-written copies that disagreed (V2-01): the card said
// "Leave empty to alert on any price drop", the detail page said "Leave empty to
// stop alerting" and printed "no price alert set" — and the backend does neither
// of those. A row with no price of the user's own is NOT silent:
//   · a ★ Must row alerts on every real sale,
//   · a Someday row alerts only at an all-time low
// (`app/wishlist_prices.py`). A price the user typed is the authority and replaces both
// rules. The validator disagreed too: the card accepted 0, the page rejected it,
// and the server accepts it (0 = "only when it is free").
//
import { fmtMoney, currencySymbol } from "./money.js";

// Pure apart from `askAlertPrice`, which loads the dialogs on demand so a Node
// test can import this file (tests/js/wishlist-alert.test.mjs).

// One sentence that is true for BOTH tiers.
export const ALERT_HINT = "Leave empty to use the default — every real sale for "
  + "Must-have games, only an all-time low for Someday ones.";

export const ALERT_BAD_PRICE = "Please enter a price like 19.99 (or leave it empty).";

/**
 * What the user typed → {ok, cents}. Empty is a valid answer (no price of their own →
 * `cents: null`); so is 0. A comma works as the decimal mark. Anything that is
 * not a plain number — "€40", "40 EUR", "1e3", "-5" — is refused rather than
 * guessed at: `Number("€40")` is NaN, and treating that as "clear" once silently
 * stopped a game being watched.
 */
export function parseAlertPrice(raw) {
  const text = String(raw ?? "").trim();
  if (text === "") return { ok: true, cents: null };
  if (!/^(\d+([.,]\d*)?|[.,]\d+)$/.test(text)) return { ok: false, cents: null };
  const cents = Math.round(Number(text.replace(",", ".")) * 100);
  return Number.isSafeInteger(cents) ? { ok: true, cents } : { ok: false, cents: null };
}

/**
 * "none" | "on" | "paused". A typed price lives in the currency it was typed
 * in (`alert_currency`; NULL = euros, every alert from before regions). When
 * the prices are in another currency the alert says nothing about them - it is
 * PAUSED, not converted at a guessed rate, and it comes back if the user switches
 * back. The server decides (`alert_active`); an item without the field (an old
 * reply, a hand-built row) counts as active.
 */
export function alertState(item) {
  if (!item || item.alert_below_cents == null) return "none";
  return item.alert_active === false ? "paused" : "on";
}

/** The user's typed price, written in the currency it was typed in. */
export const alertMoney = (item, opts) =>
  fmtMoney(item.alert_below_cents, item.alert_currency || "EUR", opts);

/** The bell's sentence when the alert is paused - what happened and what to do. */
export function alertPausedTip(item, currency) {
  return `Your ${alertMoney(item)} alert was set in ${item.alert_currency || "EUR"}, `
    + `and prices are in ${currency} now - so it is paused (it comes back if you `
    + `switch back). Click to set a new price.`;
}

/** What the row will do about prices, in the app's words — for "why it's on your list". */
export function alertSummary(item) {
  if (alertState(item) === "on") return `alert below ${alertMoney(item)}`;
  if (alertState(item) === "paused") return `alert paused (${alertMoney(item)} was set in ${item.alert_currency || "EUR"})`;
  return item && item.tier === "someday"
    ? "alerts only at an all-time low"
    : "alerts on every real sale";
}

/**
 * What the game costs today, as the start of the dialog's sentence, so the user can
 * type a target relative to it (qa30-alert-price): `"Hades" is €9.99 today.`
 * Empty when no price is known — a missing price is never written as €0.00.
 * The snapshot is always in the region's currency (`adopt_currency` forgets
 * any other), so no currency is passed.
 */
export function alertToday(item) {
  const cents = item?.last_price_cents;
  return cents > 0 ? `"${item.title}" is ${fmtMoney(cents)} today. ` : "";
}

/**
 * Ask the user for the price. Resolves to `null` when nothing should change (cancelled,
 * or the answer was not a price and the user has been told so), otherwise
 * `{ cents }` — a whole number of cents, or `null` for "use the default".
 */
export async function askAlertPrice(item) {
  const { appPrompt, appAlert } = await import("./dialogs.js");
  // only a price in TODAY's currency is a starting point worth editing
  const current = alertState(item) === "on"
    ? (item.alert_below_cents / 100).toFixed(2) : "";
  const raw = await appPrompt({
    title: "Price alert",
    label: alertToday(item)
      ? `${alertToday(item)}Alert when it drops below ${currencySymbol()} …`
      : `Alert when "${item.title}" drops below ${currencySymbol()} …`,
    // the example in the empty box is today's price when there is one: "19.99"
    // under "€4.49 today" read like a suggestion to set it above the price
    value: current, hint: ALERT_HINT,
    placeholder: item.last_price_cents > 0 ? (item.last_price_cents / 100).toFixed(2) : "19.99" });
  if (raw === null) return null;                    // cancelled
  const parsed = parseAlertPrice(raw);
  if (!parsed.ok) { appAlert(ALERT_BAD_PRICE); return null; }
  return { cents: parsed.cents };
}
