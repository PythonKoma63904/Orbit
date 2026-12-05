// Store — a discovery hub (browse only): On sale, Free to grab, Coming soon
// (ranked to your taste), and "Under 5" (five of the region's currency, or its
// equivalent). On sale + Under 5 infinite-scroll
// through Steam's catalogue; Free + Coming load once. Reuses the shared cards.
import { getStoreOnsale, getStoreFree, getStoreUpcoming, getStoreCheap, getDlcDeals, getEpicDeals, getStorePrices, getGames }
  from "../api.js";
import { renderSidebarNav } from "../nav.js";
import { presetFilter } from "./library.js";
import { icon } from "../icons.js";
import { replaceHash } from "../router.js";
import { revealOnScroll } from "../reveal.js";
import { dealCard, freeCard, nextFreeCard, comingCard, applyKeyPrices,
         loadWishlistState } from "../store-cards.js";
import { genreCounts, rankUpcoming } from "../store-derive.js";
import { skeletonCards } from "../loading.js";
import { fmtMoney, getRegion } from "../money.js";

const TABS = [
  { id: "onsale", label: "On sale" },
  { id: "dlcdeals", label: "DLC deals" },
  { id: "free", label: "Free to grab" },
  { id: "coming", label: "Coming soon" },
  { id: "cheap", label: "Under 5" },      // the real label is cheapLabel()
];

const PAGE_TABS = new Set(["onsale", "cheap"]);   // infinite-scroll tabs

// What an EMPTY tab says — only ever when the store ANSWERED and had nothing.
const EMPTY = {
  dlcdeals: "No DLC of your games is on sale right now — check back soon.",
  onsale: "No store sales right now — check back soon.",
  free: "Nothing free to claim right now.",
  coming: "No upcoming games to show right now — check back soon.",
  cheap: () => `No games under ${cheapLabel()} in the current sales.`,
};
// …what it says when nobody could be asked: DLC deals come from IsThereAnyDeal,
// and without its key the tab used to say "No DLC … is on sale right now".
const NEEDS_KEY = {
  dlcdeals: "DLC deals need a free IsThereAnyDeal key — add it in Settings → General.",
};
// …and what it says when the store did NOT answer. The two used to be one
// sentence: a machine that was simply offline was told "No store sales right
// now", which names a cause nobody had checked (V2-10).
// "€5" in Germany, "£5" in Britain, "¥700" in Japan (five yen is nothing)
const cheapCap = () => getRegion().cheap_cap ?? 5;
const cheapLabel = () => fmtMoney(cheapCap() * 100, undefined, { whole: true });
const UNREACHABLE = "Couldn't reach the store right now.";

// Lazily fetch ITAD cheapest prices for the Steam appids on screen and patch in
// the cheapest-key line (no-op without an ITAD key). Fire-and-forget.
function priceUp(grid, steamDeals) {
  const appids = (steamDeals || []).map((d) => d.appid).filter(Boolean);
  if (!appids.length) return;
  getStorePrices(appids).then(({ prices }) => applyKeyPrices(grid, prices)).catch(() => {});
}

// Fetch one page of a paginated tab, append cards, patch prices, reveal.
// Returns { more, next, count, unavailable }.
async function loadPage(tab, grid, start) {
  let res, epic = [];
  if (tab === "onsale") {
    const [page, ed] = await Promise.all([
      getStoreOnsale(start),
      start === 0 ? getEpicDeals().catch(() => ({ deals: [] })) : Promise.resolve({ deals: [] }),
    ]);
    res = page; epic = ed.deals || [];
  } else {
    res = await getStoreCheap(start, cheapCap());
  }
  const steam = res.deals || [];
  const els = [...epic, ...steam].map(dealCard);
  grid.append(...els);
  revealOnScroll(els);
  priceUp(grid, [...epic, ...steam]);
  return { more: !!res.more, next: res.next ?? (start + steam.length), count: els.length,
           unavailable: !!res.unavailable };
}

// The one-shot tabs (DLC deals, Free, Coming soon). Resolves { unavailable }:
// true when the store could not be asked, so the caller never words an empty
// grid as "nothing there".
async function fillOneShot(tab, grid) {
  if (tab === "dlcdeals") {
    // its own tab (feedback round): on-sale DLC of games the user owns
    let res;
    try { res = await getDlcDeals(); } catch { return { unavailable: true }; }
    const deals = res.deals || [];
    if (res.unavailable && !deals.length) return { unavailable: true };
    const label = document.createElement("p");
    label.className = "next-label store-fullrow";
    label.textContent = deals.length
      ? "Expansions on sale — for games you already own"
      : res.needs_key ? NEEDS_KEY.dlcdeals : EMPTY.dlcdeals;
    grid.append(label);
    const els = deals.map((d) => {
      const el = dealCard({
        appid: null, name: d.name, discount_percent: d.cut,
        final_price: d.cents, original_price: d.regular_cents,
        currency: getRegion().currency, image: d.cover, store_url: d.url,
      });
      const own = document.createElement("span");
      own.className = "dlc-own";
      own.textContent = `you own ${d.game}`;
      el.append(own);
      return el;
    });
    grid.append(...els);
    revealOnScroll(els);
    return { unavailable: !!res.unavailable };
  }
  if (tab === "free") {
    const d = await getStoreFree();
    const head = [...(d.epic_now || []), ...(d.steam || []), ...(d.gog || [])];
    grid.append(...head.map(freeCard));
    const next = d.epic_next || [];
    if (next.length) {
      const label = document.createElement("p");
      label.className = "next-label store-fullrow";
      label.textContent = "Free next week · grab them before they rotate";
      const strip = document.createElement("div");
      strip.className = "next-strip store-fullrow";
      strip.append(...next.map(nextFreeCard));
      grid.append(label, strip);
    }
    return { unavailable: !!d.unavailable };
  } else if (tab === "coming") {
    // the user's library only RANKS the list: if it cannot be read the games still show
    const [{ upcoming, unavailable }, games] = await Promise.all([
      getStoreUpcoming(), getGames().catch(() => [])]);
    const ranked = rankUpcoming(upcoming || [], genreCounts(games));
    grid.append(...ranked.map(comingCard));
    return { unavailable: !!unavailable };
  }
  return { unavailable: false };
}

