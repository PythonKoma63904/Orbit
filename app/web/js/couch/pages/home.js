// Couch Home — the hero spotlight over horizontal shelves (and a genre tab's
// shelves). Moved verbatim out of views/fullscreen.js .
import { heroFit, moveShelfFocus, padCount } from "../../fs-input.js";
import { partyWords, sofaGames, tonightCount, tonightGames } from "../../players-derive.js";
import { dedupeGames, shuffleSeeded } from "../../shelf-util.js";
import { smartSummaries, gamesFor } from "../../smart-collections.js";
import { icon } from "../../icons.js";
import { mediaUrl, WIDTHS } from "../../game-art.js";
import { esc, firstSentence, cssUrl, formatDate } from "../../text.js";
import { lastPlayedMax } from "../../game-signals.js";
import { jsonList, year, ratingLabel, playtimeLabel, gameGenres, titleCase, artOf, posOf,
         favChipHTML, cardHTML, wideCardHTML, collCardHTML, ctrlPillHTML,
         centerCardInRow, scrollShelf, SHELF_ANCHOR } from "../parts.js";

// "Tonight we're: 4" (☰ menu) — `{ n, at }`. Module-level, so it
// survives leaving couch and coming back the same evening; it is an answer
// about ONE evening, so `tonightCount` lets it run out at 6 a.m. and it is
// never written to settings (a Tuesday is not a party because Saturday was).
let tonightPick = null;
export const tonight = {
  get: () => tonightPick,
  set: (v) => { tonightPick = v; },
};

