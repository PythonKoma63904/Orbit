// Couch's Store: six tabs — On sale · DLC deals · Free to
// grab · Coming soon · Cheap · Game Pass. Each tab loads its own data the first
// time it is shown and keeps it for the couch visit. Moved out of
// views/fullscreen.js ; the tabs are the desktop Store's, plus Game Pass.
//
// Shelves, not a wall: the same `.fs-shelf`/`.fs-row` components Home uses, so
// the edge fade, the focus-lift reserve and the whole-card fit come with them.
// A row with nothing in it is not rendered at all.
//
// ONE button per action, and LT means the same thing it means on a game card:
// "put this on / take this off my list". A opens the store page.
//
// A failed load is NEVER remembered as an answer : an unreachable
// tab keeps no cache, so the next visit asks again, and says it could not
// reach the store rather than "nothing on sale".
import { openExternal, getWishlist, addWishlistItem, deleteWishlistItem,
         getStoreFree, getStoreOnsale, getStoreUpcoming, getStoreCheap,
         getDlcDeals, getGamepassCatalog } from "../../api.js";
import { moveShelfFocus } from "../../fs-input.js";
import { loadWishlistState, alreadyWishlisted, fmtPrice } from "../../store-cards.js";
import { mediaUrl, WIDTHS } from "../../game-art.js";
import { esc } from "../../text.js";
import { freeCountdown } from "../../store-format.js";
import { getRegion, fmtMoney } from "../../money.js";
import { blip, couchError, centerCardInRow, scrollShelf } from "../parts.js";

export const STORE_TABS = [
  { id: "onsale", label: "On sale" },
  { id: "dlc", label: "DLC deals" },
  { id: "free", label: "Free to grab" },
  { id: "coming", label: "Coming soon" },
  { id: "cheap", label: "Cheap" },
  { id: "gamepass", label: "Game Pass" },
];

const UNREACHABLE = "Couldn't reach the store right now.";
const EMPTY = {
  onsale: "No store sales right now — check back soon.",
  dlc: "No DLC of your games is on sale right now — check back soon.",
  free: "Nothing free to claim right now.",
  coming: "No upcoming games to show right now — check back soon.",
  cheap: "No games under the cheap line in the current sales.",
};
const NEEDS_KEY = "DLC deals need a free IsThereAnyDeal key — add it on the desktop, in Settings → General.";
const GAMEPASS_DOWN = "Couldn't load the Game Pass catalog right now — it's an unofficial source, so it may be temporarily unavailable.";

// One shape for every wishlist card, so a single builder paints every wishlist row.
export function wishItem(it) {
  const price = it.last_price_cents != null
    ? `${it.last_price_cut ? `−${it.last_price_cut}% ` : ""}${fmtPrice(it.last_price_cents, it.currency)}`
    : null;
  return { kind: "wish", id: it.id, title: it.title, url: it.url,
    art: mediaUrl(it.cover_path, WIDTHS.cover) || null,
    cut: it.last_price_cut || 0, price, sale: !!it.last_price_cut,
    flag: it.tier === "someday" ? "Someday" : "★ Must",
    someday: it.tier === "someday",
    note: it.owned ? "In your library" : it.last_price_shop || null };
}

// "Free" IS the price on a free card (the first cut printed `was €17.99` there).
const freeItem = (o) => ({ kind: "free", title: o.title, url: o.store_url,
  art: o.image || null, free: true, price: "Free", sale: true,
  note: [o.was ? `was ${o.was}` : null, freeCountdown(o.end) || null]
    .filter(Boolean).join(" · ") || null,
  owned: !!o.owned });
const dealItem = (d) => ({ kind: "deal", title: d.name, url: d.store_url,
  art: d.image || null, cut: d.discount_percent || 0, sale: !!d.discount_percent,
  price: fmtPrice(d.final_price, d.currency) || null,
  note: d.original_price && d.discount_percent
    ? `was ${fmtPrice(d.original_price, d.currency)}` : null });
const comingItem = (o) => ({ kind: "coming", title: o.name, url: o.store_url,
  art: o.image || null, note: o.release_date || "Coming soon" });
// A DLC of a game the user owns: the price is in the region's currency, the note says which game.
const dlcItem = (d) => ({ kind: "deal", title: d.name, url: d.url,
  art: d.cover || null, cut: d.cut || 0, sale: !!d.cut,
  price: fmtMoney(d.cents) || null,
  note: `you own ${d.game}` });
const gamepassItem = (g) => ({ kind: "gp", title: g.title, url: g.store_url,
  art: g.cover || null, note: "Game Pass" });

