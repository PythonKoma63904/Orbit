// Couch achievements: orbit's own row over the "closest to finished" wall
// (kind "ach"), and one game's list pushed on top of it (kind "achgame").
// Moved verbatim out of views/fullscreen.js .
//
// The desktop screen is views/achievements.js. The ORDER is not re-derived
// here: `achievementWall` / `wallTotals` are the same pure module that screen
// imports, so "closest to finished" cannot come to mean two things — and games
// with no list are left off entirely, because a screen of empty cards is the
// failure mode of this page.
//
// Two zones, the pattern the search screen already uses (keyboard vs results):
// orbit's own nine are library-wide, so they get their OWN row and are never
// blended into a game's list; the games are a wall below. ↑ off the wall's top
// row lands on the orbit row, ↓ comes back.
import { achievementsSummary, getOrbitAchievements, getAchievements } from "../../api.js";
import { moveFocus } from "../../fs-input.js";
import { achievementWall, wallTotals } from "../../achievements-derive.js";
import { icon } from "../../icons.js";
import { mediaUrl, WIDTHS, focusStyle } from "../../game-art.js";
import { esc, formatDate } from "../../text.js";
import { blip, favBadgeHTML, centerCardInRow, scrollShelf, scrollMode, layoutCols } from "../parts.js";

