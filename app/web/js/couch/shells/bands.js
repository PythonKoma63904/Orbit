// Bands — the concept the user approved
// A group bar along the top (Play · Library ·
// Store · You · System, LB/RB walks them, each badged when something in it is
// new), a page row under it (Up from the top of a page reaches it, Left/Right
// switch the page live, Down comes back), the map of every page under View
// (the `nav` layer: A jumps straight to a page), and the clock and the pad's
// battery top right.
//
// A shell owns WHERE the way around lives and nothing else: no page logic, no
// API calls (a shell imports no api.js). Every destination comes from the ONE
// model, couch-nav-derive.js `destinations()`; this shell only keeps the ones
// it has a page for (`openable`), so the bar never offers a screen that would
// land on Home. Its own focus is the page row, kept on the stack's BASE entry
// (`zone`), never in a flag beside the stack.
import { icon } from "../../icons.js";
import { orbitMark } from "../../orbit-mark.js";
import { esc } from "../../text.js";
import { destinations, bandGroups, GROUPS, SCREEN_PLACES } from "../../couch-nav-derive.js";
import { wallSpec } from "../../couch-library-derive.js";
import { isCustomSource, providerLabel } from "../../labels.js";
import { blip, wallCtx } from "../parts.js";

const LAST_KEY = "couch.bandsDest";
const GROUP_ICON = { play: "play", library: "library", store: "tag", you: "trophy", system: "monitor" };
// Search is Y's screen, not a place on the bar.
const NOT_A_PLACE = new Set(["search"]);

