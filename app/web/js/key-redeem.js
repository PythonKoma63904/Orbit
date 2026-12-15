// "Paste a key". Ctrl+V of something shaped like a CD key anywhere
// outside a text field — or "Redeem a key" in the command palette — opens an
// orbit dialog that names the store from the key's shape (key-derive.js) and
// opens that store's redeem page: Steam and GOG with the key filled in, the
// others with the key copied for the user to paste.
//
// The key lives only in this module's local variables for as long as the
// dialog is open. Nothing stores it and nothing logs it: the one place it
// leaves the page is the redeem link sent to /api/open-url as a POST body, and
// orbit records no request bodies (tests/test_key_redeem.py).
import { appAlert, appChoice, appPrompt } from "./dialogs.js";
import { openExternal } from "./api.js";
import { copyText } from "./clipboard.js";
import { STORES, maskKey, parseKey } from "./key-derive.js";

const EDITABLE = 'input, textarea, select, [contenteditable=""], [contenteditable="true"]';
const editable = (el) => !!el && (el.isContentEditable || !!el.closest?.(EDITABLE));

// Something already owns the screen: a dialog, a pop-up, couch mode.
function busy() {
  if (document.querySelector(".fs2")) return true;
  return [...document.querySelectorAll(".overlay, .cmdk-overlay")]
    .some((o) => getComputedStyle(o).display !== "none");
}

// Bound once, at module level (app.js imports this module once).
document.addEventListener("paste", (e) => {
  if (e.defaultPrevented || editable(e.target) || editable(document.activeElement)
      || busy()) return;
  const found = parseKey(e.clipboardData?.getData("text"), { pasted: true });
  if (!found) return;
  e.preventDefault();
  redeemKey(found, { pasted: true });
});

/** The command palette's "Redeem a key": the user types or pastes it into a box. */
export async function askForKey() {
  const typed = await appPrompt({
    title: "Redeem a key",
    label: "Paste the key — orbit works out which store it's for.",
    placeholder: "XXXXX-XXXXX-XXXXX",
  });
  if (typed == null || !String(typed).trim()) return;
  const found = parseKey(typed);
  if (!found) {
    appAlert("That doesn't look like a game key. Keys are groups of capital "
      + "letters and numbers, like XXXXX-XXXXX-XXXXX.", { title: "Redeem a key" });
    return;
  }
  redeemKey(found);
}

export async function redeemKey(found, { pasted = false } = {}) {
  const shown = maskKey(found.key);
  const lead = pasted ? `You pasted ${shown}.` : `The key ${shown}:`;
  const cancel = pasted ? "Not a key" : "Cancel";
  let pick;
  if (found.stores.length === 1) {
    const s = STORES[found.stores[0]];
    pick = await appChoice({
      title: `That's a ${s.name} key`,
      message: `${lead} ${s.how}`,
      options: [{ label: `Redeem on ${s.name}`, value: found.stores[0], kind: "primary" }],
      cancel,
    });
  } else {
    const names = found.stores.map((id) => STORES[id].name);
    pick = await appChoice({
      title: names.length === 2 ? `${names[0]} or ${names[1]}?`
        : "Which store is this key for?",
      message: `${lead} Its shape fits ${names.length === 2 ? "both" : "more than one"
      } — pick the store you got it for.`,
      options: found.stores.map((id, i) => ({
        label: STORES[id].name, value: id, kind: i === 0 ? "primary" : "ghost" })),
      cancel,
    });
  }
  if (!pick || !STORES[pick] || !found.stores.includes(pick)) return;
  await sendTo(STORES[pick], found.key);
}

async function sendTo(s, key) {
  try {
    if (s.fills) { await openExternal(s.url(key)); return; }
    if (!await copy(key)) return;
    if (!s.url) {         // Ubisoft: no page to land on, so the steps stay up
      appAlert(`The key is copied. ${s.then}`, { title: `Redeem on ${s.name}` });
      return;
    }
    await openExternal(s.url(key));
    const { showToast } = await import("./toast.js");
    showToast({ title: "Key copied", body: s.then, icon: "key", ttl: 8000 });
  } catch (e) { appAlert(e.message); }
}

// The clipboard, or — if Windows refuses it — the key in a box to copy by hand.
const copy = (key) => copyText(key, { title: "Copy the key",
  label: "orbit couldn't reach the clipboard. Select the key and press Ctrl+C:" });
