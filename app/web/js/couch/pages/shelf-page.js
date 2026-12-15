// The art-led shelf page : LB/RB walk the page's own tabs,
// each tab is shelves of the Store's art cards (storeShelvesHTML — the one card
// couch draws for a picture with a title under it), A opens the focused card.
//
// Discover, Backlog, Calendar, Storage and Wallpaper are each a SPEC of this
// module: the words and the data are theirs (the desktop's derive modules), the
// stage, focus, tabs, the per-visit cache and B are here once. A page that reads
// the server answers through `fetch` — a failed answer is never cached (it shows
// "Couldn't reach …" for this visit, and the next visit asks again).
//
// spec = {
//   kind, label,
//   tabs(c)                  → [{id, label}]           the page's own LB/RB tabs
//   fetch?(c, tab)           → Promise<data>           only for a tab that reads the server
//   view(c, tab, data, entry) → { head, rows: [{label, items: [card]}], empty }
//   open(c, card, entry)     → void                    A on a card
//   unreachable              → the line a failed fetch shows
//   openLabel?, symbols?     → { label, run(c, entry) } (RT, when the page has one)
// }
// card = { id, title, art, note, … } — whatever `open` needs rides on the card.
import { storeShelvesHTML } from "./store.js";
import { moveShelfFocus } from "../../fs-input.js";
import { esc } from "../../text.js";
import { blip, centerCardInRow, scrollShelf } from "../parts.js";

export function shelfPage(c, spec) {
  const { stage, view } = c;
  let rows = [], pos = { row: 0, col: 0 };
  let lastTab = null;
  let head = "", empty = "";
  const answered = new Map();     // tab → data, once that tab's fetch answered (this visit)
  const failed = new Set();       // tab → its fetch failed (this visit only)
  const asking = new Set();       // tab → its fetch is in flight

  const tabsOf = () => spec.tabs(c);
  const tabOf = (entry) => entry.tab || tabsOf()[0]?.id;
  const focused = () => rows[pos.row]?.items[pos.col] || null;

  // A tab that reads the server answers through `fetch`; a tab that does not
  // returns null from it, and is answered at once (its data is null).
  function ask(tab) {
    if (asking.has(tab) || answered.has(tab)) return;
    const pending = spec.fetch(c, tab);
    if (!pending) { answered.set(tab, null); return; }
    asking.add(tab);
    pending.then((data) => {
      answered.set(tab, data);
    }, () => {
      failed.add(tab);
    }).finally(() => {
      asking.delete(tab);
      if (!view.isConnected) return;
      if (c.stageAt(spec.kind)) render();
    });
  }

  function render(entry = c.stack.stageTop()) {
    const tab = tabOf(entry);
    if (tab !== lastTab) { lastTab = tab; pos = { row: 0, col: 0 }; }
    stage.className = `fs-stage fs-storeview fs-shelfpage fs-${spec.kind}`;
    stage.dataset.page = spec.kind;
    let shown = null;
    if (spec.fetch) {
      if (failed.has(tab)) {
        stage.innerHTML = `<div class="fs-empty">${esc(spec.unreachable)}</div>`;
        c.renderActbar();
        return;
      }
      ask(tab);
      if (!answered.has(tab)) {
        stage.innerHTML = `<div class="fs-shelves fs-store-shelves fs-store-loading"><div class="fs-shelf"><h3><span class="skel fs-skel-h"></span></h3><div class="fs-row">${
          Array.from({ length: 7 }, (_, i) => `<article class="fs-card fs-wl-card fs-skel" style="--i:${i}"
            aria-hidden="true"><div class="skel"></div></article>`).join("")}</div></div></div>`;
        c.renderActbar();
        return;
      }
      shown = spec.view(c, tab, answered.get(tab), entry);
    } else {
      shown = spec.view(c, tab, null, entry);
    }
    head = shown.head || "";
    empty = shown.empty || "";
    rows = shown.rows.filter((r) => r.items.length);
    if (pos.row >= rows.length) pos = { row: 0, col: 0 };
    stage.innerHTML = (head ? `<p class="fs-shelfpage-head">${esc(head)}</p>` : "")
      + (rows.length ? storeShelvesHTML(rows, pos) : `<div class="fs-empty">${esc(empty)}</div>`);
    for (const el of stage.querySelectorAll(".fs-wl-card"))
      el.addEventListener("click", () => {
        pos = { row: Number(el.closest(".fs-row").dataset.row), col: Number(el.dataset.col) };
        paintFocus();
        openFocused();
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
      if (c.stageAt(spec.kind)) c.washImage(focused()?.art || null);
    }, 150);
  }

  function openFocused() {
    const card = focused();
    if (!card) return;
    blip("select");
    spec.open(c, card, c.stack.stageTop());
  }

  const hints = (_c, entry, h, GLY) => {
    const sym = spec.symbols;
    return h("select", GLY.select, spec.openLabel || "Open")
      + h(null, "↕↔", "Browse") + h("back", GLY.back, "Home")
      + (tabsOf().length > 1 ? h("tabs", GLY.tabs, "Tabs") : "")
      + (sym ? h("sym", GLY.sym, sym.label(c, entry)) : "")
      + h("menu", "☰", "Menu");
  };

  return {
    kind: spec.kind,
    features: spec.features || [],
    tabs: () => tabsOf(),
    render: (_c, entry) => render(entry),
    // A fresh visit asks again: nothing answered or failed is carried over.
    enter(_c, entry) {
      answered.clear(); failed.clear();
      pos = { row: 0, col: 0 };
      lastTab = null;
      render(entry);
    },
    stageGame: () => focused()?.game || null,
    focusedGame: () => focused()?.game || null,
    onDir(_c, dir) {
      const was = pos;
      pos = moveShelfFocus(pos, dir, rows.map((r) => r.items.length));
      if (pos.row === was.row && pos.col === was.col && (dir === "left" || dir === "up")) return "edge";
      paintFocus();
      return true;
    },
    onSelect: openFocused,
    onSymbols(_c) {
      if (!spec.symbols) return;
      spec.symbols.run(c, c.stack.stageTop());
      render();
    },
    hints,
  };
}
