// Couch search: results over the on-screen keyboard (couch/keyboard.js).
// Moved verbatim out of views/fullscreen.js.
import { moveFocus, moveShelfFocus } from "../../fs-input.js";
import { searchGames, fuzzyScore } from "../../search.js";
import { getWishlist } from "../../api.js";
import { destinations } from "../../couch-nav-derive.js";
import { allRows, SECTIONS as SETTINGS } from "../../settings-model.js";
import { providerLabel, isCustomSource } from "../../labels.js";
import { icon } from "../../icons.js";
import { esc } from "../../text.js";
import { blip, cardHTML, scrollMode, layoutCols } from "../parts.js";
import { kbRows, keyboardHTML } from "../keyboard.js";

export function install(c) {
  const { stage, root } = c;
  let kbPos = { row: 0, col: 0 }, query = "", kbPage = "letters";
  let searchZone = "keyboard", resPos = 0;   // focus the results grid vs the keyboard
  let wish = [];   // the wishlist, read on each visit (a failed read is just no rows)
  const KB = () => kbRows(kbPage);

  function toggleKbPage() { kbPage = kbPage === "symbols" ? "letters" : "symbols"; renderSearch(); }
  function openSearch() {
    c.leaveZone();
    c.openScreen({ kind: "search" });
    kbPage = "letters"; kbPos = { row: 0, col: 0 };
    searchZone = "keyboard"; resPos = 0;
    wish = [];
    renderSearch();
    root.focus();
    getWishlist().then((list) => {
      wish = Array.isArray(list) ? list : [];
      if (c.stack.top().kind === "search") renderSearch();
    }).catch(() => {});
  }
  // What a search reaches besides games: every place the
  // way around lists, every Settings row by its own words, every wishlist row.
  // Each hit says where it goes; a game stays a card, as it was.
  function otherHits(q) {
    const hits = [];
    for (const d of destinations({ games: c.all, hiddenCount: c.hiddenGames.length,
      collections: c.couchColls.map((k) => ({ key: k.key, name: k.name, count: k.games.length })),
      tags: c.nav.tags || [], views: c.nav.views || [], wishlist: wish,
      providerLabel, isMine: isCustomSource })) {
      if (fuzzyScore(q, d.label) >= 0)
        hits.push({ title: d.label, sub: "Place", icon: d.icon, go: () => c.go(d.id) });
    }
    for (const row of allRows()) {
      if (fuzzyScore(q, row.label) < 0) continue;
      const sec = SETTINGS.findIndex((s) => s.id === row.section);
      const r = SETTINGS[sec].rows.findIndex((x) => x.id === row.id);
      hits.push({ title: row.label, sub: `Settings · ${SETTINGS[sec].label}`, icon: "settings",
        go: () => c.openPage({ kind: "settings", sec, row: r, pane: "rows" }) });
    }
    for (const it of wish) {
      if (it.title && fuzzyScore(q, it.title) >= 0)
        hits.push({ title: it.title, sub: "Wishlist", icon: "heart",
          go: () => c.openScreen({ kind: "wishlist-game", id: it.id }) });
    }
    return hits;
  }
  // One list, in this order: the games (as before), then the other hits.
  // Entries are { game } or { title, sub, icon, go }.
  function searchResults() {
    const q = query.trim();
    if (!q) return [];
    const games = searchGames(c.all, q).list.map((game) => ({ game }));
    return [...games, ...otherHits(q)].slice(0, 30);
  }
  function hitHTML(h, focused) {
    return `<article class="fs-card fs-hit${focused ? " focus" : ""}">
      <span class="fs-hit-ico">${icon(h.icon, { size: 24 })}</span>
      <span class="fs-hit-t">${esc(h.title)}</span>
      <span class="fs-hit-s">${esc(h.sub)}</span></article>`;
  }
  // The result cards are sized to sit above the on-screen keyboard (176×264
  // fits two rows at 1920×1080). On a 1280×720 TV the space above the
  // keyboard is ~230px, and the cards — focus ring included — were cut in half
  // by it. So the card takes what the row has, in px (never a ratio, iron
  // rule 1); unset, the stylesheet's 176×264 stands, as at 1080.
  function fitSearch() {
    const box = stage.querySelector("#fs-search-results");
    if (!box) return;
    const cs = getComputedStyle(box);
    const room = box.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
    const h = Math.floor(Math.min(264, room));
    if (h < 264 && h > 60) {
      root.style.setProperty("--fs-res-h", `${h}px`);
      root.style.setProperty("--fs-res-w", `${Math.round(h * 2 / 3)}px`);
    } else {
      root.style.removeProperty("--fs-res-h");
      root.style.removeProperty("--fs-res-w");
    }
  }
  function renderSearch() {
    const res = searchResults();
    if (resPos >= res.length) resPos = Math.max(0, res.length - 1);
    stage.className = "fs-stage fs-searchview";
    stage.innerHTML = `
      <div class="fs-search-top">
        <div class="fs-search-box">${icon("search", { size: 20 })}<span>${esc(query) || '<i>Type to search…</i>'}</span></div>
        <div class="fs-search-results" id="fs-search-results">${res.length
          ? res.map((r, i) => (r.game ? cardHTML(r.game, searchZone === "results" && i === resPos)
            : hitHTML(r, searchZone === "results" && i === resPos))).join("")
          : (query.trim() ? `<div class="fs-empty">No matches.</div>` : "")}</div>
      </div>
      ${keyboardHTML(kbPage, searchZone === "keyboard" ? kbPos : null)}`;
    fitSearch();
    for (const b of stage.querySelectorAll(".fs-key"))
      b.addEventListener("click", () => { searchZone = "keyboard"; kbPos = { row: Number(b.dataset.r), col: Number(b.dataset.c) }; pressKey(); });
    // Results are clickable too (and reachable by ↑ from the keyboard)
    // a click puts the focus ON the result first, as ↑ + A would — only a
    // result in the results zone is a game a press can act on
    [...stage.querySelectorAll("#fs-search-results .fs-card")].forEach((el, i) =>
      el.addEventListener("click", () => { searchZone = "results"; resPos = i; openSearchResult(); }));
    if (searchZone === "results")
      stage.querySelector("#fs-search-results .fs-card.focus")?.scrollIntoView({ block: "nearest", behavior: scrollMode() });
    c.renderActbar();
  }
  const resCols = () => layoutCols(stage.querySelectorAll("#fs-search-results .fs-card"));
  // The overlay is a LAYER, so search stays on the stack under it and is what
  // B returns to. (It used to "prime" `wallList`/`wallFocus` with the results
  // first, for an X→detail path that reads the overlay's own game anyway — and
  // that threw away the focus of the wall the user had searched FROM.)
  function openSearchResult() {
    const r = searchResults()[resPos];
    if (!r) return;
    if (r.game) c.openOverlay();
    else r.go();
  }
  function pressKey() {
    const k = KB()[kbPos.row]?.[kbPos.col];
    if (k == null) return;
    if (k === "⌫") query = query.slice(0, -1);
    else if (k === "space") query += " ";
    else if (k === "#+=" || k === "abc") { toggleKbPage(); return; }
    else if (k === "done") {
      const r = searchResults();
      const games = r.filter((x) => x.game).map((x) => x.game);
      if (games.length) { c.enterSearchWall(games, `Search: ${query.trim()}`); return; }
    }
    else query += k;
    searchZone = "keyboard"; resPos = 0;   // typing keeps you on the keyboard
    blip("move");
    renderSearch();
  }
  // A real keyboard types into couch search. Only x, y and f used to do
  // anything there — as the pad's ⌫, space and favorite — so typing "fifa"
  // hearted a game twice and searched for nothing.
  function typeIntoSearch(e) {
    if (e.ctrlKey || e.metaKey || e.altKey) return false;
    if (e.key === "Backspace") query = query.slice(0, -1);
    else if (e.key.length === 1) query += e.key;
    else return false;
    searchZone = "keyboard"; resPos = 0;   // typing keeps you on the keyboard, like A does
    blip("move");
    renderSearch();
    return true;
  }

  Object.assign(c, { openSearch, fitSearch, typeIntoSearch, toggleKbPage });

  return [{
    kind: "search",
    features: ["nav-search"],
    render: renderSearch,
    fit: fitSearch,
    // Only a result that HAS the focus: with the on-screen keyboard focused,
    // `results[0]` is a card the focus is not on, and LT used to heart it — typing
    // "fifa" on a real keyboard favorited a game twice over.
    stageGame: () => (searchZone === "results" ? (searchResults()[resPos]?.game || null) : null),
    onDir(_c, dir) {
      // Two zones: the results grid (top) and the keyboard. ↑ off the top
      // keyboard row jumps to the results; ↓ off the bottom results row returns.
      const res = searchResults();
      if (searchZone === "results") {
        if (dir === "down" && resPos + resCols() >= res.length) { searchZone = "keyboard"; renderSearch(); return true; }
        resPos = moveFocus(resPos, dir, resCols(), res.length);
        renderSearch();
      } else {
        if (dir === "up" && kbPos.row === 0 && res.length) { searchZone = "results"; resPos = 0; renderSearch(); return true; }
        kbPos = moveShelfFocus(kbPos, dir, KB().map((r) => r.length));
        stage.querySelectorAll(".fs-key").forEach((b) =>
          b.classList.toggle("focus", Number(b.dataset.r) === kbPos.row && Number(b.dataset.c) === kbPos.col));
      }
      return true;
    },
    onSelect() { if (searchZone === "results") openSearchResult(); else pressKey(); },
    onBack() { c.popStage(); c.renderActbar(); return true; },
    // in search X is ⌫ and Y is space
    onAux(_c, which) {
      if (which === "x") { query = query.slice(0, -1); blip("move"); renderSearch(); }
      else if (which === "y") { query += " "; blip("move"); renderSearch(); }
    },
    onSymbols: toggleKbPage,
    typeKey: typeIntoSearch,
    hints: (_c, _e, h, GLY) => (searchZone === "results"
      ? h("select", GLY.select, "Open") + h(null, "↕↔", "Cards") + h("fav", GLY.fav, c.favLabel())
        + h("back", GLY.back, "Close")
      : h("select", GLY.select, "Type") + h("x", GLY.x, "⌫") + h("y", GLY.y, "Space")
        + h("sym", GLY.sym, "#+=") + h("up", "↑", "Results") + h("back", GLY.back, "Close")),
  }];
}
