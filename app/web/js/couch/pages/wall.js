// Couch's cover wall + its live detail panel (Library / Controller-ready /
// Favorites / Backlog, a "Show all", a collection, a saved view, a search's
// "Done"). It was moved here from views/fullscreen.js; a later change gave it the
// tools: sort, facets, group, card size, pick several (ticks on the stack
// entry) and the bulk actions on the ticked games. Every answer comes from
// ONE model, js/couch-library-derive.js, and the desktop's own modules.
import { moveFocus, wallFit } from "../../fs-input.js";
import { dedupeGames } from "../../shelf-util.js";
import { cardSize, pref, setPref, CARD_SIZE_LABEL } from "../../couch-prefs.js";
import { mediaUrl, WIDTHS, artSrc } from "../../game-art.js";
import { mountShelf } from "../../shelf/engine.js";
import glide from "../../shelf/styles/glide.js";
import orbit from "../../shelf/styles/orbit.js";
import spines from "../../shelf/styles/spines.js";
import { shelfStyleOf } from "../../shelf-derive.js";
import { esc } from "../../text.js";
import { bulkGames, updateUserCollectionGames, scanProviders, patchSettings } from "../../api.js";
import { showToast } from "../../toast.js";
import { visibleGames } from "../../controller.js";
import { providerLabel } from "../../labels.js";
import { sortGames } from "../../library-sort.js";
import { jsonList, year, ratingLabel, playtimeLabel, STATUS_LABEL, blip, favChipHTML,
         cardHTML, ctrlPillHTML, scrollMode, layoutCols, wallCtx, couchError } from "../parts.js";
import { freshTools, wallShow, wallSpec, cycle, storesIn, SORT_KEYS, SORT_WORD, DIR_WORD,
         GROUP_WORD, GROUP_BYS, STATUS_KEYS, STATUS_WORDS, INSTALLED_KEYS, INSTALLED_WORDS }
  from "../../couch-library-derive.js";

const prefApi = { patchSettings };
const CARD_SIZE_KEYS = ["s", "m", "l"];
// The Shelf's three styles, by the id the settings store.
const SHELF_STYLE = { glide, orbit, spines };