export function install(c) {
  const { stage, root, view } = c;
  let achWall = [], achTotals = null, achOrbit = null;
  let achZone = "wall", achFocus = 0, orbitFocus = 0, achLoaded = false;
  let achItems = [], achItemFocus = 0;
  let achProgress = null;               // /achievements/summary's `games` map

  async function loadAchievements() {
    if (achLoaded) return;
    achLoaded = true;
    const [summary, orbit] = await Promise.all([
      achievementsSummary().catch(() => ({})),
      getOrbitAchievements().catch(() => null),
    ]);
    if (!view.isConnected) return;
    achProgress = summary.games || {};
    achOrbit = orbit;
    // the STAGE, not the top: if the ☰ menu was opened while this loaded, the
    // list is on top and the screen under it stayed on "Counting…" for good (CO-12)
    if (c.stageAt("ach")) renderAch();
  }
  const orbitItems = () => achOrbit?.items || [];

  function renderAch() {
    achWall = achievementWall(c.all, achProgress || {});
    achTotals = wallTotals(achWall);
    if (achFocus >= achWall.length) achFocus = Math.max(0, achWall.length - 1);
    const orb = orbitItems();
    if (!orb.length) achZone = "wall";
    if (!achWall.length && orb.length) achZone = "orbit";
    const pct = achTotals.total
      ? Math.round((achTotals.unlocked / achTotals.total) * 100) : 0;
    stage.className = "fs-stage fs-achview";
    stage.innerHTML = achProgress === null
      ? `<div class="fs-empty">Counting what you've finished…</div>`
      : `<div class="fs-ach-scroll" id="fs-shelves">
        ${orb.length ? `<section class="fs-shelf fs-ach-sec">
          <h3>orbit's own <span>${achOrbit.unlocked} of ${achOrbit.total}</span></h3>
          <div class="fs-row fs-orbit-row" data-row="0">${orb.map((a, i) =>
            orbitTileHTML(a, achZone === "orbit" && i === orbitFocus)).join("")}</div>
        </section>` : ""}
        ${achWall.length ? `<section class="fs-shelf fs-ach-sec">
          <h3>Closest to finished <span>${achTotals.games} games ·
            ${achTotals.unlocked} of ${achTotals.total} unlocked ·
            ${achTotals.done} finished · ${pct}% overall</span></h3>
          <div class="fs-ach-wall" id="fs-ach-wall">${achWall.map((e, i) =>
            achCardHTML(e, achZone === "wall" && i === achFocus)).join("")}</div>
        </section>`
        : `<div class="fs-empty">No achievement list yet for any of your games —
             they load when you open a game's page.</div>`}
      </div>`;
    for (const el of stage.querySelectorAll("#fs-ach-wall .fs-card"))
      el.addEventListener("click", () => {
        achZone = "wall";
        achFocus = achWall.findIndex((e) => e.game.id === Number(el.dataset.id));
        paintAchFocus();
        openAchGame(achWall[achFocus]);
      });
    c.washBg(c.stageGame(), true);
    requestAnimationFrame(() => { if (c.stageAt("ach")) paintAchFocus(); });
    c.renderActbar();
  }

  // A game's card: the cover is the content, the progress is the frame. The bar
  // and its count sit IN the card (this screen's whole subject is the number),
  // the crown takes the top-left lane and the heart the top-right one.
  function achCardHTML(e, focused) {
    const g = e.game;
    return `<article class="fs-card fs-ach-card${focused ? " focus" : ""}"
        data-id="${g.id}">
      ${g.cover_path ? `<img loading="lazy" src="${mediaUrl(g.cover_path, WIDTHS.cover)}"
                         style="${focusStyle(g, g.cover_path)}" alt="">`
                     : `<div class="ph"><span>${esc(g.title)}</span></div>`}
      <div class="fs-ach-shade"></div>
      ${e.done ? `<span class="fs-ach-crown">${icon("trophy", { size: 14 })}</span>` : ""}
      ${favBadgeHTML(g)}
      <div class="fs-ach-cap">
        <span class="fs-ach-ttl">${esc(g.title)}</span>
        <div class="fs-ach-bar"><i style="width:${e.pct}%"></i></div>
        <span class="fs-ach-num">${e.unlocked} of ${e.total} · ${e.pct}%</span>
      </div>
    </article>`;
  }
  function orbitTileHTML(a, focused) {
    const when = a.unlocked ? formatDate(a.unlocked_at) : null;
    return `<article class="fs-orbit-tile${a.unlocked ? "" : " locked"}${focused ? " focus" : ""}">
      <span class="fs-orbit-ic">${icon(a.icon || "trophy", { size: 22 })}</span>
      <div class="fs-orbit-txt">
        <b>${esc(a.name)}</b>
        <span>${esc(a.desc)}</span>
        <i>${when ? esc(when) : "Locked"}</i>
      </div>
    </article>`;
  }
  const achCols = () => layoutCols(stage.querySelectorAll("#fs-ach-wall .fs-card"));
  function paintAchFocus() {
    stage.querySelectorAll("#fs-ach-wall .fs-card").forEach((card, i) =>
      card.classList.toggle("focus", achZone === "wall" && i === achFocus));
    const tiles = stage.querySelectorAll(".fs-orbit-tile");
    tiles.forEach((t, i) => t.classList.toggle("focus", achZone === "orbit" && i === orbitFocus));
    if (achZone === "orbit") {
      const row = stage.querySelector(".fs-orbit-row");
      centerCardInRow(row, tiles[orbitFocus]);
      scrollShelf(stage, 0);
    } else {
      stage.querySelectorAll("#fs-ach-wall .fs-card")[achFocus]
        ?.scrollIntoView({ block: "nearest", behavior: scrollMode() });
    }
    c.renderActbar();
    clearTimeout(c.wallSettle);
    c.wallSettle = setTimeout(() => { if (c.stageAt("ach")) c.washBg(c.stageGame()); }, 130);
  }

  // One game's list, opened from the wall. A grid of tiles big enough to read
  // from a sofa — name, what you did for it, and when.
  async function openAchGame(entry) {
    if (!entry) return;
    const g = entry.game;
    achItems = []; achItemFocus = 0;
    // One game's list sits ON the achievements wall — push, so B comes back to
    // it. The pushed entry is also the async guard below: if anything replaced
    // this screen while the fetch was in flight, it is no longer on the stack.
    const screen = c.stack.push({ kind: "achgame", game: g, note: "Loading the list…" });
    renderAchGame();
    blip("select");
    const data = await getAchievements(g.id).catch(() => ({}));
    if (!view.isConnected || c.stack.screen("achgame") !== screen) return;
    achItems = data.items || [];
    screen.note = achItems.length ? null : (data.reason || "No list for this game.");
    renderAchGame();
  }
  function renderAchGame() {
    const s = c.stack.screen("achgame");
    if (!s) return;
    const g = s.game, note = s.note;
    const got = achItems.filter((a) => a.unlocked).length;
    if (achItemFocus >= achItems.length) achItemFocus = Math.max(0, achItems.length - 1);
    stage.className = "fs-stage fs-achgame";
    stage.innerHTML = `
      <header class="fs-achg-head">
        ${g.logo_path ? `<img class="fs-achg-logo" src="${mediaUrl(g.logo_path, WIDTHS.logo)}" alt="">`
                      : `<h2>${esc(g.title)}</h2>`}
        <p>${note ? esc(note) : `${got} of ${achItems.length} unlocked ·
          ${Math.round((got / achItems.length) * 100)}%`}</p>
      </header>
      <div class="fs-achg-grid" id="fs-achg-grid">${achItems.map((a, i) =>
        achItemHTML(a, i === achItemFocus)).join("")}</div>`;
    c.renderActbar();
    root.focus();
  }
  function achItemHTML(a, focused) {
    const when = a.unlocked ? formatDate(a.unlocked_at) : null;
    return `<article class="fs-achg-item${a.unlocked ? "" : " locked"}${focused ? " focus" : ""}">
      ${a.icon ? `<img class="fs-achg-ic" loading="lazy" src="${esc(a.icon)}" alt="">`
               : `<span class="fs-achg-ic noart">${icon("trophy", { size: 22 })}</span>`}
      <div class="fs-achg-txt">
        <b>${esc(a.name)}</b>
        <span>${esc(a.desc || (a.unlocked ? "Steam gives no description for this one."
          : "Hidden — Steam won't say what this one is until you unlock it."))}</span>
      </div>
      <span class="fs-achg-when">${when ? esc(when) : ""}</span>
    </article>`;
  }
  const achGameCols = () => layoutCols(stage.querySelectorAll("#fs-achg-grid .fs-achg-item"));
  function paintAchGameFocus() {
    const tiles = stage.querySelectorAll(".fs-achg-item");
    tiles.forEach((t, i) => t.classList.toggle("focus", i === achItemFocus));
    tiles[achItemFocus]?.scrollIntoView({ block: "nearest", behavior: scrollMode() });
  }
  // Opened from the Quick menu (☰), not from a tab. It sits ON TOP of whichever
  // tab you were on — the same shape as the genre picker — so B puts you back
  // exactly where you were instead of on Home. `browse()` says both halves of
  // that at once: it replaces everything the tab was carrying (a game page, a
  // sub-wall, an open overlay) AND registers itself as a browse screen, so a
  // game page opened from here comes back to IT rather than to the tab.
  function openAchievements() {
    c.leaveZone();
    c.hideLayers();
    c.stack.browse({ kind: "ach" });
    achItems = [];
    achZone = "wall"; achFocus = 0; orbitFocus = 0;
    renderAch();
    loadAchievements();
    blip("select");
    root.focus();
  }

  Object.assign(c, { openAchievements, openAchGame, forgetAchList: () => { achItems = []; } });

  return [{
    kind: "ach",
    features: ["nav-achievements"],
    render: renderAch,
    stageGame: () => (achZone === "wall" ? (achWall[achFocus]?.game || null) : null),
    onDir(_c, dir) {
      // Two zones: the orbit row on top, the game wall below. ↑ off the wall's
      // FIRST row crosses to the row; ↓ from the row comes back.
      const orb = orbitItems().length;
      if (achZone === "orbit") {
        if (dir === "down" && achWall.length) { achZone = "wall"; }
        else orbitFocus = moveFocus(orbitFocus, dir, orb, orb);
      } else {
        const cl = achCols();
        if (dir === "up" && achFocus < cl && orb) achZone = "orbit";
        else achFocus = moveFocus(achFocus, dir, cl, achWall.length);
      }
      paintAchFocus();
      return true;
    },
    onSelect() { if (achZone === "wall") openAchGame(achWall[achFocus]); },
    onBack() { c.popStage(); c.renderActbar(); root.focus(); return true; },
    onAux: (_c, which) => (which === "x" ? c.auxX() : c.openSearch()),
    hints: (_c, _e, h, GLY) => (achZone === "wall" ? h("select", GLY.select, "See the list") : "")
      + (c.focusedGame() ? h("fav", GLY.fav, c.favLabel()) : "")
      + h(null, "↕↔", "Navigate")
      + h("back", GLY.back, "Back") + h("tabs", GLY.tabs, "Tabs") + h("menu", "☰", "Menu"),
  }, {
    kind: "achgame",
    features: [],
    render: renderAchGame,
    stageGame: () => c.stack.screen("achgame")?.game || null,
    onDir(_c, dir) {
      achItemFocus = moveFocus(achItemFocus, dir, achGameCols(), achItems.length);
      paintAchGameFocus();
      return true;
    },
    onSelect() { /* the list is a read: nothing to open */ },
    onBack() { achItems = []; c.popStage(); root.focus(); return true; },
    onAux: (_c, which) => { if (which === "x") c.auxX(); },
    hints: (_c, _e, h, GLY) => h(null, "↕↔", "Navigate") + h("back", GLY.back, "Back"),
  }];
}
