// Rail — couch's default way around. An icon rail down the left in the desktop
// sidebar's order, the orbit mark at its top and the clock and battery at its
// foot; the stage on the right with the page's own tabs (LB/RB) in the header.
// View, or Left at a page's left edge, opens the labelled panel — the desktop's
// sections with their counts and the scan line — as the `nav` layer; B closes it.
//
// A shell owns WHERE the way around lives and nothing else: no page logic and
// no API calls (guarded: shells import no api.js). Every place comes from ONE
// list, couch-nav-derive.destinations(); this file only keeps the places Rail
// can open today (LIVE) and turns each one into a destination the wall and the
// store can show. The rail and the panel are two projections of that list.
import { destinations, railItems, guideSections, SCREEN_PLACES } from "../../couch-nav-derive.js";
import { wallSpec } from "../../couch-library-derive.js";
import { icon } from "../../icons.js";
import { orbitMark } from "../../orbit-mark.js";
import { esc } from "../../text.js";
import { isCustomSource, providerLabel } from "../../labels.js";
import { taskSnapshot } from "../../taskbar.js";
import { isAsleep } from "../../idle.js";
import { paintNavFocus } from "../pages/nav.js";
import { wallCtx } from "../parts.js";

// a fold's chevron, by open (0 shut, 1 open) — an index, not a ternary of names
const FOLD_ICON = ["chevronRight", "chevronDown"];

// A derived place → the destination the stage shows, or null when Rail cannot
// open it yet (a page that has not shipped). A wall's games come from the one
// model (couch-library-derive wallSpec), the same one Bands and Guide read.
function destOf(c, d) {
  if (d.kind === "home" || d.kind === "store" || d.kind === "wishlist" || d.kind === "stats")
    return { id: d.id, label: d.label, kind: d.kind };
  if (d.kind === "collections") return { id: d.id, label: d.label, kind: "collections" };
  if (SCREEN_PLACES.has(d.kind)) return { id: d.id, label: d.label, kind: d.kind };
  if (d.kind === "wall") {
    const spec = wallSpec(d.source, wallCtx(c));
    return spec ? { id: d.id, label: d.label, kind: "wall", source: d.source, filter: spec.filter } : null;
  }
  return null;
}

function livePlaces(c) {
  const collections = c.couchColls.map((k) => ({ key: k.key, name: k.name, count: k.games.length }));
  const out = [];
  for (const d of destinations({ games: c.allGames, collections, tags: c.nav.tags,
                                 views: c.nav.views, hiddenCount: c.hiddenGames.length,
                                 navPrefs: c.nav.navPrefs, isMine: isCustomSource,
                                 providerLabel })) {
    const dest = destOf(c, d);
    // The icon rail pins what couch-nav-derive's railItems pins — the desktop
    // sidebar's order, as the approved Rail mock-up draws it (Wishlist with its
    // price-drop badge and Stats included). Collections is the one exception:
    // the panel lists the collections one by one (Weekend Picks, Retro), not a
    // "Collections" row, so a rail pin would be a place the panel doesn't have.
    if (dest) out.push({ ...d, dest, rail: d.kind === "collections" ? false : d.rail });
  }
  return out;
}

