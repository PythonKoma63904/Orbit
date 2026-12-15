// Guide — the couch layout for the TV, as a shell.
// A centred header with the tab ring (Home + filtered walls + Store + the top
// genres), "More ▾" for the genres that don't fit, Search, Menu and the pad's
// battery; the stage below it; the hint row; the clock. With no drawer open
// this is today's TV couch, pixel for pixel. Its two drawers are additive:
//   · View (8) opens EVERYTHING, the left drawer — every place, grouped like
//     the desktop sidebar, each with its live line, and a preview of the one
//     focused (`renderNav`, the nav layer; the page is couch/pages/nav.js);
//   · Start opens QUICK ACCESS, the right drawer — the ☰ lines and four cards
//     (menu.js draws it through sheet.js, `menuStyle: "drawer"`).
//
// A shell owns WHERE the way around lives and nothing else: no page logic,
// no API calls (guarded: a shell file imports no api.js). Pages ask it for the
// destination the base screen shows (`dest`) and to go somewhere (`go`).
// Moved verbatim out of views/fullscreen.js .
import { navStep, tabsToHide } from "../../fs-input.js";
import { icon } from "../../icons.js";
import { esc, cssUrl } from "../../text.js";
import { orbitMark } from "../../orbit-mark.js";
import { destinations, guideSections, SCREEN_PLACES, SHELF_KINDS } from "../../couch-nav-derive.js";
import { providerLabel, isCustomSource } from "../../labels.js";
import { gameGenres, topGenres, titleCase, blip, artOf, wallCtx } from "../parts.js";
import { wallSpec } from "../../couch-library-derive.js";

// Everything's places that are a TAB of this ring (the wall with that filter).
// Every other place with a filter (installed, finished, a store, a collection)
// takes the ONE picked slot after the fixed tabs — the way a genre from More does.
const PLACE_TAB = { home: "home", store: "store", backlog: "backlog",
  "wall:all": "library", "wall:favorites": "favorites" };

// The games a place shows, as a filter — or null when couch has no wall for it.
// Read by the ring (`placeTab`) and by the preview's art (`placeArt`). A wall's
// games come from the one model every shell reads (couch-library-derive).
function placeFilter(d, c) {
  if (d.id === "backlog") return (g) => ["plan", "playing"].includes(g.completion_status);
  if (d.kind !== "wall") return null;
  return wallSpec(d.source, wallCtx(c))?.filter ?? null;
}