export async function renderStore(view, rest) {
  const want = (rest && rest[0]) || "onsale";
  const startTab = TABS.some((t) => t.id === want) ? want : "onsale";
  await loadWishlistState();   // ＋Wishlist starts as a check where it should

  getGames().then(async (games) => {
    const hidden = await getGames(true).catch(() => []);
    // the sidebar is global: if the user has left for another page while this loaded,
    // painting it now would light up "Store" over the page actually on screen
    if (!view.isConnected) return;
    renderSidebarNav({
      games, hiddenGames: hidden, active: { kind: "store" },
      goLibrary: (next) => { presetFilter(next); location.hash = "#/library"; },
    });
  }).catch(() => { /* the sidebar keeps whatever it had */ });

  view.innerHTML = `
    <div class="store">
      <header class="store-head">
        <button id="back" class="icon-btn">${icon("back")}</button>
        <div>
          <h1>Store</h1>
          <p class="hint">Browse only — claim, wishlist, or open in the store.</p>
        </div>
      </header>
      <div class="store-tabs">
        ${TABS.map((t) => `<button class="store-tab${t.id === startTab ? " on" : ""}"
          data-tab="${t.id}">${t.id === "cheap" ? `Under ${cheapLabel()}` : t.label}</button>`).join("")}
      </div>
      <div class="store-body" id="store-body"></div>
    </div>`;
  view.querySelector("#back").addEventListener("click", () => history.back());
  const body = view.querySelector("#store-body");
  const cache = {};
  let currentIO = null;
  let seq = 0;               // the newest tab request; only IT may paint

  // What replaces an empty grid: the store's own "nothing", or — when it never
  // answered — a neutral line with the one thing that can help.
  const emptyState = (tab, unavailable) => {
    const p = document.createElement("p");
    p.className = "hint";
    if (!unavailable) {
      const say = EMPTY[tab];                 // "Under 5" says its amount at call time
      p.textContent = typeof say === "function" ? say() : say;
      return p;
    }
    p.append(`${UNREACHABLE} `);
    const retry = document.createElement("button");
    retry.className = "ghost store-retry";
    retry.textContent = "Try again";
    retry.addEventListener("click", () => show(tab, { fresh: true }));
    p.append(retry);
    return p;
  };

  const showPaged = async (tab, mine) => {
    body.innerHTML = `<div class="store-grid">${skeletonCards(8, "skel-deal")}</div>`;
    const grid = document.createElement("div");
    grid.className = "store-grid";
    const sentinel = document.createElement("div");
    sentinel.className = "store-sentinel";
    const wrap = document.createElement("div");
    wrap.append(grid, sentinel);
    let start = 0, busy = false, done = false, unavailable = false;
    const more = async () => {
      if (busy || done || !mine()) return;
      busy = true;
      try {
        const r = await loadPage(tab, grid, start);
        start = r.next;
        if (r.unavailable) unavailable = true;
        if (!r.more || !r.count) done = true;
      } catch { unavailable = true; done = true; }
      busy = false;
    };
    await more();                       // first page
    // A slower, OLDER tab must not paint over the one open now (V2-03): the
    // tab highlight moves at once, but the answers arrive in any order.
    if (!mine()) return;
    if (!grid.children.length) grid.replaceChildren(emptyState(tab, unavailable));
    body.replaceChildren(wrap);
    if (!done && "IntersectionObserver" in window) {
      currentIO = new IntersectionObserver((es) => {
        if (es.some((e) => e.isIntersecting)) more();
      }, { rootMargin: "800px" });
      currentIO.observe(sentinel);
    }
  };

  const showOneShot = async (tab, mine, fresh) => {
    if (!fresh && cache[tab]) { body.replaceChildren(cache[tab]); return; }
    body.innerHTML = `<div class="store-grid">${skeletonCards(8, "skel-deal")}</div>`;
    const grid = document.createElement("div");
    grid.className = "store-grid";
    let unavailable = false;
    try {
      ({ unavailable } = await fillOneShot(tab, grid));
    } catch { unavailable = true; }     // orbit's own answer failed: same neutral line
    if (!mine()) return;
    if (!grid.children.length) grid.replaceChildren(emptyState(tab, unavailable));
    // a failure is never remembered: leaving the tab and coming back asks again
    if (!unavailable) cache[tab] = grid;
    body.replaceChildren(grid);
    revealOnScroll([...grid.children]);
  };

  const show = (tab, { fresh = false } = {}) => {
    const token = ++seq;
    const mine = () => token === seq && view.isConnected;
    if (currentIO) { currentIO.disconnect(); currentIO = null; }
    view.querySelectorAll(".store-tab").forEach(
      (b) => b.classList.toggle("on", b.dataset.tab === tab));
    // the tab is part of the address (a reload, or Back from elsewhere, lands on
    // it) — but it changes in place, so it goes through the router, which has to
    // know which page is on screen (V2-19)
    if (location.hash !== `#/store/${tab}`) replaceHash(`store/${tab}`);
    return PAGE_TABS.has(tab) ? showPaged(tab, mine) : showOneShot(tab, mine, fresh);
  };

  view.querySelectorAll(".store-tab").forEach(
    (b) => b.addEventListener("click", () => show(b.dataset.tab)));
  show(startTab);
}
