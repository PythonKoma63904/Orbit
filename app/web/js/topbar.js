// The top bar (topbar-nav): one slim bar across the top of the window holds
// every place the rail holds, when Settings → Appearance → Navigation says
// "Top bar". The rail is not copied: nav.js paints the bar from the SAME model
// it paints the rail from (its places, its groups and their handlers), so a
// place has one label, one count and one click in both.
//
// Inline: Home, Store, Library ▾, Backlog, Wishlist, Stats. Collections, My
// folders, Tags and Saved views are dropdowns. A place the width cannot hold
// folds into More ▾ — measured here, and More lists every place it took, so
// nothing vanishes silently.
//
// Dropdowns are orbit's menu family (`.ctx-menu`, on the --z-popup rung): ONE
// singleton, built when it opens (so it never shows a stale list), opened by a
// click or Enter/Space, moved with the arrow keys, left with Escape or Tab.
// Document listeners bind once, in mountTopBar().
import { icon } from "./icons.js";
import { esc } from "./text.js";
import { orbitMark } from "./orbit-mark.js";

const $ = (id) => document.getElementById(id);

// The frame kinds that live under Library ▾ ("Your shelves").
const SHELVES = ["all", "favorite", "installed", "backlog", "finished"];

let overflow = [];        // place ids the width folded into More ▾
const byId = new Map();   // place id -> its definition (More builds its rows from it)
let menu = null;          // { trigger, el } — the one open dropdown
let mounted = false;

/** "topbar" or "sidebar" — what the page is showing now (applyNavStyle sets it). */
export function navStyle() {
  return document.documentElement.getAttribute("data-nav") === "topbar" ? "topbar" : "sidebar";
}

/**
 * Put the bell and the version pill where the chosen navigation keeps them:
 * the rail's own (sidebar, sidebar footer) or the bar's tools. Both are created
 * once and only MOVED, so their listeners and state survive a switch.
 */
export function placeChrome() {
  const top = navStyle() === "topbar";
  const bell = $("bell"), pill = $("version-pill");
  const bellHost = $(top ? "navbar-tools" : "sidebar");
  const pillHost = $(top ? "navbar-tools" : "sidebar-footer");
  if (bell && bellHost && bell.parentElement !== bellHost) {
    // before the bar's Settings link, where the bell sits in the mock-up
    (top ? bellHost.insertBefore(bell, $("navbar-bell-slot")) : bellHost.append(bell));
  }
  if (pill && pillHost && pill.parentElement !== pillHost) pillHost.append(pill);
}

/** Show the chosen navigation: the bar or the rail. Safe before anything paints. */
export function applyNavStyle(style) {
  const top = style === "topbar";
  document.documentElement.setAttribute("data-nav", top ? "topbar" : "sidebar");
  const bar = $("navbar");
  if (bar) bar.hidden = !top;
  closeMenu();
  placeChrome();
  if (top) fit();
}

// --- the places, from the model nav.js paints ------------------------------

// A place with a plain click, drawn inline or as one row of a dropdown.
function hashPlace(kind, label, hash) {
  return { kind, label, active: location.hash.startsWith(hash), count: null,
    lead: "", onclick: () => { location.hash = hash; } };
}

/** The bar's places, in order, from one paint's model (`m`). */
function barPlaces(m) {
  const g = m.groups, np = m.navPrefs, out = [];
  const frame = (k) => m.frame.find((p) => p.kind === k);
  if (frame("home")) out.push({ id: "home", label: "Home", place: frame("home") });
  if (frame("store")) out.push({ id: "store", label: "Store", place: frame("store") });
  out.push({ id: "library", label: "Library", sections: () => [
    { head: "Your shelves", places: m.frame.filter((p) => SHELVES.includes(p.kind))
        .concat(g.hidden?.places ?? []) },
    { head: "Launchers", places: g.launchers.places },
  ] });
  if (frame("backlog")) out.push({ id: "backlog", label: "Backlog", place: frame("backlog") });
  if (np.wishlist !== false) out.push({ id: "wishlist", label: "Wishlist",
    place: hashPlace("wishlist", "Wishlist", "#/wishlist") });
  if (np.stats !== false) out.push({ id: "stats", label: "Stats",
    place: hashPlace("stats", "Stats", "#/stats") });
  if (g.collections) out.push({ id: "collections", label: "Collections",
    sections: () => [{ head: "Pinned", places: m.pinned },
                     { head: "Collections", places: g.collections.all }],
    add: { label: "New collection", icon: "plus", run: g.collections.onAdd } });
  if (g.folders) out.push({ id: "folders", label: "My folders",
    sections: () => [{ head: null, places: g.folders.places }],
    add: { label: "Add a folder", icon: "folder", run: g.folders.onAdd } });
  // Tags and Saved views are empty-hidden, as the rail hides an empty group
  if (g.tags?.places.length) out.push({ id: "tags", label: "Tags",
    sections: () => [{ head: null, places: g.tags.places }] });
  if (g.saved_views?.places.length) out.push({ id: "views", label: "Saved views",
    sections: () => [{ head: null, places: g.saved_views.places }] });
  return out;
}