export function makeGuide(c) {
  // ---- tabs (Home + filtered walls + Store + top genres) -------------------
  // Store is appended AFTER the five original tabs and before the genres, so
  // every tab the user already knows keeps its position in the LB/RB ring.
  //
  // Achievements is NOT a tab — "Make it be in the 3 dots
  // menu doesnt need to be at the genres". It opens from the Quick menu (☰)
  // and behaves like the genre picker: a screen ON TOP of whichever tab you
  // were on, which B returns you to.
  const genreTab = (name) => ({ id: "genre:" + name, label: titleCase(name), source: "genre:" + name,
    filter: (g) => gameGenres(g).includes(name) });
  const TABS = [
    { id: "home", label: "Home" },
    { id: "library", label: "Library", source: "all", filter: () => true },
    { id: "controller", label: "Controller-ready", filter: (g) => g.controller_support === "full" },
    { id: "favorites", label: "Favorites", source: "favorites", filter: (g) => g.favorite },
    { id: "backlog", label: "Backlog", filter: (g) => ["plan", "playing"].includes(g.completion_status) },
    { id: "store", label: "Store" },
    ...topGenres(c.allGames, 5).map(genreTab),
  ];
  // A genre picked from More gets ONE extra tab slot after the fixed tabs and
  // the top five, and the next pick replaces it. Every pick used to push a new
  // permanent tab — three picks, three more tabs on the ring for the session
  // (CO-17). A place picked from Everything takes the same slot.
  const BASE_TABS = TABS.length;
  function pickTab(tab) {
    const idx = TABS.findIndex((t) => t.id === tab.id);
    if (idx >= 0) return idx;
    TABS[BASE_TABS] = tab;
    return BASE_TABS;
  }
  function genreTabIndex(name) { return pickTab(genreTab(name)); }
  let tabIdx = 0;
  let tabsEl = null;

  // The "More ▾" stop has the bumper focus. It rides on the stack's BASE
  // entry (`zone`), not in a flag beside the stack: it lives exactly as long
  // as the tab it was set on.
  const moreFocus = () => c.stack.base().zone === "more";
  const setMore = (on) => { c.stack.base().zone = on ? "more" : null; };

  // Genres the nav can't fit as fixed tabs (beyond the top 5) — reachable via
  // the More▾ button and the quick menu so the whole library is browsable.
  function browseableGenres() {
    const shown = new Set(TABS.filter((t) => t.id.startsWith("genre:")).map((t) => t.id.slice(6)));
    // top ~24 library terms minus the ones already shown as tabs — enough to
    // reach the rest of your library without a 50-item wall.
    return topGenres(c.allGames, 24).filter((name) => !shown.has(name));
  }
  const moreHTML = () =>
    `<button class="fs-more${moreFocus() ? " focus" : ""}" id="fs-more">More <span class="fs-more-caret">▾</span></button>`;
  // A shelf page's own tabs (Backlog's moods, Discover's four) take the ring while
  // it is on top. Every other page keeps the TABS ring, as it always did.
  function ownTabs() {
    return SHELF_KINDS.has(c.stack.stageTop().kind) ? c.pageTabs() : [];
  }
  function renderTabs() {
    const own = ownTabs();
    if (own.length) {
      const on = c.stack.stageTop().tab || own[0].id;
      tabsEl.innerHTML = own.map((t) => `<button data-tab="${esc(t.id)}"${t.id === on ? ` class="on"` : ""}>${esc(t.label)}</button>`).join("");
      fitTabs();
      for (const b of tabsEl.querySelectorAll("button[data-tab]"))
        b.addEventListener("click", () => c.pickTab(b.dataset.tab));
      return;
    }
    tabsEl.innerHTML = TABS.map((t, i) => `<button data-i="${i}">${esc(t.label)}</button>`).join("");
    if (browseableGenres().length) tabsEl.insertAdjacentHTML("beforeend", moreHTML());
    fitTabs();
    paintTabs();
    for (const b of tabsEl.querySelectorAll("button[data-i]"))
      b.addEventListener("click", () => switchTab(Number(b.dataset.i)));
    tabsEl.querySelector("#fs-more")?.addEventListener("click", () => c.openGenrePicker());
  }
  // Every screen change lands here. The ring shows a shelf page's own tabs while
  // that page is on top, and the TABS ring again when it is not; otherwise only
  // the highlight moves (paintTabs), as it always did.
  let ringShowsPage = false;
  function paintRing() {
    const own = ownTabs().length > 0;
    if (own || ringShowsPage) renderTabs();
    else paintTabs();
    ringShowsPage = own;
  }
  // The highlight follows the BASE screen, not the tab index: a full-screen
  // page from Everything (Stats, Wishlist, Settings) replaces the base, so no
  // tab stays lit under it. A game page or overlay over a browse screen keeps
  // that tab lit, because the browse screen is still the base.
  function paintTabs() {
    if (!tabsEl) return;
    const kind = c.stack.base().kind;
    const browse = kind === "home" || kind === "wall" || kind === "store";
    for (const b of tabsEl.querySelectorAll("button[data-i]"))
      b.classList.toggle("on", browse && !moreFocus() && Number(b.dataset.i) === tabIdx);
  }
  // One line of tabs, always (`tabsToHide`, fs-input.js). Measured, because
  // the labels are the user's genres and the row is whatever the TV leaves it.
  function fitTabs() {
    const btns = [...tabsEl.querySelectorAll("button[data-i]")];
    btns.forEach((b) => { b.hidden = false; });
    const gap = parseFloat(getComputedStyle(tabsEl).columnGap) || 0;
    const avail = tabsEl.clientWidth;
    const widths = btns.map((b) => b.offsetWidth);
    const moreW = () => tabsEl.querySelector("#fs-more")?.offsetWidth || 0;
    let hide = tabsToHide(widths, moreW(), gap, avail, tabIdx);
    // A hidden tab needs a way in besides LB/RB: More opens the genre picker,
    // which lists every genre. Add it if the library had none to overflow.
    if (hide.size && !tabsEl.querySelector("#fs-more")) {
      tabsEl.insertAdjacentHTML("beforeend", moreHTML());
      hide = tabsToHide(widths, moreW(), gap, avail, tabIdx);
    }
    for (const i of hide) btns[i].hidden = true;
  }

  // The browse mode a tab lands in. Every "am I on a shelf or a wall?" question
  // asks THIS — two tabs were added that are neither, and a ternary
  // repeated in eight places is how the couch ends up in a phantom mode (the
  // audit-5 bug test_ui_couch was written for).
  function tabMode() {
    const id = TABS[tabIdx].id;
    if (id === "store") return "store";
    if (id === "backlog") return "backlog";      // the pile page, not a filtered wall
    return id === "home" || id.startsWith("genre:") ? "home" : "wall";
  }

  // ---------- tab switch ----------
  function switchTab(i) {
    setMore(false);
    tabIdx = (i + TABS.length) % TABS.length;
    localStorage.setItem("couch.lastTab", TABS[tabIdx].id);   // resume here next time
    renderTabs();
    c.enterTab(tabMode());
  }

  // Bumpers (LB/RB) and Tab cycle the nav ring: real tabs + a trailing "More"
  // stop (when overflow genres exist). Landing on a tab switches content; landing
  // on More just focuses it (A then opens the genre picker).
  function cycleNav(delta) {
    if (c.at("exit")) return;          // the exit prompt owns the input while it is up
    const hasMore = !!tabsEl.querySelector("#fs-more");
    const step = navStep(moreFocus() ? { more: true } : { tab: tabIdx }, delta, TABS.length, hasMore);
    if (step.more) { setMore(true); renderTabs(); c.renderActbar(); blip("move"); }
    else switchTab(step.tab);
  }

  // ---- Everything (View's drawer): the places, as this shell reaches them ----
  // Sections and lines come from the ONE model (couch-nav-derive.js); the data
  // the lines need is loaded by the page (pages/nav.js) into `entry.data`.
  function navSections(entry) {
    const d = entry.data || {};
    return guideSections(destinations({
      games: c.all,
      collections: c.couchColls.map((k) => ({ key: k.key, name: k.name, count: k.games.length })),
      hiddenCount: c.hiddenGames.length,
      tags: d.tags || [], views: c.nav.views || [], wishlist: d.wishlist || [],
      notices: d.notices || 0, update: !!d.update, navPrefs: d.navPrefs || {},
      providerLabel, isMine: isCustomSource,
    }));
  }
  // What `focus` counts over: every place, in the order the drawer paints them.
  const navPlaces = (entry) => navSections(entry).flatMap((s) => s.items);
  // Can Guide show this place? (false → the page says "Finish this on the desktop")
  const placeReachable = (d) => d.id === "achievements" || d.id === "search" || d.kind === "collections"
    || d.kind === "wishlist" || d.kind === "stats"
    || SCREEN_PLACES.has(d.kind) || !!PLACE_TAB[d.id] || (d.kind === "wall" && !!placeFilter(d, c));
  // Take the place: a tab of the ring, or the screen it names. Returns false
  // (and does nothing) when `placeReachable` says no.
  function goPlace(d) {
    if (d.id === "achievements") { c.openAchievements(); return true; }
    if (d.id === "search") { c.openSearch(); return true; }
    if (SCREEN_PLACES.has(d.kind)) { c.openPage({ kind: d.kind }); return true; }
    if (d.kind === "wishlist" || d.kind === "stats") { c.enterTab(d.kind); return true; }
    if (PLACE_TAB[d.id]) { switchTab(TABS.findIndex((t) => t.id === PLACE_TAB[d.id])); return true; }
    if (d.kind === "collections") { c.enterTab("collections"); return true; }
    const f = placeFilter(d, c);
    if (d.kind !== "wall" || !f) return false;
    switchTab(pickTab({ id: "place:" + d.id, label: d.label, source: d.source, filter: f }));
    return true;
  }
  // The preview's art: the first game of the place that has any.
  function placeArt(d) {
    const f = d.id === "home" ? () => true : placeFilter(d, c);
    const g = f && c.all.find((x) => f(x) && (x.background_path || x.cover_path));
    return g ? artOf(g) : null;
  }
  // The drawer. Painted into `#fs-nav-ov`, the layer's own element; the bar's
  // height is read by the CSS (`--fs-bar-h`) so the drawer stops above it.
  function renderNav(_c, entry) {
    let ov = c.view.querySelector("#fs-nav-ov");
    if (!ov) {
      ov = document.createElement("div");
      ov.id = "fs-nav-ov";
      ov.className = "fs-nav-ov";
      c.root.appendChild(ov);
      // a tap beside the drawer (the preview, the dim) is B — by touch
      ov.onclick = (e) => { if (!e.target.closest(".fs-nav-drawer")) c.onBack(); };
    }
    const sections = navSections(entry);
    const places = sections.flatMap((s) => s.items);
    entry.focus = Math.min(entry.focus, Math.max(0, places.length - 1));
    let i = 0;
    const row = (d) => {
      const at = i++;
      const badge = d.badge === true ? `<span class="fs-nav-badge dot"></span>`
        : d.badge ? `<span class="fs-nav-badge">${esc(d.badge)}</span>` : "";
      return `<button class="fs-nav-item${at === entry.focus ? " focus" : ""}" data-i="${at}" data-dest="${esc(d.id)}">
        <span class="fs-nav-ico">${icon(d.icon, { size: 18 })}</span>
        <span class="fs-nav-txt"><span class="fs-nav-name">${esc(d.label)}</span>${
          d.line ? `<span class="fs-nav-line">${esc(d.line)}</span>` : ""}</span>${
          d.count != null ? `<span class="fs-nav-count">${esc(d.count)}</span>` : ""}${badge}</button>`;
    };
    const list = sections.map((s) => `${s.label ? `<h4 class="fs-nav-sec">${esc(s.label)}</h4>` : ""}${
      s.items.map(row).join("")}`).join("");
    const cur = places[entry.focus];
    const art = cur ? placeArt(cur) : null;
    ov.innerHTML = `<div class="fs-nav-drawer">
        <header class="fs-nav-head">${orbitMark({ size: 26 })}<span class="fs-nav-word">orbit</span>
          <h2>Everything</h2></header>
        <div class="fs-nav-list">${list}</div></div>
      <aside class="fs-nav-preview">${art ? `<div class="fs-nav-art" style="background-image:url('${cssUrl(art)}')"></div>` : ""}
        <div class="fs-nav-pv-txt">
          <span class="fs-nav-kicker">${esc(sectionOf(sections, cur)?.label || "Everything")}</span>
          <h3>${esc(cur?.label || "")}</h3>
          ${cur?.line ? `<p>${esc(cur.line)}</p>` : ""}
          ${entry.note ? `<p class="fs-nav-note">${esc(entry.note)}</p>` : ""}
        </div></aside>`;
    ov.hidden = false;
    for (const b of ov.querySelectorAll(".fs-nav-item")) {
      b.addEventListener("click", () => { entry.focus = Number(b.dataset.i); c.onSelect(); });
    }
    ov.querySelector(".fs-nav-item.focus")?.scrollIntoView({ block: "nearest" });
    c.root.focus();
  }
  const sectionOf = (sections, d) => d && sections.find((s) => s.items.includes(d));

  return {
    id: "guide",
    label: "Guide",
    menuStyle: "drawer",     // Start opens Quick access, the right drawer
    pageStyle: "tabs",
    xOnCard: "page",
    viewHint: null,          // View's drawer is not in the hint row: the bar is today's

    mount() {
      // The clock is a SIBLING of the header, not part of it (the TV clock:
      // "couch mode shows the time, always"). It used to live in .fs-nav at
      // z-index 6, and every full-bleed layer here is appended to .fs2 above
      // that — the detail overlay (10), the ☰ list (20), the screenshot
      // lightbox (30) and the attract screensaver (60) each hid it. Still
      // ONE clock element, just on a layer nothing covers.
      c.root.insertAdjacentHTML("beforeend", `
      <header class="fs-nav" data-frame>
        <span class="fs-brand">orbit</span>
        <nav class="fs-tabs" id="fs-tabs"></nav>
        <button class="fs-navbtn" id="fs-search">${icon("search", { size: 17 })} Search
          ${c.glyKbd("y", "gly-y")}</button>
        <button class="fs-navbtn" id="fs-menu">${icon("list", { size: 17 })} Menu</button>
        <span class="fs-batt" id="fs-batt" hidden><span class="bi"><i></i></span><span id="fs-batt-pct"></span></span>
      </header>
      <div class="fs-stage" id="fs-stage" data-frame></div>
      <footer class="fs-actbar" id="fs-actbar" data-frame></footer>
      <span class="fs-clock" id="fs-clock" data-frame></span>`);
      tabsEl = c.root.querySelector("#fs-tabs");
      c.root.querySelector("#fs-search").addEventListener("click", () => c.openSearch());
      c.root.querySelector("#fs-menu").addEventListener("click", () => c.openMenu());
      return { stageEl: c.root.querySelector("#fs-stage"), barEl: c.root.querySelector("#fs-actbar"),
               clockEl: c.root.querySelector("#fs-clock"), battEl: c.root.querySelector("#fs-batt") };
    },
    // Where couch opens: "resume" lands on Home (the engine focuses the game);
    // otherwise the tab the user left, top-left card (incl. an overflow genre).
    // Returns the kind the base screen is.
    start(_c, { resume, dest }) {
      // a layout swap (engine setShell) lands on the destination the old
      // shell was showing, so the stack under it stays true
      const at = dest ? TABS.findIndex((t) => t.id === dest) : -1;
      if (at >= 0) tabIdx = at;
      else if (!resume) {
        const savedTab = localStorage.getItem("couch.lastTab");
        if (savedTab) {
          let idx = TABS.findIndex((t) => t.id === savedTab);
          if (idx < 0 && savedTab.startsWith("genre:")
              && c.allGames.some((g) => gameGenres(g).includes(savedTab.slice(6))))
            idx = genreTabIndex(savedTab.slice(6));       // the one picked-genre slot
          if (idx > 0) tabIdx = idx;
        }
      }
      renderTabs();
      return tabMode();
    },
    fit: fitTabs,
    unmount() {},
    dest: () => TABS[tabIdx],
    dests: () => TABS.map((t) => t.id),
    go(destId) {
      const i = TABS.findIndex((t) => t.id === destId);
      // A place the drawer lists (Wishlist, Stats, …) opens as the drawer opens it.
      const place = i < 0 && !destId.startsWith("genre:") ? navPlaces({}).find((d) => d.id === destId) : null;
      if (place && goPlace(place)) return;
      switchTab(i >= 0 ? i : destId.startsWith("genre:") ? genreTabIndex(destId.slice(6)) : 0);
    },
    moreGenres: browseableGenres,
    bumpers(entry) {
      if (SHELF_KINDS.has(entry.kind)) return "page";   // a shelf page's own tabs
      return "shell";
    },
    tab: cycleNav,
    view() { c.openNav(); },     // View: Everything (the left drawer)
    edge() {},
    navPlaces,
    placeReachable,
    goPlace: (d) => goPlace(d),
    renderNav,
    // the shell's own focus (the More stop) — what A, B and the hints mean there
    zoneFocused: moreFocus,
    paint: paintRing,      // every screen change (engine renderActbar) repaints the ring
    leaveZone() { if (moreFocus()) { setMore(false); renderTabs(); } },
    zoneSelect() { c.openGenrePicker(); },
    zoneBack() { setMore(false); renderTabs(); c.renderActbar(); blip("back"); },
    zoneHints: (h, GLY) => h("select", GLY.select, "Browse genres") + h("tabs", GLY.tabs, "Tabs")
      + h("back", GLY.back, "Back"),
  };
}