// Card SHAPE follows the artwork: a wishlist entry carries a portrait cover;
// a store carries a 16:9 capsule, so store rows are `wide` (see the note in
// storeCardHTML). Same family as the stretched logo.
function rowsFor(tab, d) {
  const rows = [];
  const push = (label, items, wide) => { if (items.length) rows.push({ label, items, wide: !!wide }); };
  if (tab === "onsale") {
    push("Your wishlist", d.wishlist.map(wishItem));
    push("On sale", d.deals.slice(0, 24).map(dealItem), true);
  } else if (tab === "dlc") push("Expansions on sale", d.deals.map(dlcItem), true);
  else if (tab === "free") push("Free to grab", [...(d.free.epic_now || []), ...(d.free.steam || []),
    ...(d.free.gog || [])].map(freeItem), true);
  else if (tab === "coming") push("Coming soon", d.upcoming.slice(0, 24).map(comingItem), true);
  else if (tab === "cheap") push("Cheap", d.deals.map(dealItem), true);
  else if (tab === "gamepass") push("PC Game Pass", d.games.map(gamepassItem), true);
  return rows;
}

// The rows of a shelf page, painted with the shared card markup. Exported so the
// wishlist page draws its shelves with the same cards.
export function storeShelvesHTML(rows, pos, arrive = false) {
  return `<div class="fs-shelves fs-store-shelves${arrive ? " arrive" : ""}" id="fs-shelves">${rows.map((r, ri) => `
    <div class="fs-shelf">
      <h3>${esc(r.label)}</h3>
      <div class="fs-row${r.wide ? " wide" : ""}" data-row="${ri}">${r.items.map((it, ci) =>
        storeCardHTML(it, ci, r.wide, ri === pos.row && ci === pos.col)).join("")}</div>
    </div>`).join("")}</div>`;
}

// The worst-case card carries all four of them at once: a cut badge top-left,
// a flag top-right, and — in ONE flex row, so they cannot land on each other —
// a price and a note. The price is `flex: none`: a number is never the thing
// that gets ellipsised (half a price is a WRONG price); the title yields.
export function storeCardHTML(it, ci, wide, focused) {
  const flag = it.kind === "wish" ? it.flag
    : onWishlistOf(it) ? "✓ Wishlisted" : "";
  return `<article class="fs-card fs-wl-card${wide ? " wide" : ""}${focused ? " focus" : ""}"
      data-col="${ci}" style="--i:${Math.min(ci, 8)}">
    ${it.art ? `<img loading="lazy" src="${esc(it.art)}" alt="">`
             : `<div class="ph"><span>${esc(it.title)}</span></div>`}
    <div class="fs-wl-shade"></div>
    ${it.free ? `<span class="fs-wl-cut fs-wl-free">FREE</span>`
      : it.cut ? `<span class="fs-wl-cut">−${it.cut}%</span>` : ""}
    ${flag ? `<span class="fs-wl-flag${it.someday ? " someday" : ""}">${esc(flag)}</span>` : ""}
    <div class="fs-wl-cap">
      <span class="fs-wl-ttl">${esc(it.title)}</span>
      <div class="fs-wl-meta">
        ${it.price ? `<b class="fs-wl-price${it.sale ? " on-sale" : ""}">${esc(it.price)}</b>` : ""}
        ${it.note ? `<span class="fs-wl-note">${esc(it.note)}</span>` : ""}
      </div>
    </div>
  </article>`;
}

// Is this card already on the wishlist? A wishlist card trivially is; a store
// card asks the shared set in store-cards.js (the desktop's single source).
function onWishlistOf(it) { return !!it && (it.kind === "wish" || alreadyWishlisted(it.title)); }