// The rows a dropdown shows, as tokens — one builder for the dropdowns AND the
// More menu, so a place reads the same wherever it is listed.
function tokensFor(d) {
  if (d.place) return [{ t: "row", p: d.place }];
  const out = [];
  for (const s of d.sections()) {
    if (!s.places.length) continue;
    if (out.length) out.push({ t: "sep" });
    if (s.head) out.push({ t: "head", text: s.head });
    for (const p of s.places) out.push({ t: "row", p });
  }
  if (d.add) {
    if (out.length) out.push({ t: "sep" });
    out.push({ t: "action", ...d.add });
  }
  return out;
}

// More ▾: every place the width folded, each under its own name. A dropdown is
// named once (its own heading), not twice — a section that repeats the name is
// dropped — and a dropdown with nothing in it has no heading to show.
function moreTokens() {
  const out = [];
  for (const id of overflow) {
    const d = byId.get(id);
    if (!d) continue;
    if (d.place) {
      if (out.length) out.push({ t: "sep" });
      out.push({ t: "row", p: d.place });
      continue;
    }
    const rows = tokensFor(d).filter((k) => !(k.t === "head" && k.text === d.label));
    if (!rows.length) continue;
    if (out.length) out.push({ t: "sep" });
    out.push({ t: "head", text: d.label }, ...rows);
  }
  return out;
}

function tokenNodes(tokens) {
  return tokens.map((k) => {
    if (k.t === "sep") {
      const s = document.createElement("div");
      s.className = "ctx-sep";
      return s;
    }
    if (k.t === "head") {
      const h = document.createElement("div");
      h.className = "ctx-sub";
      h.textContent = k.text;
      return h;
    }
    const b = document.createElement("button");
    b.type = "button";
    b.setAttribute("role", "menuitem");
    if (k.t === "action") {
      b.innerHTML = `${icon(k.icon, { size: 15 })}<span>${esc(k.label)}</span>`;
      b.addEventListener("click", () => { closeMenu(); k.run(); });
    } else {
      const p = k.p;
      b.className = "nb-row" + (p.active ? " active" : "");
      b.innerHTML = `${p.lead ?? ""}<span class="nb-row-label">${esc(p.label)}</span>`
        + (p.count != null ? `<span class="nb-count">${p.count}</span>` : "");
      b.addEventListener("click", () => { closeMenu(); p.onclick(); });
    }
    return b;
  });
}

// --- the one dropdown -------------------------------------------------------

function placeMenu(el, trigger) {
  const r = trigger.getBoundingClientRect();
  const left = Math.max(8, Math.min(r.left, window.innerWidth - el.offsetWidth - 8));
  el.style.left = `${Math.round(left)}px`;
  el.style.top = `${Math.round(r.bottom + 6)}px`;
  el.style.maxHeight = `${Math.max(160, Math.round(window.innerHeight - r.bottom - 14))}px`;
}

function openMenu(trigger, tokens) {
  closeMenu();
  const el = document.createElement("div");
  el.className = "ctx-menu nb-menu";
  el.setAttribute("role", "menu");
  el.append(...tokenNodes(tokens));
  document.body.append(el);
  menu = { trigger, el };
  trigger.setAttribute("aria-expanded", "true");
  placeMenu(el, trigger);
  el.querySelector("button")?.focus();
}

/** Close the open dropdown, if any. Its trigger keeps its focus or its place. */
export function closeMenu() {
  if (!menu) return;
  menu.el.remove();
  menu.trigger.setAttribute("aria-expanded", "false");
  menu = null;
}

function toggleMenu(trigger, def) {
  if (menu && menu.trigger === trigger) { closeMenu(); return; }
  openMenu(trigger, tokensFor(def));
}

// --- measuring: what the width cannot hold folds into More ------------------

/**
 * Show the places the width holds; fold the rest, last first, into More.
 * Measured on the real layout (scrollWidth vs clientWidth of the row), so it
 * is right at any width and any font scale. Does nothing while the rail is on
 * screen — the bar is hidden, its widths are zero, and switching fits it.
 */