export function makeRail(c) {
  let PLACES = [];          // the places Rail can open — both the rail and the panel read this
  let cur = null;           // the destination on screen: { id, label, kind, filter? }
  let railEl, listEl, panelEl, plistEl, scanEl, scrimEl, tabsEl, titleEl;
  let railFootEl, pfootEl, footItems;
  let scanTimer = 0;

  // ---- the stack, through the layer this shell owns --------------------------
  const navEntry = () => c.stack.screen("nav");

  function openPanel() {
    if (navEntry() || c.stack.top().layer) return;   // a menu or overlay owns View
    const open = {};
    const sec = sectionOf(cur.id);
    if (sec && sec !== "main") open[sec] = true;      // the folder the place is in opens
    c.stack.push({ kind: "nav", layer: true, focus: cur.id, open });
    buildPanel();
    c.renderActbar();
  }
  function closePanel() {
    c.stack.drop("nav");
    c.renderActbar();
    c.root.focus();
  }

  // ---- the panel: the desktop's sections, folded -----------------------------
  function sectionOf(id) {
    return guideSections(PLACES).find((s) => s.items.some((p) => p.id === id))?.id ?? null;
  }
  const rowHTML = (p, sub) =>
    `<button type="button" class="fs-prow${sub ? " fs-psub" : ""}${p.id === cur.id ? " on" : ""}"`
    + ` data-nav="${esc(p.id)}" data-dest="${esc(p.id)}" data-focus="${esc(p.id)}"${sub ? "" : ' data-main="1"'}>`
    + `${icon(p.icon, { size: 20 })}<span class="fs-prow-label">${esc(p.label)}</span>`
    + `${p.count != null ? `<b class="fs-prow-count">${p.count}</b>` : ""}</button>`;

  function buildPanel() {
    const e = navEntry();
    if (!e) return;
    const html = [];
    for (const s of guideSections(PLACES)) {
      // Main, and any section with no heading (the footer pages, Settings…), are flat rows
      if (s.id === "main" || !s.label) { html.push(...s.items.map((p) => rowHTML(p, false))); continue; }
      const open = !!e.open[s.id];
      html.push(`<button type="button" class="fs-pfold" data-fold="${esc(s.id)}"`
        + ` data-focus="fold:${esc(s.id)}" aria-expanded="${open}">`
        + `${icon(FOLD_ICON[+open], { size: 14 })}`
        + `<span class="fs-prow-label">${esc(s.label)}</span><b class="fs-prow-count">${s.items.length}</b></button>`);
      if (open) html.push(...s.items.map((p) => rowHTML(p, true)));
    }
    plistEl.innerHTML = html.join("");
    const keys = [...plistEl.querySelectorAll("[data-focus]")].map((r) => r.dataset.focus);
    if (!keys.includes(e.focus)) e.focus = keys[0] ?? null;
    paintNavFocus(panelEl, e.focus);
    updateScan();
  }

  // The task strip's running task, as the panel's scan line: the strip already
  // words it ("Syncing Epic Games", "41 of 65"), so this only lays it out.
  function updateScan() {
    const t = taskSnapshot()[0];
    if (!t) { scanEl.hidden = true; scanEl.innerHTML = ""; return; }
    const count = t.total ? `${t.done ?? 0} of ${t.total}` : "";
    scanEl.hidden = false;
    scanEl.innerHTML = `<span>${icon("refresh", { size: 16 })} ${esc(t.label)}</span>`
      + (count ? `<b>${esc(count)}</b>` : "")
      + (t.total ? `<i class="fs-pbar"><i style="transform:scaleX(${Math.min(1, (t.done ?? 0) / t.total)})"></i></i>` : "");
  }

  // ---- places ----------------------------------------------------------------
  function go(destId) {
    const p = PLACES.find((x) => x.id === destId);
    if (!p) return;
    cur = p.dest;
    c.enterTab(cur.kind);      // replaces the stack, layers and all
  }
  function view() {
    if (navEntry()) closePanel();
    else openPanel();
  }
  // A row of the panel: a fold opens or shuts, a place goes there.
  function navSelect(el) {
    if (el.dataset.fold) {
      const e = navEntry();
      if (!e) return;
      e.open[el.dataset.fold] = !e.open[el.dataset.fold];
      e.focus = el.dataset.focus;
      buildPanel();
      return;
    }
    go(el.dataset.dest);
  }

  // ---- the header's page tabs (LB/RB's ring, shown) --------------------------
  function paintTabs() {
    const tabs = c.pageTabs();
    const entry = c.stack.stageTop();
    const on = tabs.find((t) => t.id === entry.tab) || tabs[0];
    tabsEl.innerHTML = tabs.map((t) =>
      `<button type="button" data-tab="${esc(t.id)}"${t === on ? ' class="on"' : ""}>${esc(t.label)}</button>`).join("");
  }

  return {
    id: "rail",
    label: "Rail",
    menuStyle: "card",
    pageStyle: "tabs",
    xOnCard: "page",
    viewHint: "Panel",

    mount() {
      PLACES = livePlaces(c);
      c.root.insertAdjacentHTML("beforeend", `
      <nav class="fs-rail" id="fs-rail" aria-label="Places">
        <button type="button" class="fs-rail-mark" id="fs-rail-mark" aria-label="Open all sections">${orbitMark({ size: 38 })}</button>
        <div class="fs-rail-list" id="fs-rail-list">${railItems(PLACES).rail.map((p) =>
          `<button type="button" class="fs-rail-item" data-rail="${esc(p.id)}" aria-label="${esc(p.label)}">${icon(p.icon, { size: 22 })}</button>`).join("")}</div>
        <div class="fs-rail-foot" id="fs-rail-foot"></div>
      </nav>
      <div class="fs-main">
        <header class="fs-nav fs-rail-head">
          <span class="fs-rail-title" id="fs-rail-title"></span>
          <nav class="fs-tabs" id="fs-tabs"></nav>
          <button class="fs-navbtn" id="fs-search">${icon("search", { size: 17 })} Search ${c.glyKbd("y", "gly-y")}</button>
          <button class="fs-navbtn" id="fs-menu">${icon("list", { size: 17 })} Menu</button>
        </header>
        <div class="fs-stage" id="fs-stage"></div>
        <footer class="fs-actbar" id="fs-actbar"></footer>
      </div>
      <div class="fs-scrim" id="fs-scrim" hidden></div>
      <aside class="fs-panel" id="fs-panel" hidden>
        <div class="fs-phead">${orbitMark({ size: 30 })}<b>orbit</b></div>
        <div class="fs-pscan" id="fs-pscan" hidden></div>
        <div class="fs-plist" id="fs-plist"></div>
        <div class="fs-rail-foot" id="fs-pfoot"></div>
      </aside>`);
      // the clock and the battery are ONE element pair, moved to whichever foot
      // is showing: the rail's, or the panel's while the panel covers the rail.
      // chrome.js keeps the same elements current either way.
      footItems = c.root.querySelector("#fs-foot-items") || document.createElement("div");
      footItems.id = "fs-foot-items";
      footItems.className = "fs-foot-items";
      footItems.innerHTML = `<span class="fs-batt" id="fs-batt" hidden><span class="bi"><i></i></span><span id="fs-batt-pct"></span></span>`
        + `<span class="fs-clock" id="fs-clock"></span>`;
      railFootEl = c.root.querySelector("#fs-rail-foot");
      pfootEl = c.root.querySelector("#fs-pfoot");
      railFootEl.appendChild(footItems);
      railEl = c.root.querySelector("#fs-rail");
      listEl = c.root.querySelector("#fs-rail-list");
      panelEl = c.root.querySelector("#fs-panel");
      plistEl = c.root.querySelector("#fs-plist");
      scanEl = c.root.querySelector("#fs-pscan");
      scrimEl = c.root.querySelector("#fs-scrim");
      tabsEl = c.root.querySelector("#fs-tabs");
      titleEl = c.root.querySelector("#fs-rail-title");

      // every listener is bound ONCE, here, on elements that live as long as the couch
      c.root.querySelector("#fs-rail-mark").addEventListener("click", () => view());
      listEl.addEventListener("click", (e) => {
        const b = e.target.closest("[data-rail]");
        if (b) { go(b.dataset.rail); c.root.focus(); }
      });
      plistEl.addEventListener("click", (e) => {
        const b = e.target.closest("[data-focus]");
        if (!b || !navEntry()) return;
        navEntry().focus = b.dataset.focus;
        navSelect(b);
        c.root.focus();
      });
      scrimEl.addEventListener("click", () => closePanel());
      tabsEl.addEventListener("click", (e) => {
        const b = e.target.closest("[data-tab]");
        if (b) c.pickTab(b.dataset.tab);
      });
      c.root.querySelector("#fs-search").addEventListener("click", () => c.openSearch());
      c.root.querySelector("#fs-menu").addEventListener("click", () => c.openMenu());
      // the scan line follows the task strip while the panel is open, and is
      // still while couch is asleep (idle.js)
      scanTimer = setInterval(() => { if (navEntry() && !isAsleep()) updateScan(); }, 2000);

      return { stageEl: c.root.querySelector("#fs-stage"), barEl: c.root.querySelector("#fs-actbar"),
               clockEl: c.root.querySelector("#fs-clock"), battEl: c.root.querySelector("#fs-batt") };
    },

    // Where couch opens: Home, the place every Rail starts on (it is the first
    // pinned place). Returns the kind the base screen is.
    start() {
      cur = (PLACES.find((p) => p.id === "home") ?? PLACES[0])?.dest ?? { id: "home", label: "Home", kind: "home" };
      return cur.kind;
    },

    // What paints. The stack is the only truth: a layer that is gone leaves no panel.
    paint() {
      const open = !!navEntry();
      panelEl.hidden = !open;
      scrimEl.hidden = !open;
      const foot = open ? pfootEl : railFootEl;
      if (footItems.parentNode !== foot) foot.appendChild(footItems);
      c.root.classList.toggle("panel-open", open);
      for (const b of listEl.querySelectorAll("[data-rail]"))
        b.classList.toggle("on", b.dataset.rail === cur.id);
      // a screen that is a place of its own (Settings) titles the stage
      // it is on, while the rail keeps the place it was opened from
      const top = c.stack.stageTop();
      const own = SCREEN_PLACES.has(top.kind) ? PLACES.find((p) => p.dest.kind === top.kind) : null;
      titleEl.textContent = (own ?? { dest: cur }).dest.label;
      paintTabs();
    },

    unmount() { clearInterval(scanTimer); },

    dest: () => cur,
    dests: () => PLACES.map((p) => p.id),
    go: (destId) => go(destId),
    bumpers: () => "page",       // LB/RB are the page's own tabs (the header shows them)
    tab() {},
    view: () => view(),
    edge(dir) { if (dir === "left") openPanel(); },
    leaveZone() {},

    // The nav layer's hooks (pages/nav.js): the panel is this shell's to draw.
    navEl: () => panelEl,
    navSelect: (_c, el) => navSelect(el),
  };
}