export function install(c) {
  const { stage, view } = c;
  let storeRows = [], storePos = { row: 0, col: 0 };
  const tabRows = {};          // tab → rows, only once that tab answered
  const tabNote = {};          // tab → what an empty / unreachable tab says
  const loading = new Set();
  let storeArrived = false;

  const tabOf = (entry = c.stack.stageTop()) => entry.tab || "onsale";

  // Fetch one tab. Throws (or resolves unreachable) — and a failure caches nothing.
  async function fetchTab(tab) {
    if (tab === "onsale") {
      await loadWishlistState();          // so ＋ starts as ✓ where it should
      const [wl, sale] = await Promise.all([getWishlist(), getStoreOnsale(0)]);
      return { wishlist: wl || [], deals: sale.unavailable ? null : (sale.deals || []) };
    }
    if (tab === "dlc") {
      const res = await getDlcDeals();
      return { deals: res.unavailable && !(res.deals || []).length ? null : (res.deals || []),
               needsKey: !!res.needs_key };
    }
    if (tab === "free") {
      const d = await getStoreFree();
      return { free: d.unavailable ? null : d };
    }
    if (tab === "coming") {
      const r = await getStoreUpcoming();
      return { upcoming: r.unavailable ? null : (r.upcoming || []) };
    }
    if (tab === "cheap") {
      const cap = getRegion().cheap_cap ?? 5;
      const r = await getStoreCheap(0, cap);
      return { deals: r.unavailable ? null : (r.deals || []) };
    }
    const { games } = await getGamepassCatalog();
    return { games: games || [] };
  }

  // Did the tab's answer say the store could not be asked? (then: no cache)
  function unreachable(tab, d) {
    if (tab === "onsale") return d.deals === null;
    if (tab === "dlc") return d.deals === null;
    if (tab === "free") return d.free === null;
    if (tab === "coming") return d.upcoming === null;
    if (tab === "cheap") return d.deals === null;
    return !d.games.length;
  }

  async function loadTab(tab = tabOf()) {
    if (tabRows[tab] || loading.has(tab)) return;
    loading.add(tab);
    let d;
    try {
      d = await fetchTab(tab);
    } catch {
      d = null;
    } finally { loading.delete(tab); }
    if (!view.isConnected) return;
    if (!d || unreachable(tab, d)) {
      tabNote[tab] = tab === "gamepass" ? GAMEPASS_DOWN : UNREACHABLE;
    } else {
      tabRows[tab] = rowsFor(tab, d);
      tabNote[tab] = !tabRows[tab].length
        ? (tab === "dlc" && d.needsKey ? NEEDS_KEY : EMPTY[tab]) : null;
    }
    if (c.stageAt("store") && tabOf(c.stack.stageTop()) === tab) renderStore();
  }

  const storeFocused = () => storeRows[storePos.row]?.items[storePos.col] || null;

  let lastTab = null;
  function renderStore(entry = c.stack.stageTop()) {
    const tab = tabOf(entry);
    if (tab !== lastTab) { lastTab = tab; storePos = { row: 0, col: 0 }; }
    storeRows = tabRows[tab] || [];
    if (storePos.row >= storeRows.length) storePos = { row: 0, col: 0 };
    stage.className = "fs-stage fs-storeview";
    const { currency, country } = getRegion();
    const region = `<p class="fs-region">Prices in ${esc(currency)} (${esc(country)}) — change it on the desktop</p>`;
    // Still fetching: shelves of placeholder cards in the real cards' own
    // classes and sizes, so the page holds its shape.
    if (!tabRows[tab]) {
      if (loading.has(tab) || !tabNote[tab]) {
        stage.innerHTML = region + storeSkeletonHTML();
        c.renderActbar();
        if (!loading.has(tab)) loadTab(tab);
        return;
      }
      // The store answered "nothing", or could not be asked: say which.
      stage.innerHTML = `${region}<div class="fs-empty">${esc(tabNote[tab])}</div>`;
      c.renderActbar();
      return;
    }
    // The first real paint fades in, card by card along each row — once.
    const arrive = !storeArrived;
    storeArrived = true;
    stage.innerHTML = region + (storeRows.length
      ? storeShelvesHTML(storeRows, storePos, arrive)
      : `<div class="fs-empty">${esc(tabNote[tab] || EMPTY[tab])}</div>`);
    // A store's capsule URL that 404s painted the browser's broken-image icon
    // on a TV-sized card. Fall back to the title placeholder an art-less card wears.
    for (const img of stage.querySelectorAll(".fs-wl-card > img"))
      img.addEventListener("error", () => {
        const ph = document.createElement("div");
        ph.className = "ph";
        ph.innerHTML = `<span>${esc(img.closest(".fs-wl-card")
          ?.querySelector(".fs-wl-ttl")?.textContent ?? "")}</span>`;
        img.replaceWith(ph);
      }, { once: true });
    for (const el of stage.querySelectorAll(".fs-wl-card"))
      el.addEventListener("click", () => {
        storePos = { row: Number(el.closest(".fs-row").dataset.row),
                     col: Number(el.dataset.col) };
        paintStoreFocus();
        openStoreItem();
      });
    scrollShelf(stage, storePos.row);
    c.washImage(storeFocused()?.art || null, true);
    c.renderActbar();
  }
  function storeSkeletonHTML() {
    const shelf = (n, wide) => `
      <div class="fs-shelf">
        <h3><span class="skel fs-skel-h"></span></h3>
        <div class="fs-row${wide ? " wide" : ""}">${Array.from({ length: n }, (_, i) =>
          `<article class="fs-card fs-wl-card${wide ? " wide" : ""} fs-skel" style="--i:${i}"
             aria-hidden="true"><div class="skel"></div></article>`).join("")}</div>
      </div>`;
    return `<div class="fs-shelves fs-store-shelves fs-store-loading">${
      shelf(9, false)}${shelf(6, true)}${shelf(6, true)}</div>`;
  }
  function paintStoreFocus() {
    stage.querySelectorAll(".fs-wl-card.focus").forEach((el) => el.classList.remove("focus"));
    const row = stage.querySelector(`.fs-row[data-row="${storePos.row}"]`);
    const card = row?.children[storePos.col];
    if (card) { card.classList.add("focus"); centerCardInRow(row, card); }
    scrollShelf(stage, storePos.row);
    c.renderActbar();
    clearTimeout(c.wallSettle);
    c.wallSettle = setTimeout(() => {
      if (c.stageAt("store")) c.washImage(storeFocused()?.art || null);
    }, 150);
  }
  function openStoreItem() {
    const it = storeFocused();
    if (!it || !it.url) return;
    blip("select");
    openExternal(it.url).catch((err) => couchError("Couldn't open the store page", err));
  }
  // LT on this screen: add a store card to the wishlist, or take a wishlist card
  // off it. Same field, same rows, same endpoints the desktop wishlist writes.
  async function toggleWishlist() {
    const it = storeFocused();
    if (!it || c.favBusy) return;
    if (it.kind === "wish") { confirmUnwish(it); return; }
    if (onWishlistOf(it)) { blip("back"); return; }
    c.favBusy = true;
    try {
      await addWishlistItem({ title: it.title, url: it.url, cover_url: it.art });
      await loadWishlistState();
      blip("select");
      renderStore();
    } catch (err) { couchError("Couldn't add it to your wishlist", err); }
    finally { c.favBusy = false; }
  }
  // Destructive, so it asks first — through the couch's OWN list overlay.
  function confirmUnwish(it) {
    c.openList({ heading: `Remove "${it.title}" from your wishlist?`, focus: 1, items: [
      { label: "Remove it", do: async () => {
        c.closeList();
        try {
          await deleteWishlistItem(it.id);
          await loadWishlistState();
          delete tabRows.onsale;          // the wishlist row is rebuilt on the next paint
          storePos = { row: 0, col: 0 };
          await loadTab("onsale");
          renderStore();
        } catch (err) { couchError("Couldn't take it off your wishlist", err); }
      } },
      { label: "Keep it", do: () => c.closeList() },
    ] });
  }
  function wishLabel() {
    const it = storeFocused();
    if (!it) return "Wishlist";
    if (it.kind === "wish") return "Remove from wishlist";
    return onWishlistOf(it) ? "On your wishlist" : "Add to wishlist";
  }

  Object.assign(c, { loadStore: () => loadTab(tabOf()) });

  return [{
    kind: "store",
    features: ["nav-store", "st-shelves", "st-region"],
    tabs: () => STORE_TABS,
    render: (_c, entry) => renderStore(entry),
    enter(_c, entry) {
      storePos = { row: 0, col: 0 };
      // A fresh visit asks again for a tab that could not be reached before.
      for (const t of STORE_TABS) if (!tabRows[t.id]) delete tabNote[t.id];
      renderStore(entry);
      loadTab(tabOf(entry));
    },
    stageGame: () => null,          // a store/wishlist row is not a library game
    onDir(_c, dir) {
      const was = storePos;
      storePos = moveShelfFocus(storePos, dir, storeRows.map((r) => r.items.length));
      // Left on a first card / Up on the top row moves nothing: that is the
      // page's edge, and the shell may take it (Rail's panel, Bands' page row).
      if (storePos.row === was.row && storePos.col === was.col && (dir === "left" || dir === "up")) return "edge";
      paintStoreFocus();
      return true;
    },
    onSelect: openStoreItem,
    onList: toggleWishlist,         // LT on this screen: the wishlist, not the heart
    onAux: (_c, which) => (which === "x" ? c.auxX() : c.openSearch()),
    hints: (_c, _e, h, GLY) => h("select", GLY.select, "Open store page") + h("fav", GLY.fav, wishLabel())
      + h(null, "↕↔", "Browse") + h("back", GLY.back, "Home") + h("tabs", GLY.tabs, "Tabs")
      + h("menu", "☰", "Menu"),
  }];
}