export function install(c) {
  const { stage, root } = c;
  let homePos = { row: 0, col: 0 };
  let shelves = [];
  let homeSettle = 0;           // C9: defer hero/backdrop work until focus settles
  // The sofa row: how many controllers are connected. Counted every
  // poll, never used to choose which pad DRIVES — that is still the first one.
  // `sofaDue` = the count crossed into or out of "two or more" and Home has
  // not been repainted for it yet; `sofaArrive` = the next Home paint slides
  // the row in (only when it arrives under the user's eyes, not on every revisit).
  let pads = 0, sofaDue = false, sofaArrive = false;
  c.onTeardown(() => clearTimeout(homeSettle));

  // C5: is the home focus on a shelf's trailing "Show all" card?
  function isShowAllFocus() {
    const s = shelves[homePos.row];
    return !!(s && s.showAll && homePos.col >= s.games.length);
  }
  function stageGame() {
    const s = shelves[homePos.row];
    if (!s) return null;
    if (s.kind === "collections") {           // synthetic so hero/backdrop work
      const it = s.items[Math.min(homePos.col, s.items.length - 1)];
      return it ? { _coll: true, id: "coll", title: it.name, installed: true,
        cover_path: it.games.find((g) => g.cover_path)?.cover_path || null,
        background_path: it.cover, summary: `${it.games.length} games in this collection` } : null;
    }
    return s.games[Math.min(homePos.col, s.games.length - 1)] || null;
  }

  // ---------- HOME (hero + shelves) ----------
  const SHELF_CAP = 12;     // C5: show ≤12 cards in a row; the rest is behind "Show all"
  // Cap a shelf to SHELF_CAP cards; the full (deduped) list rides along as `full`
  // and `showAll` flags a trailing "Show all" card that opens it as a wall.
  function capShelf(label, list, style) {
    const games = dedupeGames(list);
    return { label, style: style || "poster", full: games,
      games: games.slice(0, SHELF_CAP), showAll: games.length > SHELF_CAP };
  }
  function buildShelves() {
    const all = c.all;
    // account-aware: a game played only on Steam still belongs in "Recent"
    const recent = all.filter((g) => lastPlayedMax(g))
      .sort((a, b) => (lastPlayedMax(b) || "").localeCompare(lastPlayedMax(a) || ""));
    const added = [...all].sort((a, b) => (b.added_at || "").localeCompare(a.added_at || ""));
    const ctrl = all.filter((g) => g.controller_support === "full");
    const favs = all.filter((g) => g.favorite);
    const backlog = all.filter((g) => ["plan", "playing"].includes(g.completion_status));
    // style: "poster" (tall covers) or "wide" (16:9 cinematic key-art cards) so
    // the home varies like a real console home instead of identical poster strips.
    const defs = [["Continue playing", recent, "poster"]];
    // right under what the user was playing: a second controller brings
    // in the games two (or three, four…) can play on this one screen, and
    // "Tonight we're: 4" from the ☰ menu brings in what four of you can play.
    // Each is only there while it is true — an empty one is not drawn.
    if (pads >= 2) {
      defs.push(["Play together on this screen", sofaGames(all, pads), "poster",
                 { cls: "fs-sofa", note: `${pads} controllers` }]);
    }
    const party = tonightCount(tonightPick, Date.now());
    if (party) defs.push([`Tonight, ${partyWords(party)} of you`, tonightGames(all, party), "poster"]);
    defs.push(
      ["Recently added", added, "wide"],
      ["Controller-ready", ctrl, "poster"], ["Favorites", favs, "wide"],
      ["From your backlog", backlog, "poster"],
    );
    // Smart auto-collections ride along on couch home too — only the non-empty
    // ones, just before "All games". 
    for (const s of smartSummaries(all))
      defs.push([s.label, gamesFor(s.id, all), "poster"]);
    defs.push(["All games", all, "poster"]);
    // C6 dedupe + C5 cap. Home rows keep their meaningful order (just deduped).
    const out = defs.filter(([, list]) => list.length)
      .map(([label, list, style, extra]) => ({ ...capShelf(label, list, style), ...extra }));
    // C7: a Collections row (Hades II, Celeste…) — special cards that open the
    // collection as a wall. Slotted just before "All games".
    if (c.couchColls.length) {
      const row = { label: "Collections", kind: "collections", style: "wide", items: c.couchColls };
      out.splice(Math.max(0, out.length - 1), 0, row);
    }
    return out;
  }

  // A genre tab → "All <genre>" on top, then sub-shelves that cross-cut it
  // (Controller-ready, Multiplayer, and the granular sub-genres present).
  function buildGenreShelves(name) {
    const base = c.all.filter((g) => gameGenres(g).includes(name));
    const defs = [[`All ${titleCase(name)}`, base]];
    const cr = base.filter((g) => g.controller_support === "full");
    if (cr.length) defs.push(["Controller-ready", cr]);
    const mp = base.filter((g) => g.multiplayer && !["none", "unknown"].includes(g.multiplayer));
    if (mp.length) defs.push([`${titleCase(name)} · Multiplayer`, mp]);
    const sub = new Map();
    for (const g of base) for (const x of new Set(gameGenres(g)))
      if (x !== name) sub.set(x, (sub.get(x) || 0) + 1);
    for (const [s] of [...sub.entries()].filter(([, n]) => n >= 2)
        .sort((a, b) => b[1] - a[1]).slice(0, 6))
      defs.push([titleCase(s), base.filter((g) => gameGenres(g).includes(s))]);
    // C6: dedupe + SHUFFLE (seeded per label, stable in a session) so the
    // cross-cut sub-shelves don't read as mirror images of "All". C5: cap + show-all.
    return defs.filter(([, l]) => l.length).map(([label, list]) =>
      capShelf(label, shuffleSeeded(dedupeGames(list), label + name)));
  }

  function shelvesForTab() {
    const tab = c.dest();
    return tab.id.startsWith("genre:") ? buildGenreShelves(tab.id.slice(6)) : buildShelves();
  }

  function renderHome() {
    shelves = shelvesForTab();
    if (homePos.row >= shelves.length) homePos = { row: 0, col: 0 };
    sofaDue = false;                    // this paint already counted the pads
    const arrive = sofaArrive;
    sofaArrive = false;
    const g = c.stageGame();
    stage.className = "fs-stage fs-home";
    stage.innerHTML = `
      <section class="fs-hero" id="fs-hero">
        <div class="fs-hero-art" id="fs-hero-art"></div>
        <div class="fs-hero-scrim"></div>
        <div class="fs-hero-body" id="fs-hero-body">${heroHTML(g)}</div>
      </section>
      <div class="fs-shelves" id="fs-shelves">${shelves.map((s, r) => `
        <div class="fs-shelf${s.cls ? ` ${s.cls}` : ""}${s.cls && arrive ? " arrive" : ""}">
          <h3>${esc(s.label)}${s.note ? `<small>${esc(s.note)}</small>` : ""}</h3>
          <div class="fs-row${s.style === "wide" ? " wide" : ""}" data-row="${r}">${
            s.kind === "collections"
              ? s.items.map((it, col) => collCardHTML(it, col, r === homePos.row && col === homePos.col)).join("")
              : s.games.map((gm, col) =>
                  (s.style === "wide" ? wideCardHTML : cardHTML)(gm, r === homePos.row && col === homePos.col)).join("")
                + (s.showAll ? showAllCardHTML(s, r) : "")}</div>
        </div>`).join("")}</div>`;
    wireCards();
    fitHome();
    c.washBg(g, true);          // initial render — paint the backdrop immediately
    setHeroMedia(g);
    scrollShelf(stage, homePos.row);
  }

  // Repaint Home for rows that came or went (a controller, tonight's party)
  // without moving the user: the focus stays on the same game in the same row,
  // wherever that row now sits. If the row the user was on is the one that left,
  // the row that took its place gets the focus.
  function refreshHomeRows() {
    const was = shelves[homePos.row];
    const id = c.stageGame()?.id;
    const next = shelvesForTab();
    let row = was ? next.findIndex((x) => x.label === was.label) : -1;
    if (row < 0) row = Math.min(homePos.row, Math.max(0, next.length - 1));
    const s = next[row];
    const len = s ? (s.kind === "collections" ? s.items.length
      : s.games.length + (s.showAll ? 1 : 0)) : 1;
    const at = s?.games ? s.games.findIndex((x) => x.id === id) : -1;
    homePos = { row, col: at >= 0 ? at : Math.min(homePos.col, Math.max(0, len - 1)) };
    renderHome();
  }
  // Called from the pad poll every frame: cheap until the count crosses into
  // or out of "two or more" (or changes while there), then Home is repainted
  // once — straight away if Home is what the user is looking at, or the moment the user
  // is back on it if a layer (the ☰ menu, a game overlay) is up.
  function countPads(list) {
    const n = padCount(list);
    if (n !== pads) {
      if (n >= 2 || pads >= 2) { sofaDue = true; sofaArrive = n >= 2 && pads < 2; }
      pads = n;
    }
    if (sofaDue && c.at("home") && c.dest().id === "home") refreshHomeRows();
  }

  // ---- Home, fitted to the screen it is on (CO-04) --------------------------
  // The focused shelf is parked SHELF_ANCHOR px under the hero, and its card's
  // focus ring has to end clear of the action bar. At 1920×1080 there is room
  // to spare and nothing here changes a pixel; at 1280×720 — a 1080p TV at
  // 150% — the hero gives way, in px handed to CSS and through
  // `heroFit` (fs-input.js), which also says what the hero still has room to
  // say. Runs on every Home render, on a card-size change and on a resize: the
  // first render happens BEFORE the OS fullscreen lands, at the desktop
  // window's size. It measures the STAGE box the shell gives it, never the
  // window.
  const BAR_CLEAR = 8;       // the ring stops this far above the action bar
  function fitHome() {
    const hero = stage.querySelector("#fs-hero");
    // the tallest card the stage can focus: a poster row's, when there is one
    const card = stage.querySelector(".fs-row:not(.wide) .fs-card")
      || stage.querySelector(".fs-row .fs-card");
    if (!hero || !card) return;
    // measure the approved size with nothing of ours applied (a hidden hero
    // measures 0 and would stay hidden on a TV that has since grown)
    root.style.removeProperty("--fs-hero-h");
    delete root.dataset.hero;
    const natural = hero.offsetHeight;          // what the approved layout gives it here
    const shelf = card.closest(".fs-shelf");
    // `.fs-card.focus` is scale(1.09) translateY(-4px) with a 6px halo, so the
    // ring ends 0.045·h − 4.36 + 6.54 below the card's layout box (offsetTop is
    // transform-free; the tripwire in test_ui_couch measures the real ring).
    const h = card.offsetHeight;
    const below = SHELF_ANCHOR + (card.offsetTop - shelf.offsetTop) + h * 1.045 + 2.18 + BAR_CLEAR;
    const fit = heroFit(natural, stage.clientHeight - below);
    if (fit.height != null) root.style.setProperty("--fs-hero-h", `${fit.height}px`);
    if (fit.logo != null) root.style.setProperty("--fs-hero-logo", `${fit.logo}px`);
    else root.style.removeProperty("--fs-hero-logo");
    root.dataset.hero = fit.tier;
  }

  // Recognizable hero art (the game's key art behind the logo) + a debounced
  // muted trailer that fades in once focus settles (like the desktop home hero).
  function setHeroMedia(g) {
    const artEl = stage.querySelector("#fs-hero-art");
    const heroEl = stage.querySelector("#fs-hero");
    if (!artEl || !g) return;
    const art = artOf(g);
    artEl.style.backgroundImage = art ? `url('${cssUrl(art)}')` : "none";
    artEl.style.backgroundPosition = posOf(g);
    c.mountTrailer(heroEl, g, stage.querySelector(".fs-hero-scrim"));
  }

  function heroHTML(g) {
    if (!g) return `<div class="fs-hero-empty">No games yet.</div>`;
    if (g._coll) return `
      <h1 class="fs-hero-title">${esc(g.title)}</h1>
      <p class="fs-hero-facts">Collection</p>
      <p class="fs-hero-summary">${esc(g.summary)}</p>
      <p class="fs-hero-hint">${c.glyText("select")} Open</p>`;
    // raw here — the facts line escapes ONCE below (pre-escaping painted a
    // literal &#39; for genres like "Beat 'em up")
    const genres = jsonList(g.genres).slice(0, 3).join(" · ");
    const facts = [year(g), g.developer, genres, ratingLabel(g), playtimeLabel(g)]
      .filter(Boolean).map(esc).join("&nbsp;·&nbsp;");
    // D: the one game couch mode opens on says so, with the date, so "where I
    // was" is a fact on screen and not something the user has to remember.
    const resumeOn = g.id === lastPlayedGame()?.id ? formatDate(lastPlayedMax(g)) : null;
    return `
      ${g.logo_path ? `<img class="fs-hero-logo" src="${mediaUrl(g.logo_path, WIDTHS.logo)}" alt="">`
                    : `<h1 class="fs-hero-title">${esc(g.title)}</h1>`}
      <div class="fs-hero-meta">
        ${ctrlPillHTML(g, 16)}
        ${g.favorite ? favChipHTML() : ""}
        ${resumeOn ? `<span class="fs-hero-resume">${icon("clock", { size: 14 })} Resume · last played ${esc(resumeOn)}</span>` : ""}
        ${g.installed ? "" : `<span class="fs-hero-ni">Not installed</span>`}
      </div>
      <p class="fs-hero-facts">${facts}</p>
      ${g.summary ? `<p class="fs-hero-summary">${esc(firstSentence(g.summary))}</p>` : ""}
      <p class="fs-hero-hint">${c.glyText("select")} Open&nbsp;&nbsp;${c.glyText("x")} Details</p>`;
  }

  // C5: trailing "Show all (N)" card — the last focusable item in a capped row;
  // activating it opens the shelf's full list as a wall.
  function showAllCardHTML(s, r) {
    const focused = r === homePos.row && homePos.col === s.games.length;
    return `<article class="fs-card${s.style === "wide" ? " wide" : ""} fs-showall${focused ? " focus" : ""}" data-showall="1">
      <div class="fs-showall-inner">${icon("arrowRight", { size: 36 })}
        <span>Show all</span><small>${s.full.length}</small></div>
    </article>`;
  }

  function refreshHero() {
    const body = stage.querySelector("#fs-hero-body");
    const g = c.stageGame();
    if (body) body.innerHTML = heroHTML(g);
    setHeroMedia(g);
  }
  function paintHomeFocus() {
    stage.querySelectorAll(".fs-card.focus").forEach((el) => el.classList.remove("focus"));
    const row = stage.querySelector(`.fs-row[data-row="${homePos.row}"]`);
    const card = row?.children[homePos.col];
    if (card) { card.classList.add("focus"); centerCardInRow(row, card); }
    scrollShelf(stage, homePos.row);
    c.renderActbar();           // cheap, and it says what LT/X do on THIS card
    // C9: the focus move (class swap + row/shelf scroll) is instant; defer the
    // expensive hero rebuild + backdrop wash + trailer mount until focus SETTLES,
    // so scrubbing a shelf doesn't rebuild the hero / reset the trailer / extract
    // an art accent on every single cell (the "extremely laggy" report).
    clearTimeout(homeSettle);
    homeSettle = setTimeout(() => {
      if (c.stageAt("home")) { refreshHero(); c.washBg(c.stageGame()); }
    }, 150);
  }

  function wireCards() {
    for (const el of stage.querySelectorAll(".fs-card")) {
      el.addEventListener("click", () => {
        // The exit prompt is the one layer that does not cover the stage, so a
        // card can be clicked while it is up: that is a "stay", not a click on
        // the screen underneath a live prompt.
        if (c.at("exit")) c.closeExitConfirm();
        if (el.dataset.showall) {                       // C5: "Show all" card
          const r = Number(el.closest(".fs-row")?.dataset.row);
          const s = shelves[r];
          if (s) { homePos = { row: r, col: s.games.length }; c.openShelfAll(s.full, s.label); }
          return;
        }
        if (el.dataset.coll != null) {                  // C7: collection card
          const r = Number(el.closest(".fs-row")?.dataset.row);
          const it = shelves[r]?.items?.[Number(el.dataset.coll)];
          if (it) { homePos = { row: r, col: Number(el.dataset.coll) }; c.openShelfAll(it.games, it.name); }
          return;
        }
        const id = Number(el.dataset.id);
        if (c.stageAt("home")) {
          for (let r = 0; r < shelves.length; r++) {
            const col = shelves[r].games.findIndex((g) => g.id === id);
            if (col >= 0) { homePos = { row: r, col }; break; }
          }
          paintHomeFocus();
        }
        c.openOverlay();
      });
    }
  }

  // ---------- D: what couch mode opens on -----------------------------------
  // The "resume row" already exists:
  // "Continue playing" is the FIRST row of couch Home, every game with any play
  // history, newest first. What did NOT exist is landing on it: `couch.openOn`
  // = "resume" (default) lands on the game the user last played; "lasttab" is the
  // old behaviour. The last thing the user played, account-synced history included
  // (game-signals is the only place that question is answered).
  function lastPlayedGame() {
    let best = null;
    for (const g of c.all) {
      const t = lastPlayedMax(g);
      if (t && (!best || t > lastPlayedMax(best))) best = g;
    }
    return best;
  }
  // Put the home focus on a specific game (wherever it sits in the shelves).
  function focusHomeGame(g) {
    if (!g) return false;
    for (let r = 0; r < shelves.length; r++) {
      const col = (shelves[r].games || []).findIndex((x) => x.id === g.id);
      if (col >= 0) {
        homePos = { row: r, col };
        paintHomeFocus();
        refreshHero();
        c.washBg(g, true);
        return true;
      }
    }
    return false;
  }

  Object.assign(c, { setHeroMedia, refreshHomeRows, countPads, lastPlayedGame, focusHomeGame,
                     fitHome });

  return [{
    kind: "home",
    features: ["nav-home"],
    render: renderHome,
    enter() { homePos = { row: 0, col: 0 }; renderHome(); },
    fit: fitHome,
    stageGame,
    focusedGame: () => (isShowAllFocus() ? null : c.stageGame()),
    onDir(_c, dir) {
      // a collections row's length = its item count; normal rows +1 for "Show all" (C5/C7)
      const was = homePos;
      homePos = moveShelfFocus(homePos, dir, shelves.map((s) =>
        s.kind === "collections" ? s.items.length : s.games.length + (s.showAll ? 1 : 0)));
      // Left on a first card / Up on the top row moves nothing: that is the
      // page's edge, and the shell may take it (Rail's panel, Bands' page row).
      if (homePos.row === was.row && homePos.col === was.col && (dir === "left" || dir === "up")) return "edge";
      paintHomeFocus();
      return true;
    },
    onSelect() {
      if (shelves[homePos.row]?.kind === "collections") {
        const it = shelves[homePos.row].items[homePos.col];
        if (it) c.openShelfAll(it.games, it.name);
      } else if (isShowAllFocus()) {
        c.openShelfAll(shelves[homePos.row].full, shelves[homePos.row].label);
      } else c.openOverlay();
    },
    onBack() { c.openExitConfirm(); return true; },     // the base of every stack
    onAux: (_c, which) => (which === "x" ? c.auxX() : c.openSearch()),
    hints: () => c.browseHints(isShowAllFocus() ? "Show all" : "Open"),
  }];
}
