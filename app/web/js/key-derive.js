// "Paste a key": which store a CD key belongs to, from its shape
// alone, and where to redeem it. Pure, Node-tested (tests/js/key-derive.test.mjs).
//
// Every page below was checked when this list was written: Steam and GOG take the key IN the link — Steam's
// account/registerkey?key= fills its form (the login redirect keeps it), GOG's
// redeem page reads /redeem/<code> straight off the path in its own script.
// The others name a page with a box to paste into (Epic's and Blizzard's help
// articles, Microsoft's support page); Ubisoft has no web page at all.
// The key itself is never kept: nothing here stores it, and the one place it
// leaves the page is the store link the user chose.
export const STORES = {
  steam: { name: "Steam", fills: true,
    url: (k) => `https://store.steampowered.com/account/registerkey?key=${encodeURIComponent(k)}`,
    how: "Steam's page opens with the key already filled in — you just press Continue there." },
  gog: { name: "GOG", fills: true,
    url: (k) => `https://www.gog.com/redeem/${encodeURIComponent(k)}`,
    how: "GOG's page opens with the code already filled in — you just press Continue there." },
  epic: { name: "Epic Games",
    url: () => "https://www.epicgames.com/account/code-redemption",
    how: "Epic's page can't be filled in from outside, so orbit copies the key and opens the page.",
    then: "Paste it into the box on Epic's page with Ctrl+V." },
  ubisoft: { name: "Ubisoft Connect", url: null,
    how: "Ubisoft redeems keys only in its app, so orbit copies the key for you.",
    then: "In Ubisoft Connect, open the ☰ menu (top left) → Activate a key, and paste it with Ctrl+V." },
  battlenet: { name: "Battle.net",
    url: () => "https://account.blizzard.com/overview",
    how: "Blizzard's page can't be filled in from outside, so orbit copies the key and opens the page.",
    then: "Paste it into the Redeem a Code box on Blizzard's page with Ctrl+V." },
  microsoft: { name: "Xbox / Microsoft Store",
    url: () => "https://redeem.microsoft.com/",
    how: "Microsoft's page can't be filled in from outside, so orbit copies the code and opens the page.",
    then: "Paste it into the box on Microsoft's page with Ctrl+V." },
};

// Asked in this order when the shape names nobody in particular.
export const ANY_STORE = ["steam", "gog", "epic", "ubisoft", "battlenet", "microsoft"];

const GROUP = "[A-Z0-9]";
const SHAPES = [
  // XXXXX-XXXXX-XXXXX — the Steam key every key shop sells
  [new RegExp(`^${GROUP}{5}(-${GROUP}{5}){2}$`), ["steam"]],
  // five groups of five: an older Steam key, or a Microsoft/Xbox code (whose
  // support page gives exactly this shape)
  [new RegExp(`^${GROUP}{5}(-${GROUP}{5}){4}$`), ["steam", "microsoft"]],
  // GOG's game codes: 18 characters, no dashes
  [new RegExp(`^${GROUP}{18}$`), ["gog"]],
];
// Anything else that still looks like a key: three to six dashed groups of
// three to six, or one unbroken 15–25. These ask which store.
const KEYISH = [new RegExp(`^${GROUP}{3,6}(-${GROUP}{3,6}){2,5}$`),
                new RegExp(`^${GROUP}{15,25}$`)];

/**
 * { key, stores } when `text` is shaped like a CD key, else null.
 * `pasted`: it came off the clipboard rather than being typed for the
 * purpose, so it must be in capitals the way keys are printed — "hello-world-
 * again" has the Steam shape and is not a key.
 */
export function parseKey(text, { pasted = false } = {}) {
  const raw = String(text ?? "").trim();
  if (!raw || raw.length > 40) return null;
  if (pasted && raw !== raw.toUpperCase()) return null;
  const key = raw.toUpperCase();
  const mixed = /[A-Z]/.test(key) && /\d/.test(key);
  for (const [shape, stores] of SHAPES) {
    if (shape.test(key) && (stores[0] === "steam" || mixed)) return { key, stores };
  }
  if (mixed && KEYISH.some((s) => s.test(key))) return { key, stores: [...ANY_STORE] };
  return null;
}

/** "7XK2P-•••••-•••••" — the first group, so the user can tell which key it is. */
export function maskKey(key) {
  const k = String(key ?? "");
  const cut = k.includes("-") ? k.indexOf("-") : Math.min(4, k.length);
  return k.slice(0, cut) + k.slice(cut).replace(/[A-Z0-9]/gi, "•");
}