export function fit() {
  const row = $("navbar-places"), more = $("navbar-more");
  if (!row || !more || navStyle() !== "topbar") return;
  const items = [...row.children];
  for (const el of items) el.hidden = false;
  more.hidden = true;
  overflow = [];
  const fits = () => row.scrollWidth <= row.clientWidth + 1;
  if (!fits()) {
    more.hidden = false;
    let n = items.length;
    while (n > 0 && !fits()) items[--n].hidden = true;
    overflow = items.slice(n).map((el) => el.dataset.place);
  }
  more.setAttribute("aria-expanded", menu && menu.trigger === more ? "true" : "false");
  // a dropdown open over a list that just changed is closed, not left stale
  if (menu && menu.trigger !== more && menu.trigger.hidden) closeMenu();
}

function placeButton(d) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "nb-place";
  b.dataset.place = d.id;
  const active = d.place ? d.place.active
    : d.sections().some((s) => s.places.some((p) => p.active));
  b.classList.toggle("active", !!active);
  b.innerHTML = esc(d.label)
    + (d.sections ? `<span class="nb-caret">${icon("chevronDown", { size: 13 })}</span>` : "");
  if (d.sections) {
    b.setAttribute("aria-haspopup", "menu");
    b.setAttribute("aria-expanded", "false");
    b.addEventListener("click", () => toggleMenu(b, d));
    b.addEventListener("keydown", (ev) => {
      if (ev.key !== "ArrowDown") return;
      ev.preventDefault();
      if (!menu || menu.trigger !== b) openMenu(b, tokensFor(d));
    });
  } else {
    b.addEventListener("click", () => { closeMenu(); d.place.onclick(); });
  }
  return b;
}

/** Paint the bar from one nav.js paint. Cheap, and done even while the rail is
 *  on screen, so switching to the bar shows the same places at once. */
export function paintTopBar(m) {
  mountTopBar();
  const row = $("navbar-places");
  if (!row) return;
  byId.clear();
  const defs = barPlaces(m);
  for (const d of defs) byId.set(d.id, d);
  row.replaceChildren(...defs.map(placeButton));
  // the SAME number as the frame's All games row (nav.js counts the merged
  // pool there): one count, read from the one place it is derived
  const n = m.frame.find((p) => p.kind === "all")?.count ?? 0;
  const ph = document.querySelector("#navbar-search .nb-search-ph");
  if (ph) ph.textContent = `Search your ${n} ${n === 1 ? "game" : "games"}`;
  fit();
}

// --- mounted once: the bar's own controls and its document listeners --------

function mountTopBar() {
  if (mounted) return;
  mounted = true;
  const logo = $("navbar-logo");
  if (logo) logo.innerHTML = orbitMark({ id: "navbar-logo-mark", cls: "nb-mark" });
  $("navbar-add")?.addEventListener("click", () => $("add-game")?.click());
  $("navbar-search")?.addEventListener("click", () =>
    import("./command-palette.js").then((mod) => mod.openPalette()));
  const more = $("navbar-more");
  more?.addEventListener("click", () => {
    if (menu && menu.trigger === more) closeMenu();
    else openMenu(more, moreTokens());
  });
  document.addEventListener("pointerdown", (ev) => {
    if (menu && !menu.el.contains(ev.target) && !menu.trigger.contains(ev.target)) closeMenu();
  });
  document.addEventListener("keydown", (ev) => {
    if (!menu) return;
    const items = [...menu.el.querySelectorAll("button")];
    const at = items.indexOf(document.activeElement);
    if (ev.key === "Escape") {
      ev.preventDefault();
      const back = menu.trigger;
      closeMenu();
      back.focus();
    } else if (ev.key === "Tab") {
      closeMenu();
    } else if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
      ev.preventDefault();
      const step = ev.key === "ArrowDown" ? 1 : -1;
      const next = items[(at + step + items.length) % items.length];
      next?.focus();
    }
  });
  // Wishlist and Stats are plain links, so their highlight is the page's hash,
  // read again on every change rather than at the last paint.
  addEventListener("hashchange", () => {
    closeMenu();
    for (const [id, hash] of [["wishlist", "#/wishlist"], ["stats", "#/stats"]]) {
      $("navbar-places")?.querySelector(`[data-place="${id}"]`)
        ?.classList.toggle("active", location.hash.startsWith(hash));
    }
  });
  // The bar's own box is not the only thing that changes the room: the tools
  // grow and shrink with their own content (the search collapses at the narrow
  // end, the bell badge, the version pill), and the places row is sized by what
  // is left. Watch all three, so the fold is always measured on the layout as it is.
  if ("ResizeObserver" in window) {
    const ro = new ResizeObserver(() => fit());
    for (const id of ["navbar", "navbar-places", "navbar-tools"]) {
      if ($(id)) ro.observe($(id));
    }
  }
}
