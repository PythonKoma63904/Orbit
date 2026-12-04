// Shared card builders for store/deals surfaces (Home "Free to grab" now; the
// Store page later). DOM-only; pure formatting lives in store-format.js.
import { icon } from "./icons.js";
import { appAlert, appConfirm, appPrompt, appChoice } from "./dialogs.js";
import { openExternal, addWishlistItem } from "./api.js";
import { freeCountdown, freeWindow } from "./store-format.js";
import { keyBeatsSale } from "./store-derive.js";
import { spinner } from "./loading.js";
import { esc } from "./text.js";
import { fmtMoney } from "./money.js";

const TAG = { epic: "EPIC", steam: "STEAM", gog: "GOG" };

// What's already on the wishlist, so the ＋ button can start as a check
// instead of lying (round 6). Loaded once per page build; adding
// through these cards keeps it current, and every view rebuilds it on entry.
const onList = new Set();
const norm = (t) => String(t || "").toLowerCase().replace(/[^a-z0-9]/g, "");

export async function loadWishlistState() {
  try {
    const { getWishlist } = await import("./api.js");
    const items = await getWishlist();
    onList.clear();
    for (const it of items || []) onList.add(norm(it.title));
  } catch { /* offline — the buttons just start as a plus */ }
}

export function alreadyWishlisted(title) { return onList.has(norm(title)); }

// A corner "add to wishlist" button for store deal/coming cards. The whole card
// opens the store, so the handler stops propagation. item needs {name,
// store_url, image}. Mirrors the Free card's ＋Wishlist (plus → check on add).
function wishBtnHTML(title = "") {
  const have = alreadyWishlisted(title);
  return `<button class="deal-wish${have ? " on" : ""}"
    data-tip="${have ? "On your wishlist" : "Add to wishlist"}"
    aria-label="${have ? "On your wishlist" : "Add to wishlist"}">${
    icon(have ? "check" : "plus", { size: 15 })}</button>`;
}
function wireWish(el, item) {
  const b = el.querySelector(".deal-wish");
  if (!b) return;
  b.addEventListener("click", async (ev) => {
    ev.stopPropagation();
    if (b.classList.contains("on")) return;
    b.disabled = true; b.innerHTML = spinner();
    try {
      await addWishlistItem({ title: item.name, url: item.store_url, cover_url: item.image });
      onList.add(norm(item.name));
      b.classList.add("on"); b.disabled = false;
      b.dataset.tip = "On your wishlist"; b.setAttribute("aria-label", "On your wishlist");
      b.innerHTML = icon("check", { size: 15 });
    } catch (err) {
      b.disabled = false; b.innerHTML = icon("plus", { size: 15 });
      appAlert(err.message);
    }
  });
}

// A "free to keep" headline card. item = {title,image,was,end,store_url,source}.
export function freeCard(item) {
  const el = document.createElement("article");
  el.className = "free-card";
  const ends = freeCountdown(item.end);
  el.innerHTML = `
    <div class="free-art">
      ${item.image ? `<img loading="lazy" decoding="async" src="${esc(item.image)}" alt="">`
                   : '<div class="ph"></div>'}
      <span class="free-badge">FREE</span>
    </div>
    <div class="free-body">
      <div class="free-ttl">${esc(item.title)} <span class="store-tag">${TAG[item.source] || ""}</span></div>
      <div class="free-meta">
        ${item.was ? `<s>${esc(item.was)}</s>` : ""}
        ${ends ? `<span class="free-ends">${esc(ends)}</span>` : ""}
      </div>
      <div class="free-actions">
        ${item.owned
          ? `<span class="free-have">${icon("check", { size: 14 })} In your library</span>`
          : `<button class="free-claim">Claim</button>
             ${alreadyWishlisted(item.title)
               ? `<span class="free-have">${icon("check", { size: 14 })} On wishlist</span>`
               : `<button class="free-wish ghost">${icon("plus", { size: 14 })} Wishlist</button>`}`}
      </div>
    </div>`;
  // claimed already? the card stops nagging (it used to keep a Claim button
  // on a game that had been in the library for days)
  if (item.owned) {
    el.classList.add("have");
    el.addEventListener("click", (ev) => {
      if (!ev.target.closest("button")) openExternal(item.store_url).catch(() => {});
    });
    return el;
  }
  el.querySelector(".free-claim").addEventListener("click",
    () => openExternal(item.store_url).catch(() => {}));
  el.querySelector(".free-wish")?.addEventListener("click", async (ev) => {
    const b = ev.currentTarget;
    b.disabled = true; b.innerHTML = `${spinner()} Adding…`;
    try {
      await addWishlistItem({ title: item.title, url: item.store_url, cover_url: item.image });
      onList.add(norm(item.title));
      b.textContent = "On wishlist ✓";
    } catch (err) { b.disabled = false; b.textContent = err.message; }
  });
  // Whole card opens the store (except when a button was clicked).
  el.addEventListener("click", (ev) => {
    if (ev.target.closest("button")) return;
    openExternal(item.store_url).catch(() => {});
  });
  return el;
}

