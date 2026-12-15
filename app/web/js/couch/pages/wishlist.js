// Couch's Wishlist: two tabs — "Wishlist" (every row) and
// "Price alerts" (the rows that will tell the user about a price). A opens a game on
// the list (pages/wishlist-game.js). Cards are the Store's own (store.js), so a
// wishlist card looks the same on both screens and cannot drift.
//
// The list is fetched on each visit and kept on the stack entry, not in a
// module: a failed fetch leaves nothing behind to be remembered as "empty".
import { getWishlist } from "../../api.js";
import { moveShelfFocus } from "../../fs-input.js";
import { alertState, alertSummary } from "../../wishlist-alert.js";
import { esc } from "../../text.js";
import { blip, centerCardInRow, scrollShelf } from "../parts.js";
import { wishItem, storeShelvesHTML } from "./store.js";

export const WISHLIST_TABS = [
  { id: "list", label: "Wishlist" },
  { id: "alerts", label: "Price alerts" },
];
const UNREACHABLE = "Couldn't reach your wishlist right now.";
const EMPTY = {
  list: "Nothing on your wishlist yet — add games from the Store tab.",
  alerts: "No price alerts yet — open a game on your wishlist and set one.",
};

// The rows a tab shows: the same card for both, the alert tab names the alert.
export function wishlistRows(tab, items) {
  if (tab === "alerts") {
    const set = items.filter((it) => alertState(it) !== "none");
    return set.length ? [{ label: "Price alerts", wide: false,
      items: set.map((it) => ({ ...wishItem(it), note: alertSummary(it) })) }] : [];
  }
  return items.length ? [{ label: "Your wishlist", wide: false, items: items.map(wishItem) }] : [];
}

export function install(c) {
  const { stage, view } = c;
  let rows = [], pos = { row: 0, col: 0 };
  let items = null;               // the last answer, for this visit only
  let failed = false, loading = false;
  let lastTab = null;

  const tabOf = (entry) => entry.tab || "list";
  const focused = () => rows[pos.row]?.items[pos.col] || null;

  async function load() {
    if (items || loading) return;
    loading = true;
    try {
      items = await getWishlist();
      failed = false;
    } catch {
      failed = true;
    } finally { loading = false; }
    if (!view.isConnected) return;
    if (c.stageAt("wishlist")) renderWishlist();
  }

  function renderWishlist(entry = c.stack.stageTop()) {
    const tab = tabOf(entry);
    if (tab !== lastTab) { lastTab = tab; pos = { row: 0, col: 0 }; }
    stage.className = "fs-stage fs-storeview fs-wishview";
    if (!items) {
      stage.innerHTML = failed
        ? `<div class="fs-empty">${UNREACHABLE}</div>`
        : `<div class="fs-shelves fs-store-shelves fs-store-loading"><div class="fs-shelf"><h3><span class="skel fs-skel-h"></span></h3><div class="fs-row">${
          Array.from({ length: 7 }, (_, i) => `<article class="fs-card fs-wl-card fs-skel" style="--i:${i}"
            aria-hidden="true"><div class="skel"></div></article>`).join("")}</div></div></div>`;
      c.renderActbar();
      if (!failed) load();
      return;
    }
    rows = wishlistRows(tab, items);
    if (pos.row >= rows.length) pos = { row: 0, col: 0 };
    stage.innerHTML = rows.length
      ? storeShelvesHTML(rows, pos)
      : `<div class="fs-empty">${esc(EMPTY[tab])}</div>`;
    for (const el of stage.querySelectorAll(".fs-wl-card"))
      el.addEventListener("click", () => {
        pos = { row: Number(el.closest(".fs-row").dataset.row), col: Number(el.dataset.col) };
        paintFocus();
        openItem();
      });
    scrollShelf(stage, pos.row);
    c.washImage(focused()?.art || null, true);
    c.renderActbar();
  }

  function paintFocus() {
    stage.querySelectorAll(".fs-wl-card.focus").forEach((el) => el.classList.remove("focus"));
    const row = stage.querySelector(`.fs-row[data-row="${pos.row}"]`);
    const card = row?.children[pos.col];
    if (card) { card.classList.add("focus"); centerCardInRow(row, card); }
    scrollShelf(stage, pos.row);
    c.renderActbar();
    clearTimeout(c.wallSettle);
    c.wallSettle = setTimeout(() => {
      if (c.stageAt("wishlist")) c.washImage(focused()?.art || null);
    }, 150);
  }

  function openItem() {
    const it = focused();
    if (!it || it.id == null) return;
    blip("select");
    c.openScreen({ kind: "wishlist-game", id: it.id });
    c.renderStage();
  }

  return [{
    kind: "wishlist",
    features: ["nav-wishlist", "st-alerts"],
    tabs: () => WISHLIST_TABS,
    render: (_c, entry) => renderWishlist(entry),
    enter(_c, entry) {
      pos = { row: 0, col: 0 };
      items = null; failed = false;      // a fresh visit asks again
      renderWishlist(entry);
    },
    stageGame: () => null,
    onDir(_c, dir) {
      const was = pos;
      pos = moveShelfFocus(pos, dir, rows.map((r) => r.items.length));
      if (pos.row === was.row && pos.col === was.col && (dir === "left" || dir === "up")) return "edge";
      paintFocus();
      return true;
    },
    onSelect: openItem,
    hints: (_c, _e, h, GLY) => h("select", GLY.select, "Open")
      + h(null, "↕↔", "Browse") + h("back", GLY.back, "Home") + h("tabs", GLY.tabs, "Tabs")
      + h("menu", "☰", "Menu"),
  }];
}