export function install(c) {
  const { stage, root } = c;
  let wallList = [], wallFocus = 0, wallTitle = "";
  let srcList = [];          // what the wall is OVER, before the tools (facets, sort, groups)
  let groups = null;         // [{key, label, tiles}] when grouped, else null
  const tools = freshTools();   // the tools of this couch visit (the desktop keeps its own too)
  // The Shelf, while it is the wall's drawing. The engine
  // owns its own focus; wallFocus is brought up to date from it (curIdx) and
  // never mirrored the other way while the Shelf is up. One at a time.
  let shelf = null;
  const shelfOn = () => pref("wall_view") === "shelf" && wallList.length > 0;
  const curIdx = () => (shelf ? shelf.focus : wallFocus);
  function unmountShelf() {
    if (!shelf) return;
    wallFocus = shelf.focus;
    shelf.unmount();
    shelf = null;
  }

  // The ticked games ride on the wall's own stack entry: they go when the wall goes.
  const picks = () => {
    const e = c.stack.stageTop();
    if (!e.picked) e.picked = new Set();
    return e.picked;
  };

  // ---------- WALL (grid + detail panel) ----------
  // `keepList` true → render the already-set list/title (a "Show all" sub-wall,
  // C5); otherwise derive from the active tab.
  const WALL_FIRST = 30;   // two screens of a 1920x1080 wall (5x3), past the focused card
  const WALL_CHUNK = 20;   // then this many per frame (~15 ms on a fast CPU)

  // The list on screen: the source through the tools. Keeps the focus on the
  // same card index, clamped — a facet that drops the focused game lands on its
  // neighbour, as the desktop does.
  function showTiles() {
    const shown = wallShow(srcList, tools, { storeLabel: providerLabel });
    wallList = shown.tiles;
    groups = shown.groups;
    if (wallFocus >= wallList.length) wallFocus = Math.max(0, wallList.length - 1);
  }

  function renderWall(keepList) {
    unmountShelf();                 // a repaint keeps the Shelf's focus; the mount below re-reads it
    const entry = c.stack.stageTop();
    if (!keepList) {
      const tab = c.dest();
      srcList = (tab.source === "hidden" ? c.hiddenGames : c.all).filter(tab.filter || (() => true));
      wallTitle = tab.label;
      // back from a wall opened over this one (a search's "Done" wall): its
      // own focus was set aside on its entry, so B lands where the user was
      if (entry.focus != null) { wallFocus = entry.focus; delete entry.focus; }
    }
    showTiles();
    // A titled sub-wall ("Show all", a collection, a search's "Done") is a
    // screen in its own right, so whether this is one is a property of the
    // entry on the stack, not a flag left lying about after the screen has gone.
    const sub = !!entry.sub;
    stage.className = "fs-stage fs-wallview" + (sub ? " subwall" : "");
    const titleHTML = sub ? `<div class="fs-subwall-title">${esc(wallTitle)}</div>` : "";
    if (shelfOn()) return renderShelf(titleHTML, sub);
    const empty = `<div class="fs-empty">No games here.</div>`;
    if (groups) {
      // Grouped: a heading and its own grid per group. Every card is still one
      // flat index (wallList order), so focus and picks read the same list.
      let at = 0;
      stage.innerHTML = `${titleHTML}<div class="fs-wall fs-wall-groups" id="fs-wall">${groups.map((g) => {
        const cards = g.tiles.map((x) => cardHTML(x, at++ === wallFocus)).join("");
        return `<h3 class="fs-wall-head">${esc(g.label)}<b>${g.tiles.length}</b></h3>`
          + `<div class="fs-wall-part">${cards}</div>`;
      }).join("")}</div>
      <aside class="fs-detail" id="fs-detail">${detailHTML(c.stageGame())}</aside>`;
      fitWall();
      wireCards();
      markPicks();
      c.washBg(c.stageGame());
      requestAnimationFrame(() => { if (c.stageAt("wall")) paintWallFocus(); });
      return;
    }
    // The first screens of cards now, the rest a frame at a time (growWall).
    // Building every Library game in one string blocked the tab switch
    // ~70 ms on a fast CPU and 450-560 ms at 4x slowdown — long enough to
    // swallow an LB/RB tap.
    const first = Math.max(WALL_FIRST, wallFocus + WALL_FIRST);
    stage.innerHTML = `
      ${titleHTML}
      <div class="fs-wall" id="fs-wall">${wallList.length
        ? wallList.slice(0, first).map((g, i) => cardHTML(g, i === wallFocus)).join("")
        : empty}</div>
      <aside class="fs-detail" id="fs-detail">${detailHTML(c.stageGame())}</aside>`;
    fitWall();
    wireCards();
    markPicks();
    const wall = stage.querySelector("#fs-wall");
    const more = () => {
      // gone (a tab press, a game page, a new wall) — the new screen owns the stage
      if (!wall.isConnected) return;
      if (growWall(WALL_CHUNK)) requestAnimationFrame(more);
    };
    requestAnimationFrame(more);
    c.washBg(c.stageGame());
    // re-assert focus once the grid has actually laid out — fixes an initial
    // "first move does nothing / jumps" glitch when cols() is read too early.
    requestAnimationFrame(() => { if (c.stageAt("wall")) paintWallFocus(); });
  }
  // The Shelf drawn on this wall. The engine mounts into a
  // host the wall makes; the stage's own keyboard is off (the couch root owns
  // every key, so a focused stage would step twice), and a click cannot focus it.
  function renderShelf(titleHTML, sub) {
    stage.className = "fs-stage fs-wallview fs-shelfview" + (sub ? " subwall" : "");
    stage.innerHTML = `${titleHTML}<div class="fs-shelfhost" id="fs-shelf"></div>`;
    const host = stage.querySelector("#fs-shelf");
    const style = SHELF_STYLE[shelfStyleOf(pref("shelf_style"))];
    host.dataset.style = style.id;
    shelf = mountShelf(host, {
      style, games: wallList, focus: wallFocus, couch: true,
      heroOf: (g) => artSrc(g, "hero") || "",
      onActivate: () => { wallFocus = shelf.focus; c.openOverlay(); },
      onPlay: () => { wallFocus = shelf.focus; c.openOverlay(); },
      onOpen: (g) => c.openCouchDetail(g),
    });
    shelf.stage.removeAttribute("tabindex");
    c.washBg(c.stageGame());
  }
  // The Shelf took a step: the wall's index, the backdrop and the action bar follow.
  function shelfMoved() {
    wallFocus = shelf.focus;
    c.washBg(c.stageGame());
    c.renderActbar();
  }
  // The panel beside the wall narrows (never below 280px) when that buys the
  // wall the column it was a few pixels short of — at 1280 wide, a handheld's
  // usual width, Medium covers went from two columns beside a 242px gap to
  // three (`wallFit`, fs-input.js). Px handed to CSS, like every couch length;
  // at 1920 it is never set and the standard wall is what it always was.
  function fitWall() {
    const grid = stage.querySelector(".fs-wall-part") || stage.querySelector("#fs-wall");
    if (!grid) return;
    const cs = getComputedStyle(grid);
    const p = wallFit(stage.clientWidth, cardSize(pref("cardSize")).w,
      parseFloat(cs.columnGap) || 0, parseFloat(cs.paddingLeft) || 0);
    if (p == null) root.style.removeProperty("--fs-det-w");
    else root.style.setProperty("--fs-det-w", `${p}px`);
  }
  // Append up to `n` more of wallList's cards to the wall on stage; true while
  // some are still missing. Focus can outrun the frames (a held stick), so
  // paintWallFocus calls it with no limit before it looks a card up by index.
  function growWall(n = Infinity) {
    if (groups) return false;          // a grouped wall is drawn whole
    const wall = stage.querySelector("#fs-wall");
    if (!wall) return false;
    const have = wall.querySelectorAll(".fs-card").length;
    if (have >= wallList.length) return false;
    const next = wallList.slice(have, have + n);
    wall.insertAdjacentHTML("beforeend",
      next.map((g, k) => cardHTML(g, have + k === wallFocus)).join(""));
    wireCards([...wall.querySelectorAll(".fs-card")].slice(have));
    markPicks();
    return have + next.length < wallList.length;
  }
  // The ticks: a card is ticked when its game is in the wall's picks.
  function markPicks() {
    const set = picks();
    stage.querySelectorAll(".fs-card[data-id]").forEach((el) =>
      el.classList.toggle("picked", set.has(Number(el.dataset.id))));
  }
  // C5/C7: open an arbitrary list of games as a wall titled `label` (from a shelf's
  // "Show all" or a collection card). B returns to the screen it came from.
  function openShelfAll(list, label) {
    srcList = dedupeGames(list || []);
    wallTitle = label || "";
    wallFocus = 0;
    c.openScreen({ kind: "wall", sub: true, keep: true });
    renderWall(true);
    c.renderActbar();
    blip("select");
  }
  // "Done" turns the search results into a wall, replacing search's stage —
  // the SAME wall renderer, not a second one written out beside it — and a
  // titled sub-wall like "Show all": B takes it down and shows what it was
  // opened over. As a bare `{kind: "wall"}` it looked like a tab's own wall,
  // so B "went Home" from the Library tab and the "Search: …" title never
  // painted. The wall it covers keeps its focus on its own entry.
  function enterSearchWall(res, title) {
    const base = c.stack.screen("wall");
    if (base && base.browse) base.focus = wallFocus;
    srcList = res; wallFocus = 0; wallTitle = title;
    c.openScreen({ kind: "wall", sub: true, keep: true });
    renderWall(true);
    c.renderActbar();
  }
  function detailHTML(g) {
    if (!g) return "";
    const genres = jsonList(g.genres).slice(0, 3).join(" · ");   // facts escapes once
    const facts = [year(g), g.developer, genres, ratingLabel(g), playtimeLabel(g),
      STATUS_LABEL[g.completion_status]].filter(Boolean).map(esc).join("&nbsp;·&nbsp;");
    return `
      ${g.logo_path ? `<img class="fs-det-logo" src="${mediaUrl(g.logo_path, WIDTHS.logo)}" alt="">`
                    : `<h2 class="fs-det-title">${esc(g.title)}</h2>`}
      ${ctrlPillHTML(g, 15)}
      ${g.favorite ? favChipHTML() : ""}
      <p class="fs-det-facts">${facts}</p>
      ${g.summary ? `<p class="fs-det-summary">${esc(g.summary)}</p>` : ""}
      <p class="fs-hero-hint">${c.glyText("select")} Open&nbsp;&nbsp;${c.glyText("x")} Details</p>`;
  }
  const cols = () => layoutCols(stage.querySelectorAll("#fs-wall .fs-card"));
  // Grouped walls have no single column count: the card on the same row above
  // or below, or beside, by geometry. Ungrouped walls keep moveFocus.
  function moveGeom(i, dir) {
    const cards = [...stage.querySelectorAll(".fs-card")];
    const cur = cards[i]?.getBoundingClientRect();
    if (!cur) return i;
    const cx = cur.left + cur.width / 2, cy = cur.top + cur.height / 2;
    const vert = dir === "up" || dir === "down";
    let best = i, score = Infinity;
    cards.forEach((el, j) => {
      if (j === i) return;
      const b = el.getBoundingClientRect();
      const dx = b.left + b.width / 2 - cx, dy = b.top + b.height / 2 - cy;
      const ahead = dir === "down" ? dy > 4 : dir === "up" ? dy < -4
        : dir === "right" ? dx > 4 : dx < -4;
      if (!ahead) return;
      const along = vert ? Math.abs(dy) : Math.abs(dx);
      const across = vert ? Math.abs(dx) : Math.abs(dy);
      const s = along + across * 3;
      if (s < score) { score = s; best = j; }
    });
    return best;
  }
  function paintWallFocus() {
    if (wallFocus >= stage.querySelectorAll(".fs-card").length) growWall();
    const cards = stage.querySelectorAll(".fs-card");
    cards.forEach((card, i) => card.classList.toggle("focus", i === wallFocus));
    cards[wallFocus]?.scrollIntoView({ block: "nearest", behavior: scrollMode() });
    c.renderActbar();
    // The focus ring + scroll are instant; defer the detail-panel rebuild +
    // backdrop wash until focus settles so fast scrubbing stays smooth.
    clearTimeout(c.wallSettle);
    c.wallSettle = setTimeout(() => {
      if (!c.stageAt("wall")) return;
      const det = stage.querySelector("#fs-detail");
      if (det) det.innerHTML = detailHTML(c.stageGame());
      c.washBg(c.stageGame());
    }, 130);
  }

  function wireCards(cards = stage.querySelectorAll(".fs-card")) {
    for (const el of cards) {
      el.addEventListener("click", () => {
        // the exit prompt does not cover the stage: a click here is a "stay"
        if (c.at("exit")) c.closeExitConfirm();
        const id = Number(el.dataset.id);
        wallFocus = wallList.findIndex((g) => g.id === id);
        paintWallFocus();
        if (tools.pick) { togglePick(); return; }
        c.openOverlay();
      });
    }
  }

  // ---------- pick several ----------
  function togglePick() {
    const g = wallList[wallFocus];
    if (!g || g._coll) return;
    const set = picks();
    if (set.has(g.id)) set.delete(g.id); else set.add(g.id);
    markPicks();
    c.renderActbar();
    blip("move");
  }

  // ---------- the tools sheet (View's... RT's): sort · filter · group · view · pick · bulk ----------
  // The lines CYCLE their value in place (one press = the next value), so the
  // sheet never nests and B always closes the one list the user is looking at.
  function reshow() {
    c.renderStage();
    c.sheet.items = toolItems();
    c.renderList();
  }
  function nextStore() {
    const m = tools.model;
    const next = cycle([null, ...storesIn(c.allGames)], m.providers[0] ?? null);
    tools.model = { ...m, providers: next ? [next] : [] };
  }
  function toolItems() {
    const m = tools.model;
    const ticked = picks().size;
    const line = (label, fn) => ({ label, do: () => { fn(); reshow(); } });
    const items = [
      line(`Sort: ${SORT_WORD(tools.sort)}`, () => { tools.sort = cycle(SORT_KEYS, tools.sort); }),
      line(`Order: ${DIR_WORD(tools.dir)}`, () => { tools.dir = -tools.dir; }),
      line(`Group: ${GROUP_WORD(tools.group)}`, () => { tools.group = cycle(GROUP_BYS, tools.group); }),
      line(`Store: ${m.providers[0] ? providerLabel(m.providers[0]) : "All"}`, nextStore),
      line(`Status: ${STATUS_WORDS[m.completion[0] ?? ""]}`, () => {
        const next = cycle(STATUS_KEYS, m.completion[0] ?? "");
        tools.model = { ...m, completion: next ? [next] : [] };
      }),
      line(`Installed: ${INSTALLED_WORDS[String(m.installed)]}`, () => {
        tools.model = { ...m, installed: cycle(INSTALLED_KEYS, m.installed) };
      }),
      line(`Favorites only: ${m.favorite ? "On" : "Off"}`, () => {
        tools.model = { ...m, favorite: m.favorite ? null : true };
      }),
      line(`View: ${CARD_SIZE_LABEL[pref("cardSize")] ?? "Medium"}`, () => {
        setPref("cardSize", cycle(CARD_SIZE_KEYS, pref("cardSize")), prefApi);
        c.applyCardSize();
      }),
      // The Shelf has no ticks (A opens a cover there), so the line is not offered on it
      ...(shelfOn() ? [] : [line(`Pick several: ${tools.pick ? "On" : "Off"}`, () => { tools.pick = !tools.pick; })]),
      line(`Show: ${pref("wall_view") === "shelf" ? "Shelf" : "Covers"}`, () => {
        setPref("wall_view", cycle(["cards", "shelf"], pref("wall_view")), prefApi);
      }),
      line("Scan my games", () => {
        scanProviders().then(() => showToast({ title: "Scanning your games", icon: "refresh" }),
          (e) => couchError("Couldn't start the scan", e));
      }),
      line("Add a game (finish on the desktop)", () =>
        showToast({ title: "Finish this on the desktop", body: "Adding a game needs the desktop's file picker.", icon: "folder" })),
    ];
    if (ticked) {
      items.push({ label: `${ticked} ticked`, do: () => {} });
      items.push(line("Favorite them", () => bulk("favorite", null, "favorited")));
      items.push(line("Take them off favorites", () => bulk("unfavorite", null, "taken off favorites")));
      items.push(line("Mark as Playing", () => bulk("completion", "playing", "marked Playing")));
      items.push(line("Mark as Beaten", () => bulk("completion", "beaten", "marked Beaten")));
      items.push(line("Clear their status", () => bulk("completion", "unset", "cleared")));
      items.push(line("Hide them", () => bulk("hide", null, "hidden")));
      items.push(line("Show them again", () => bulk("unhide", null, "shown again")));
      for (const k of c.couchColls.filter((x) => String(x.key).startsWith("user:")))
        items.push(line(`Add to ${k.name}`, () => addToCollection(k)));
      items.push(line("Clear the ticks", () => picks().clear()));
    }
    return items;
  }
  function openTools() {
    if (c.at("list")) return;
    c.openList({ heading: "Library tools", focus: 0, items: toolItems });
  }

  // The bulk actions: one write for every ticked game, then the couch's own
  // copy of each game is updated so the wall shows it at once.
  async function bulk(op, value, label) {   // `op` is the server's own op name
    const ids = [...picks()];
    if (!ids.length) return;
    try {
      await bulkGames(ids, op, value);
    } catch (e) {
      couchError(`Couldn't change ${ids.length} games`, e);
      return;
    }
    applyLocal(op, value, ids);
    picks().clear();
    showToast({ title: `${ids.length} ${ids.length === 1 ? "game" : "games"} ${label}`, icon: "check" });
    reshow();
  }
  function applyLocal(op, value, ids) {
    const set = new Set(ids);
    if (op === "favorite" || op === "unfavorite") {
      for (const g of [...c.allGames, ...c.hiddenGames]) if (set.has(g.id)) g.favorite = op === "favorite" ? 1 : 0;
    }
    if (op === "completion") for (const g of [...c.allGames, ...c.hiddenGames]) if (set.has(g.id)) g.completion_status = value;
    if (op === "hide" || op === "unhide") {
      const hiding = op === "hide";
      const from = hiding ? c.allGames : c.hiddenGames;
      const to = hiding ? c.hiddenGames : c.allGames;
      for (const g of [...from]) {
        if (!set.has(g.id)) continue;
        from.splice(from.indexOf(g), 1);
        g.hidden = hiding ? 1 : 0;
        to.push(g);
      }
      // the library keeps its title order, whichever list a game came back to
      const ordered = sortGames(c.allGames, "title", 1);
      c.allGames.splice(0, c.allGames.length, ...ordered);
      c.all = visibleGames(c.allGames, pref("hideNoController"));
    }
  }
  async function addToCollection(k) {
    const ids = [...picks()];
    if (!ids.length) return;
    const id = Number(String(k.key).slice("user:".length));
    try {
      await updateUserCollectionGames(id, ids, "add");
    } catch (e) {
      couchError(`Couldn't add them to ${k.name}`, e);
      return;
    }
    const have = new Set(k.games.map((g) => g.id));
    for (const g of [...c.allGames, ...c.hiddenGames]) if (ids.includes(g.id) && !have.has(g.id)) k.games.push(g);
    picks().clear();
    showToast({ title: `Added to ${k.name}`, icon: "bookmark" });
    reshow();
  }

  Object.assign(c, { openShelfAll, enterSearchWall, fitWall, openTools });

  return [{
    kind: "wall",
    features: ["nav-library", "nav-stores", "nav-favorites", "nav-finished",
      "nav-tags", "nav-saved-views", "nav-hidden", "lib-sort", "lib-filter", "lib-group",
      "lib-view", "lib-bulk", "lib-add-game", "lib-scan", "nav-studio"],
    render: (_c, entry) => renderWall(!!entry.keep),
    enter() {
      unmountShelf();
      wallFocus = 0;
      // A saved view opens the order it saved (its facets are its own filter)
      const spec = wallSpec(c.dest().source, wallCtx(c));
      if (spec?.sort && SORT_KEYS.includes(spec.sort.by)) {
        tools.sort = spec.sort.by;
        tools.dir = spec.sort.dir < 0 ? -1 : 1;
      }
      renderWall();
    },
    fit: fitWall,
    stageGame: () => wallList[curIdx()] || null,
    onDir(_c, dir) {
      if (shelf) {
        // the Shelf: Left and Right are one game each way; Left at the first
        // game is the page's edge (Rail's panel), Up leaves to the shell
        if (dir === "up") return "edge";
        if (dir !== "left" && dir !== "right") return true;
        const was = shelf.focus;
        shelf.focusIndex(was + (dir === "right" ? 1 : -1));
        if (shelf.focus === was && dir === "left") return "edge";
        shelfMoved();
        return true;
      }
      const was = wallFocus;
      wallFocus = groups ? moveGeom(wallFocus, dir)
        : moveFocus(wallFocus, dir, cols(), wallList.length);
      // Left on a first card / Up on the top row moves nothing: that is the
      // page's edge, and the shell may take it (Rail's panel, Bands' page row).
      if (wallFocus === was && (dir === "left" || dir === "up")) return "edge";
      paintWallFocus();
      return true;
    },
    onSelect() {
      // Pick several ticks cover cards; the Shelf has no ticks, so A opens there
      if (tools.pick && !shelf) { togglePick(); return; }
      if (shelf) wallFocus = shelf.focus;
      c.openOverlay();
    },
    onAux: (_c, which) => (which === "x" ? c.auxX() : c.openSearch()),
    onSymbols: () => openTools(),
    hints: (_c, _e, h, GLY) => {
      const n = picks().size;
      return tools.pick && !shelf
        ? h("select", GLY.select, "Tick") + (n ? h(null, GLY.fav, `${n} ticked`) : "")
          + h("sym", GLY.sym, "Tools") + h("back", GLY.back, "Back")
        : c.browseHints("Open") + h("sym", GLY.sym, "Tools");
    },
  }];
}