export function makeBands(c) {
  let cur = "home";            // the destination the base screen shows
  let curGroup = "play";       // the group the bar and the page row are on
  let groupsEl = null, pagesEl = null, navEl = null;
  // the wishlist the map's Wishlist line counts: the map's own nav entry loads
  // it (pages/nav.js loadNavData, the same read Guide's Everything makes)
  let wishlist = [];

  const base = () => c.stack.base();
  const zoneOn = () => base().zone === "bar";
  // The shell's own focus only while the base screen is what is painted: a
  // layer (the map, an overlay) or a sub-screen takes the buttons.
  const zoneFocused = () => c.stack.kinds().length === 1 && zoneOn();

  // Every destination Bands can open right now: the derive's one list, cut
  // down to the ones with a page that answers for them.
  function openable() {
    return destinations({ games: c.all, collections: couchCollections(), views: c.nav.views,
                          hiddenCount: c.hiddenGames.length, tags: c.nav.tags, wishlist,
                          navPrefs: c.nav.navPrefs, isMine: isCustomSource, providerLabel })
      .filter((d) => !NOT_A_PLACE.has(d.id) && (
        d.kind === "home" || d.kind === "store"
        || (d.kind === "wall" ? wallSpec(d.source, wallCtx(c)) != null : c.hasPage(d.kind))));
  }
  function couchCollections() { return c.couchColls.map((k) => ({ key: k.key, name: k.name, count: k.games.length })); }
  const inGroup = (gid, list = openable()) => list.filter((d) => d.group === gid);
  const columns = () => { const list = openable(); return GROUPS.map((g) => inGroup(g.id, list)); };
  const find = (id) => openable().find((d) => d.id === id);
  function current() {
    const list = openable();
    return list.find((d) => d.id === cur) || list[0] || { id: "home", kind: "home", label: "Home", group: "play" };
  }

  function paint() {
    const list = openable();
    // a screen that is a place of its own (Settings) lights its own page and group
    const top = c.stack.stageTop();
    const own = SCREEN_PLACES.has(top.kind) ? list.find((d) => d.kind === top.kind) : null;
    const grp = own ? own.group : curGroup;
    groupsEl.innerHTML = c.glyKbd("tabs") + bandGroups(list).map((g) => {
      const badge = typeof g.badge === "number" ? `<b class="fsb-badge">${g.badge}</b>`
        : g.badge ? `<b class="fsb-badge dot"></b>` : "";
      return `<button class="fsb-group${g.id === grp ? " on" : ""}" data-g="${g.id}"`
        + `${g.items.length ? "" : " disabled"}>${icon(GROUP_ICON[g.id], { size: 18 })}`
        + `<span>${esc(g.label)}</span>${badge}</button>`;
    }).join("");
    const cu = own ?? current();
    const focus = zoneFocused();
    // A page with tabs of its own (a game: Overview · Your time · …) takes the row.
    const tabs = c.pageTabs();
    if (tabs.length) {
      const on = c.stack.stageTop().tab || tabs[0].id;
      pagesEl.innerHTML = tabs.map((t) =>
        `<button class="fsb-page${t.id === on ? " on" : ""}${focus && t.id === on ? " focus" : ""}" data-tab="${esc(t.id)}">${esc(t.label)}</button>`).join("");
      return;
    }
    pagesEl.innerHTML = inGroup(grp, list).map((d) =>
      `<button class="fsb-page${d.id === cu.id ? " on" : ""}${focus && d.id === cu.id ? " focus" : ""}"`
      + ` data-id="${esc(d.id)}">${esc(d.label)}</button>`).join("")
      + (cu.line ? `<span class="fsb-line">${esc(cu.line)}</span>` : "");
  }

  // Put the page row's focus on or off: it is the base entry's `zone`.
  function setZone(on) {
    base().zone = on ? "bar" : null;
    paint();
    c.renderActbar();
  }

  // A destination's own screen replaces the stage (enterTab also takes the
  // map down, through hideLayers).
  function go(id) {
    const d = find(id);
    if (!d) return;
    cur = d.id;
    curGroup = d.group;
    localStorage.setItem(LAST_KEY, d.id);
    c.enterTab(d.kind);
    paint();
  }
  function selectGroup(gid) {
    const first = inGroup(gid)[0];
    if (first) go(first.id);
    else { curGroup = gid; paint(); }
  }

  // ---- the map (View): the `nav` layer -------------------------------------
  function paintMap(e) {
    if (e.data) wishlist = e.data.wishlist;
    const cols = columns();
    e.col = Math.max(0, Math.min(e.col ?? 0, cols.length - 1));
    e.row = Math.max(0, Math.min(e.row ?? 0, cols[e.col].length - 1));
    navEl.hidden = false;
    // every paint rebuilds the columns: keep each one's scroll across it
    const kept = [...navEl.querySelectorAll(".fsb-col")].map((el) => el.scrollTop);
    navEl.innerHTML = `
      <div class="fsb-map-head">${icon("map", { size: 22 })}
        <h2>Everywhere in orbit</h2>
        <p>The five groups along the top, and every page under each. A takes you straight there.</p></div>
      <div class="fsb-map-cols">${GROUPS.map((g, gi) => `
        <section class="fsb-col"><h3>${icon(GROUP_ICON[g.id], { size: 18 })}<span>${esc(g.label)}</span></h3>
          ${cols[gi].map((d, ri) => `<button class="fsb-item${gi === e.col && ri === e.row ? " focus" : ""}"`
            + ` data-id="${esc(d.id)}" data-kind="${esc(d.kind)}" data-col="${gi}" data-row="${ri}">`
            + `<span>${esc(d.label)}</span>${d.line ? `<em>${esc(d.line)}</em>` : ""}</button>`).join("")}
        </section>`).join("")}</div>`;
    // keep the focused place in its column, with the ring's room; by hand, since
    // scrollIntoView would scroll .fs2 too (the bar went off the top that way)
    navEl.querySelectorAll(".fsb-col").forEach((el, i) => { el.scrollTop = kept[i] || 0; });
    const hit = navEl.querySelector(".fsb-item.focus"), col = hit?.closest(".fsb-col");
    if (hit && col) {
      const top = hit.getBoundingClientRect().top - col.getBoundingClientRect().top + col.scrollTop;
      const bottom = top + hit.offsetHeight, pad = 4;
      if (top - pad < col.scrollTop) col.scrollTop = Math.max(0, top - pad);
      else if (bottom + pad > col.scrollTop + col.clientHeight) col.scrollTop = bottom + pad - col.clientHeight;
    }
  }
  function openMap() {
    const gi = GROUPS.findIndex((g) => g.id === curGroup);
    const row = Math.max(0, inGroup(curGroup).findIndex((d) => d.id === cur));
    c.stack.push({ kind: "nav", layer: true, col: Math.max(0, gi), row, data: null });
    paintMap(c.stack.top());
    c.renderActbar();
    c.loadNavData(c.stack.top());      // repaints the map when the counts arrive
  }
  function hideMap() { if (navEl) navEl.hidden = true; }
  function closeMap() {
    c.popStage();
    hideMap();
    c.renderActbar();
  }

  // View: opens the map, or closes it when it is already open.
  function toggleMap() {
    if (c.stack.top().kind === "nav") closeMap();
    else openMap();
  }

  const navPage = {
    kind: "nav",
    features: [],
    render(_c, entry) { paintMap(entry); },
    onDir(_c, dir) {
      const e = c.stack.top();
      const cols = columns();
      let col = e.col ?? 0, row = e.row ?? 0;
      if (dir === "left" || dir === "right") {
        // skip a group with no page in it: there is nothing to land on
        const step = dir === "left" ? -1 : 1;
        let k = col + step;
        while (k >= 0 && k < cols.length && !cols[k].length) k += step;
        if (k >= 0 && k < cols.length) col = k;
      } else if (dir === "up") row -= 1;
      else if (dir === "down") row += 1;
      e.col = col;
      e.row = Math.max(0, Math.min(row, cols[col].length - 1));
      paintMap(e);
      return true;
    },
    onSelect() {
      const e = c.stack.top();
      const item = columns()[e.col]?.[e.row];
      if (item) c.go(item.id);            // one press: the map goes with the stack
    },
    onBack() { closeMap(); return true; },
    hints: (_c, _e, h, GLY) => h("select", GLY.select, "Go there") + h("back", GLY.back, "Close the map"),
  };

  return {
    id: "bands",
    label: "Bands",
    menuStyle: "card",
    pageStyle: "tabs",
    xOnCard: "page",
    viewHint: "Map",

    mount() {
      c.root.insertAdjacentHTML("beforeend", `
      <header class="fsb-bar" id="fsb-bar">
        <span class="fs-brand fsb-brand">${orbitMark({ size: 26 })}<span>orbit</span></span>
        <div class="fsb-groups" id="fsb-groups"></div>
        <button class="fs-navbtn" id="fsb-search" aria-label="Search">${icon("search", { size: 17 })}</button>
        <button class="fs-navbtn" id="fsb-map" aria-label="Map">${icon("map", { size: 17 })}</button>
        <button class="fs-navbtn" id="fsb-menu" aria-label="Menu">${icon("list", { size: 17 })}</button>
        <span class="fs-batt" id="fs-batt" hidden><span class="bi"><i></i></span><span id="fs-batt-pct"></span></span>
      </header>
      <div class="fsb-pages" id="fsb-pages"></div>
      <div class="fs-stage" id="fs-stage"></div>
      <footer class="fs-actbar" id="fs-actbar"></footer>
      <span class="fs-clock" id="fs-clock"></span>
      <div class="fsb-nav" id="fsb-nav" hidden></div>`);
      groupsEl = c.root.querySelector("#fsb-groups");
      pagesEl = c.root.querySelector("#fsb-pages");
      navEl = c.root.querySelector("#fsb-nav");
      // Bound once, here, for this mount: every paint rebuilds the buttons, not the listeners.
      groupsEl.addEventListener("click", (e) => {
        const b = e.target.closest("[data-g]");
        if (b && !b.disabled) selectGroup(b.dataset.g);
      });
      pagesEl.addEventListener("click", (e) => {
        const t = e.target.closest("[data-tab]");
        if (t) { c.pickTab(t.dataset.tab); paint(); return; }
        const b = e.target.closest("[data-id]");
        if (b) go(b.dataset.id);
      });
      navEl.addEventListener("click", (e) => {
        const b = e.target.closest("[data-id]");
        if (b) c.go(b.dataset.id);
      });
      c.root.querySelector("#fsb-search").addEventListener("click", () => c.openSearch());
      c.root.querySelector("#fsb-map").addEventListener("click", toggleMap);
      c.root.querySelector("#fsb-menu").addEventListener("click", () => c.openMenu());
      return { stageEl: c.root.querySelector("#fs-stage"), barEl: c.root.querySelector("#fs-actbar"),
               clockEl: c.root.querySelector("#fs-clock"), battEl: c.root.querySelector("#fs-batt") };
    },
    // Where couch opens: "resume" lands on Home (the engine focuses the game);
    // otherwise the destination the user left. Returns the kind the base screen is.
    start(_c, { resume }) {
      const d = resume ? null : find(localStorage.getItem(LAST_KEY));
      cur = d ? d.id : "home";
      curGroup = d ? d.group : "play";
      paint();
      return current().kind;
    },
    paint,
    fit: paint,
    unmount() {},
    pages: () => [navPage],
    hideLayers: hideMap,
    dest: () => {
      const d = current();
      const spec = d.kind === "wall" ? wallSpec(d.source, wallCtx(c)) : null;
      return { id: d.id, label: d.label, source: d.source, filter: spec?.filter };
    },
    dests: () => openable().map((d) => d.id),
    go(destId) { go(destId); },
    // LB/RB: the next group that has a page in it (an empty one is skipped).
    bumpers(entry) {
      if (entry.layer) return "none";
      if (entry.kind === "detail") return "page";
      return "shell";
    },
    tab(delta) {
      const ids = GROUPS.map((g) => g.id).filter((gid) => inGroup(gid).length);
      if (!ids.length) return;
      const n = ids.length, i = ids.indexOf(curGroup);
      const from = i < 0 ? (delta > 0 ? -1 : n) : i;
      selectGroup(ids[(from + delta + n) % n]);
    },
    view: toggleMap,
    // Up from the top of a page takes the page row.
    edge(dir) { if (dir === "up") setZone(true); },
    renderNav: (_c, entry) => paintMap(entry),
    zoneFocused,
    // Left/Right switch the page live (the row is the base's, so the switch
    // re-takes the focus on the new base); Down gives it back.
    zoneDir(dir) {
      if (!zoneFocused()) return false;
      const tabs = c.pageTabs();
      if (tabs.length && (dir === "left" || dir === "right")) {
        // a game page's tabs: the row switches the tab, not the destination
        const e = c.stack.stageTop();
        const at = Math.max(0, tabs.findIndex((t) => t.id === e.tab));
        c.pickTab(tabs[(at + (dir === "left" ? -1 : 1) + tabs.length) % tabs.length].id);
        paint();
        return true;
      }
      if (dir === "left" || dir === "right") {
        const row = inGroup(curGroup);
        const at = row.findIndex((d) => d.id === cur);
        const next = row[at + (dir === "left" ? -1 : 1)];
        if (next) { go(next.id); setZone(true); }
      } else if (dir === "down") setZone(false);
      return true;
    },
    leaveZone() { if (zoneOn()) setZone(false); },
    zoneSelect() { setZone(false); },
    zoneBack() { setZone(false); blip("back"); },
    zoneHints: (h, GLY) => h("back", GLY.back, "Back to the content") + h(null, "↔", "Pages"),
    // X on a game page: its Manage tab. The game
    // page's tab row is not built yet; until it reads `entry.tab`, this is a no-op.
    xOnDetail() { c.stack.top().tab = "manage"; c.renderStage(); c.renderActbar(); },
  };
}