// A small "free next week" tile. item also carries {start}.
export function nextFreeCard(item) {
  const el = document.createElement("article");
  el.className = "next-card";
  el.innerHTML = `
    <div class="next-art">${item.image
      ? `<img loading="lazy" src="${esc(item.image)}" alt="">` : '<div class="ph"></div>'}</div>
    <div class="next-body">
      <div class="next-ttl">${esc(item.title)}</div>
      <div class="next-when">${esc(freeWindow(item.start, item.end))} · ${TAG[item.source] || ""}</div>
    </div>`;
  el.addEventListener("click", () => openExternal(item.store_url).catch(() => {}));
  return el;
}

// Progressive cheapest-key line: given {appid: {amount,currency,shop,url}},
// add a key-price line to each deal card whose key price beats its sale price.
export function applyKeyPrices(container, priceMap) {
  if (!priceMap) return;
  for (const card of container.querySelectorAll(".deal-card[data-appid]")) {
    const p = priceMap[card.dataset.appid];
    // "beats the sale price" only means something in ONE currency (derive F11):
    // the card says which currency its price is in, the key price says its own
    // "" = the card never knew its price (unknown); "0" = free. `Number("")` is
    // 0, so the two have to be told apart BEFORE the number is made (S23a).
    const raw = card.dataset.final;
    const finalCents = raw === "" || raw == null ? null : Number(raw);
    if (!keyBeatsSale(p, finalCents, card.dataset.currency)) continue;
    if (card.querySelector(".deal-key")) continue;
    const meta = card.querySelector(".deal-meta");
    if (!meta) continue;
    const a = document.createElement("a");
    a.className = "deal-key";
    a.href = "#";
    a.innerHTML = `${icon("key", { size: 13 })} ${fmtMoney(Math.round(p.amount * 100), p.currency)}` +
      (p.shop ? ` · ${esc(p.shop)}` : "");
    a.addEventListener("click", (ev) => {
      ev.preventDefault(); ev.stopPropagation();
      openExternal(p.url).catch(() => {});
    });
    meta.appendChild(a);
  }
}

// "€9.99" from cents — the shared price formatter IS money.js (r27); this name
// stays because every Store surface already imports it from here.
export const fmtPrice = fmtMoney;

// Store-deal card (capsule art + discount badge + price) — opens the store page.
export function dealCard(d) {
  const el = document.createElement("article");
  el.className = "deal-card";
  el.dataset.appid = d.appid ?? "";
  el.dataset.final = d.final_price ?? "";
  el.dataset.currency = d.currency ?? "";
  el.innerHTML = `
    ${d.image ? `<img class="deal-art" loading="lazy" decoding="async" src="${esc(d.image)}" alt="">`
              : '<div class="deal-art ph"></div>'}
    <div class="deal-shade"></div>
    ${d.discount_percent ? `<span class="deal-badge">-${d.discount_percent}%</span>` : ""}
    ${wishBtnHTML(d.name)}
    <div class="deal-meta">
      <span class="deal-name">${esc(d.name)}${d.source === "epic" ? ' <span class="store-tag">EPIC</span>' : ""}</span>
      <span class="deal-price">
        ${d.original_price && d.discount_percent
          ? `<s>${fmtPrice(d.original_price, d.currency)}</s>` : ""}
        <b>${fmtPrice(d.final_price, d.currency)}</b></span>
    </div>`;
  // If the wide header art 404s, fall back to the always-present search capsule.
  const art = el.querySelector("img.deal-art");
  if (art && d.image_fallback) {
    art.addEventListener("error", () => { art.src = d.image_fallback; }, { once: true });
  }
  el.addEventListener("click", async () => {
    try { await openExternal(d.store_url); } catch (err) { appAlert(err.message); }
  });
  wireWish(el, d);
  return el;
}

// Coming-soon card. item = {name,image,release_date,store_url,_reason?}.
export function comingCard(item) {
  const el = document.createElement("article");
  el.className = "deal-card coming-card";
  el.innerHTML = `
    ${item.image ? `<img class="deal-art" loading="lazy" decoding="async" src="${esc(item.image)}" alt="">`
                 : '<div class="deal-art ph"></div>'}
    <div class="deal-shade"></div>
    ${wishBtnHTML(item.name)}
    <div class="deal-meta">
      <span class="deal-name">${esc(item.name)}</span>
      <span class="coming-when">${esc(item.release_date || "Coming soon")}</span>
      ${item._reason ? `<span class="coming-reason">Because you play ${esc(item._reason)}</span>` : ""}
    </div>`;
  el.addEventListener("click", () => openExternal(item.store_url).catch(() => {}));
  wireWish(el, item);
  return el;
}
