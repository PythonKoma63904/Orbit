import { appAlert, appConfirm, appPrompt, appChoice } from "../dialogs.js";
import { bulkGames, createTag, createView, getActive,
         getGames, getSettings, getTags, getViews, installGame, launchGame,
         metadataStatus, saveDisplay as saveDisplaySettings, scanProviders,
         scanFolders } from "../api.js";
import { beginTask, endTask } from "../taskbar.js";
import { offerUndo as offerUndoBar } from "../undo-bar.js";
import { renderSidebarNav } from "../nav.js";
import { providerLabel, isCustomSource } from "../labels.js";
import { reviewFolderCandidates } from "../folder-review.js";
import { icon } from "../icons.js";
import { sourceBadge } from "../brands.js";
import { controllerBadge } from "../controller.js";
import { hltbChip } from "../card-actions.js";
import { attachHoverCard, hoverCardHTML } from "../hover-card.js";
import { artSrc, mediaUrl, WIDTHS, focusStyle, focusFor } from "../game-art.js";
import { applyFilters, emptyModel, activeChips, removeChip, matchModel,
         facetCounts, serializeView } from "../filters.js";
// what "finished" means, stated once, in the module that already owned it —
// and the ONE merge of a game owned on several stores (Home and the Backlog
// read it too)
import { FINISHED_STATUSES, mergeCopies } from "../backlog-derive.js";
import { searchGames } from "../search.js";
import { gamesFor, smartLabel, smartDescribe } from "../smart-collections.js";
import { showContextMenu, patchCopies, copyIds } from "../context-menu.js";
import { openWhatToPlay } from "../whattoplay.js";
import { esc, formatPlaytime, formatDate, firstSentence } from "../text.js";
import { motionReduced } from "../theme.js";
import { isAsleep, onSleepChange } from "../idle.js";
import { coverFallback } from "../cover-fallback.js";
import { effectiveSecs, lastPlayedMax } from "../game-signals.js";
import { SORTS, titleKey } from "../library-sort.js";
import { PLAYER_CHIPS } from "../players-derive.js";
import { mountShelf } from "../shelf/engine.js";
import shelfGlide from "../shelf/styles/glide.js";
import shelfOrbit from "../shelf/styles/orbit.js";
import shelfSpines from "../shelf/styles/spines.js";
import { shelfStyleOf, libraryViewOf } from "../shelf-derive.js";
import { GROUP_BYS, GROUP_LABELS, groupTiles, LETTERS, letterOf, runStarts,
         nextRun } from "../wall-groups-derive.js";

let games = [];
let libGameArt = {};   // per-surface art choices, for the banner
let hiddenGames = [];
let filter = { kind: "all" };          // SECTION: all | installed | provider | tag | backlog | finished | favorite | smart | hidden
let installedTab = "all";              // P7: FACET (all | installed | not_installed) composed on top of the section
let search = "";
let sort = "title";
let sortInit = false;                   // seed from default_sort on first open
let sortDir = 1;
// Group the wall: none | year | store | installed. "none" is the
// wall that was the default, painted exactly as before; the others put the same tiles,
// in the same sort, under sticky headings (wall-groups-derive.js).
let groupBy = "none";
let viewMode = "grid";                 // grid | list | shelf
// The Shelf: the wall's own list, drawn by the one engine.
// Each name is a predicate so no `viewMode === "list"` test falls through to
// the cover wall by accident. The engine mount lives only while the Shelf is
// on screen; its focused game is remembered across a View switch.
const isShelf = () => viewMode === "shelf";
const isCardsMode = () => viewMode === "grid";
const SHELF_STYLE_BY_ID = { glide: shelfGlide, orbit: shelfOrbit, spines: shelfSpines };
let shelfMount = null;                 // the live engine handle, or null
let shelfMountStyle = null;            // the style id it was mounted with
let shelfStyleSetting = "glide";       // display.shelf_style, read when the Library opens
let shelfKey = "";                     // the list it last drew (repaint only on change)
let shelfFocusId = null;               // the focused game, kept across a switch
let viewTouched = false;               // user clicked the toggle this session
let mergeDuplicates = true;            // collapse same game across platforms
// Are logo captions actually being PAINTED right now? That is
// `logo_titles AND show_titles`, not `logo_titles` alone: with titles off there
// is no caption lane at all, and building a `display: none` <img> per card
// would still fetch and decode ~300 logos for something nobody can see — the
// exact shape of the 114 MB Home was pulling before v3.30.0.
// Module state beside mergeDuplicates because poster() is module-level and
// `display` is local to renderLibrary().
let logoTitles = false;
const showsLogos = (d) => !!(d.logo_titles && d.show_titles);
let filterModel = emptyModel();        // structured multi-facet filter (panel)
let allTags = [];                      // tags cache for the panel + chip labels
let selecting = false;                 // multi-select (bulk edit) mode
let picked = new Set();                // selected game ids
let activeIds = new Set();
// The unlock count on a cover. `{game_id: {unlocked, total}}` from
// /api/achievements/summary — local cache only, no network on the server side
// either, so this costs nothing offline. Empty until it lands, and the chip
// renders nothing for a game orbit has no list for.
let container = null;
let pollTimer = null;
let visBound = false;                   // the app-wide listeners are bound (bindOnce)
let navQuiet = false;                   // skip the sidebar rebuild (typing)

// The sort orders live in library-sort.js (couch's wall sorts by the same ones).

// The wall shows GAMES. With "merge the same game owned on several stores" on
// (the default) that is one tile per game, built by backlog-derive's
// mergeCopies — the same merge Home and the Backlog use (V18; this file used
// to carry its own with different rules). Memoised per list: `refresh()`
// replaces the arrays, and a local write throws the memo away (`writeTile`).
let tileMemo = new WeakMap();
function tilesOf(list) {
  if (!mergeDuplicates) return list;
  let tiles = tileMemo.get(list);
  if (!tiles) { tiles = mergeCopies(list); tileMemo.set(list, tiles); }
  return tiles;
}

// The topbar's Installed / Not installed tab and the filter panel's Installed
// group are ONE setting (V5), and this is it in the filter model's terms. They
// were two, AND-ed, with the tab quietly winning on the wall while the chips,
// the badge and every count in the panel still followed the panel — "Not
// installed" ticked under the Installed tab zeroed every Source count.
// `filterModel.installed` is therefore always null here (adoptModel), and
// everything that SAYS what is on — the chips, the Filter badge, the counts —
// reads the tab through `activeFacets()` / `wallModel()`.
const tabInstalled = () => (installedTab === "installed" ? true
  : installedTab === "not_installed" ? false : null);

// Every facet that is on, the installed tab included — one chip each.
function activeFacets() {
  return activeChips({ ...filterModel, installed: tabInstalled() }, chipLabel);
}

// A model arriving from outside (a saved view, the Stats genre strip) may carry
// the installed facet; it becomes the tab.
function adoptModel(model) {
  const m = { ...emptyModel(), ...model };
  installedTab = m.installed === true ? "installed"
    : m.installed === false ? "not_installed" : "all";
  filterModel = { ...m, installed: null };
}

/** Home calls this before navigating to #/library so the grid lands on the
 *  right filter. Cleared (back to "all") only by the user clicking nav. */
export function presetFilter(next) {
  filter = next;
  installedTab = "all";   // a new section starts showing all of it (P7)
}

/** Set the structured facet panel before navigating to #/library — e.g. the
 *  Stats genre strip jumps to "all games in this genre". Resets the section to
 *  "all" so the facet isn't narrowed by a leftover provider/tag section. */
export function presetFilterModel(model) {
  filter = { kind: "all" };
  adoptModel(model);
}

// The games the SECTION covers, before the installed tab, the free text or the
// filter panel gets a say.
//
// This block used to be written out twice — identically, in scope() and in
// visible() — so a new section had to be added in two places to work at all
// and in one place to be subtly wrong. It is one function now, which is also
// how `finished` below could be a single line.
//
// It MERGES FIRST and filters the merged tiles (V7). It used to filter the raw
// rows and merge whatever survived, so a game installed on Steam and not on
// Epic answered "Not installed" with its Epic row — and showed under both tabs
// (for example, 30 + 40 tiles out of 90). A tile is installed if any copy
// is, owned on every store in `_providers`, and carries every copy's heart and
// tags (mergeCopies).
function sectionGames() {
  let out = tilesOf(filter.kind === "hidden" ? hiddenGames : games);
  if (filter.kind === "installed") out = out.filter((g) => g.installed);
  if (filter.kind === "not_installed") out = out.filter((g) => !g.installed);
  if (filter.kind === "provider") {
    out = out.filter((g) => (g._providers ?? [g.provider]).includes(filter.id));
  }
  if (filter.kind === "tag") out = out.filter((g) => (g.tag_ids ?? []).includes(filter.id));
  if (filter.kind === "backlog")
    out = out.filter((g) => ["plan", "playing"].includes(g.completion_status));
  // The `completion` facet used as a PLACE. It runs through
  // matchModel — the same code the filter panel's Status group runs — so the
  // section and the facet can never come to disagree about what counts as
  // finished, and there is no fourth hand-written status list in this file.
  if (filter.kind === "finished")
    out = out.filter((g) => matchModel(g, { completion: FINISHED_STATUSES }));
  if (filter.kind === "favorite") out = out.filter((g) => g.favorite);
  if (filter.kind === "smart") out = gamesFor(filter.id, out);
  return out;
}

// The filter model the wall actually runs: the panel's facets, the installed
// tab as the `installed` facet (V5 — one setting), and the free text.
function wallModel() {
  return { ...filterModel, installed: tabInstalled(), text: search };
}

// What the panel counts against: the section and the free text, with every
// facet — the installed tab included — left in the MODEL rather than applied
// to the list, so facetCounts can count each facet against all the others but
// never against itself ("Steam 163" means 163 games you would actually see).
function scope() {
  return { list: searchGames(sectionGames(), search).list, model: wallModel() };
}

// `ranked`: a search is ordering the wall by relevance, so it is not in title
// order and the A–Z strip has nothing to jump between.
function visibleWall() {
  // P7: the installed tab is a FACET on the current section (so "Steam →
  // Installed" stays in Steam), not a section switch. Free text (fuzzy) + every
  // facet, composed; with free text the result is relevance-ranked and keeps
  // that order, otherwise it is sorted.
  const { list, ranked } = applyFilters(sectionGames(), wallModel());
  return { ranked, list: ranked ? list
    : [...list].sort((a, b) => SORTS[sort](a, b) * sortDir) };
}
const visible = () => visibleWall().list;

const MP_LABELS = { none: "Singleplayer", lan: "LAN", online: "Online",
  lan_online: "LAN + Online", unknown: "Unknown" };
const COMPLETION_LABELS = { unset: "Unset", plan: "Plan to play",
  playing: "Playing", beaten: "Beaten", completed: "Completed",
  abandoned: "Abandoned" };
const COMPLETION_FILTER = ["plan", "playing", "beaten", "completed", "abandoned", "unset"];
const CTRL_FILTER_LABELS = { full: "Full support", partial: "Partial",
  none: "Keyboard only", unknown: "Unknown" };
// "How many of you": the Backlog's chips, as the panel's Players
// group. "4 players" = takes at least four (players-derive.js); "Not known
// yet" is every "?" game, so the user can find the ones to type a number into.
const PLAYERS_LABELS = Object.fromEntries([
  ...PLAYER_CHIPS.map((c) => [String(c.n), `${c.label} players`]),
  ["unknown", "Not known yet"]]);

function chipLabel(facet, value) {
  if (facet === "providers") return providerLabel(value);
  if (facet === "tags") {
    const t = allTags.find((x) => x.id === value);
    return t ? t.name : "tag";
  }
  if (facet === "multiplayer") return MP_LABELS[value] ?? value;
  if (facet === "completion") return COMPLETION_LABELS[value] ?? value;
  if (facet === "controller") return CTRL_FILTER_LABELS[value] ?? value;
  if (facet === "players")
    return value === "unknown" ? "Players not known" : PLAYERS_LABELS[value] ?? value;
  return String(value);
}

function providersInLibrary() {
  return [...new Set(games.map((g) => g.provider))].sort();
}

// Genre/style terms actually present in the library (IGDB genres + themes +
// keywords), most-common first, capped so the panel stays scannable.
function genresInLibrary() {
  const counts = new Map();      // lowercased key -> { label, n }
  for (const g of games) {
    for (const field of ["genres", "themes", "keywords"]) {
      let arr = [];
      try { arr = JSON.parse(g[field] || "[]"); } catch { /* skip bad json */ }
      for (const raw of arr) {
        const label = String(raw).trim();
        if (!label) continue;
        const key = label.toLowerCase();
        const cur = counts.get(key);
        if (cur) cur.n++; else counts.set(key, { label, n: 1 });
      }
    }
  }
  return [...counts.values()]
    .sort((a, b) => b.n - a.n || a.label.localeCompare(b.label))
    .slice(0, 40);
}

// What the user has typed into the panel's own search box. Module-level so it
// survives a re-render of the panel (17 collections and dozens of tags is what
// the box is for — losing the term on every tick would defeat it).
let panelQuery = "";

function renderFilterPanel() {
  const panel = container.querySelector("#filter-panel");
  if (!panel) return;
  const { list, model } = scope();
  const counts = facetCounts(list, model);
  const inst = tabInstalled();
  // A count of 0 doesn't hide the option — it dims it, so the panel still
  // reads as a complete picture of the library instead of quietly shrinking.
  const cnt = (facet, value) => {
    const key = facet === "genres" ? String(value).toLowerCase() : value;
    return counts[facet]?.[key] ?? 0;
  };
  const chk = (facet, value, label, n = cnt(facet, value)) =>
    `<label class="filt-opt${n ? "" : " zero"}" data-label="${esc(label.toLowerCase())}">
       <input type="checkbox" data-facet="${facet}"
       value="${esc(String(value))}" ${(filterModel[facet] ?? [])
         .map(String).includes(String(value)) ? "checked" : ""}>
       <span class="filt-name">${esc(label)}</span>
       <span class="filt-cnt">${n}</span></label>`;
  panel.innerHTML = `
    <div class="filt-head"><b>Filters</b>
      <button id="filt-clear" class="chip-clear">Clear all</button></div>
    <label class="filt-find">${icon("search", { size: 14 })}
      <input id="filt-search" type="search" placeholder="Search filters…"
        value="${esc(panelQuery)}" autocomplete="off"></label>
    <p class="filt-none" hidden>Nothing matches that.</p>
    <div class="filt-body">
    <div class="filt-group"><h4>Source</h4>${providersInLibrary()
      .map((p) => chk("providers", p, providerLabel(p))).join("")}</div>
    ${allTags.length ? `<div class="filt-group"><h4>Tags</h4>${allTags
      .map((t) => chk("tags", t.id, t.name)).join("")}</div>` : ""}
    ${(() => { const gs = genresInLibrary(); return gs.length
      ? `<div class="filt-group filt-genres"><h4>Genre &amp; style</h4>${gs
          .map((x) => chk("genres", x.label, x.label)).join("")}</div>` : ""; })()}
    <div class="filt-group"><h4>Multiplayer</h4>${Object.entries(MP_LABELS)
      .filter(([v]) => v !== "unknown")
      .map(([v, l]) => chk("multiplayer", v, l)).join("")}</div>
    <div class="filt-group"><h4>Players</h4>${Object.entries(PLAYERS_LABELS)
      .map(([v, l]) => chk("players", v, l)).join("")}</div>
    <div class="filt-group"><h4>Controller</h4>${Object.entries(CTRL_FILTER_LABELS)
      .map(([v, l]) => chk("controller", v, l)).join("")}</div>
    <div class="filt-group"><h4>Status</h4>${COMPLETION_FILTER
      .map((v) => chk("completion", v, COMPLETION_LABELS[v])).join("")}</div>
    <div class="filt-group"><h4>Installed</h4>
      <label class="filt-opt" data-label="any"><input type="radio" name="installed"
        value="any" ${inst == null ? "checked" : ""}>
        <span class="filt-name">Any</span>
        <span class="filt-cnt">${counts.installed.yes + counts.installed.no}</span></label>
      <label class="filt-opt${counts.installed.yes ? "" : " zero"}" data-label="installed">
        <input type="radio" name="installed" value="yes"
        ${inst === true ? "checked" : ""}>
        <span class="filt-name">Installed</span>
        <span class="filt-cnt">${counts.installed.yes}</span></label>
      <label class="filt-opt${counts.installed.no ? "" : " zero"}" data-label="not installed">
        <input type="radio" name="installed" value="no"
        ${inst === false ? "checked" : ""}>
        <span class="filt-name">Not installed</span>
        <span class="filt-cnt">${counts.installed.no}</span></label>
    </div>
    <div class="filt-group"><label class="filt-opt${counts.favorite.yes ? "" : " zero"}"
      data-label="favorites only"><input type="checkbox"
      id="filt-fav" ${filterModel.favorite ? "checked" : ""}>
      <span class="filt-name">Favorites only</span>
      <span class="filt-cnt">${counts.favorite.yes}</span></label></div>
    </div>
    <div class="filt-actions">
      <button id="filt-save" class="ghost">Save view…</button>
    </div>`;
  applyPanelQuery(panel);
  for (const cb of panel.querySelectorAll('input[type="checkbox"]')) {
    cb.addEventListener("change", () => {
      const facet = cb.dataset.facet;
      const value = facet === "tags" ? Number(cb.value) : cb.value;
      const set = new Set(filterModel[facet] ?? []);
      cb.checked ? set.add(value) : set.delete(value);
      filterModel = { ...filterModel, [facet]: [...set] };
      update();
    });
  }
  // the panel's Installed group IS the topbar tab (V5)
  for (const r of panel.querySelectorAll('input[name="installed"]')) {
    r.addEventListener("change", () => {
      installedTab = r.value === "yes" ? "installed"
        : r.value === "no" ? "not_installed" : "all";
      update();
    });
  }
  const favCb = panel.querySelector("#filt-fav");
  if (favCb) favCb.addEventListener("change", () => {
    filterModel = { ...filterModel, favorite: favCb.checked ? true : null };
    update();
  });
  panel.querySelector("#filt-clear").addEventListener("click", () => clearFilters());
  panel.querySelector("#filt-save").addEventListener("click", saveCurrentView);
  const find = panel.querySelector("#filt-search");
  find.addEventListener("input", () => {
    panelQuery = find.value;
    applyPanelQuery(panel);
  });
  // a click on the search box must not reach the "close the panel" listener
  find.addEventListener("click", (ev) => ev.stopPropagation());
}

// Show only the options whose label contains what was typed, and hide any
// group heading left with nothing under it. This does NOT re-render the panel:
// a re-render on every keystroke would take the caret with it.
function applyPanelQuery(panel) {
  const q = panelQuery.trim().toLowerCase();
  let anyLeft = false;
  for (const group of panel.querySelectorAll(".filt-group")) {
    let shown = 0;
    for (const opt of group.querySelectorAll(".filt-opt")) {
      const hit = !q || (opt.dataset.label ?? "").includes(q);
      opt.hidden = !hit;
      if (hit) shown++;
    }
    group.hidden = shown === 0;
    if (shown) anyLeft = true;
  }
  // "Save view…" belongs to the whole panel, not to a search result
  const actions = panel.querySelector(".filt-actions");
  if (actions) actions.hidden = !!q;
  const none = panel.querySelector(".filt-none");
  if (none) none.hidden = anyLeft;
}

// Update the numbers in place after a tick, without rebuilding the panel —
// same reason as above, plus it keeps the scroll position in the long genre
// list. Called from update(), so the counts always describe what is on the
// wall right now.
function refreshFilterCounts() {
  const panel = container.querySelector("#filter-panel");
  if (!panel || panel.hidden || !panel.querySelector(".filt-cnt")) return;
  const { list, model } = scope();
  const counts = facetCounts(list, model);
  const inst = tabInstalled();
  for (const opt of panel.querySelectorAll(".filt-opt")) {
    const input = opt.querySelector("input");
    const box = opt.querySelector(".filt-cnt");
    if (!input || !box) continue;
    let n;
    if (input.name === "installed") {
      n = input.value === "any" ? counts.installed.yes + counts.installed.no
        : input.value === "yes" ? counts.installed.yes : counts.installed.no;
      // the topbar tab can move it while the panel is open
      input.checked = input.value === (inst == null ? "any" : inst ? "yes" : "no");
    } else if (input.id === "filt-fav") {
      n = counts.favorite.yes;
    } else {
      const facet = input.dataset.facet;
      const key = facet === "genres" ? input.value.toLowerCase() : input.value;
      n = counts[facet]?.[key] ?? 0;
    }
    box.textContent = String(n);
    opt.classList.toggle("zero", n === 0);
  }
}

function renderFilterBar(shownCount = null, totalCount = null) {
  const bar = container.querySelector("#filter-bar");
  if (!bar) return;
  const chips = activeFacets();
  // "Showing 42 of 294": a section, a tab, a search or a facet all just make
  // the wall shorter, with nothing saying that 250 games are behind a chip
  // you forgot about.
  const hiding = shownCount != null && totalCount != null
    && shownCount < totalCount && filter.kind !== "hidden";
  if (!chips.length && !hiding) { bar.hidden = true; bar.replaceChildren(); return; }
  bar.hidden = false;
  bar.innerHTML = chips.map((c, i) =>
    `<span class="filter-chip" data-i="${i}">${esc(c.label)}
       <button class="chip-x" data-tip="Remove">×</button></span>`).join("")
    + (hiding ? `<span class="filter-count">Showing <b>${shownCount}</b>
         of ${totalCount} · <button id="filt-clear-all"
         class="chip-clear">clear filters</button></span>` : "")
    + (chips.length
      ? `<button id="filt-clear-bar" class="chip-clear">Clear all</button>` : "");
  bar.querySelector("#filt-clear-all")
    ?.addEventListener("click", () => clearFilters({ toAll: true }));
  if (!chips.length) return;
  chips.forEach((c, i) => {
    bar.querySelector(`.filter-chip[data-i="${i}"] .chip-x`)
      .addEventListener("click", () => {
        // the installed chip IS the tab (V5): removing it shows all again
        if (c.facet === "installed") installedTab = "all";
        else filterModel = removeChip(filterModel, c.facet, c.value);
        const panel = container.querySelector("#filter-panel");
        if (panel && !panel.hidden) renderFilterPanel();
        update();
      });
  });
  bar.querySelector("#filt-clear-bar")
    .addEventListener("click", () => clearFilters({ keepSearch: true }));
}

// Every "clear" on this page — the panel's and the bar's Clear all, the count
// line's "clear filters", the empty state's "Clear them" — goes through here,
// so every one of them can be undone:
// four facets and a search rebuilt by hand is the price of one mis-click.
// WHAT each clears stays as it was (the bar's Clear all leaves the search, only
// "clear filters" also leaves the section); the snapshot holds all four, so
// Undo puts back exactly what was there. The bar is the one js/undo-bar.js.
function clearFilters({ keepSearch = false, toAll = false } = {}) {
  const now = () => JSON.stringify([search, filterModel, installedTab, filter]);
  const was = { search, filterModel, installedTab, filter };
  const before = now();
  if (!keepSearch) search = "";
  filterModel = emptyModel();
  installedTab = "all";               // the panel's Installed group is the tab (V5)
  if (toAll) filter = { kind: "all" };
  showFilterState();
  if (now() === before) return;       // nothing was on: nothing to undo
  offerUndoBar("Filters cleared", () => {
    if (!onLibrary()) return;
    ({ search, filterModel, installedTab, filter } = was);
    showFilterState();
  });
}

// Put the search box and the panel in step with the module state, then paint.
// The panel is re-rendered even while closed — the Undo click itself closes it.
function showFilterState() {
  const box = container.querySelector("#search");
  if (box) box.value = search;
  renderFilterPanel();
  update();
}

async function saveCurrentView() {
  const name = await appPrompt({ title: "Save view",
    label: "Save this view as:", placeholder: "e.g. Co-op under 5h" });
  if (!name || !name.trim()) return;
  try {
    // the installed tab is part of what the user is looking at, so part of the view
    await createView(name.trim(),
      serializeView({ ...filterModel, installed: tabInstalled() }, sort, sortDir),
      { by: sort, dir: sortDir });
    const panel = container.querySelector("#filter-panel");
    if (panel) panel.hidden = true;
    renderNav();   // refresh the sidebar Saved views section
  } catch (err) { appAlert(err.message); }
}

// A saved view clicked in the sidebar lands in window.__applyView; consume it.
function applyPendingView() {
  if (!window.__applyView) return false;
  const v = window.__applyView; window.__applyView = null;
  adoptModel(v.model); sort = v.sort; sortDir = v.sortDir; search = "";
  const sortSel = container?.querySelector("#sort");
  if (sortSel && [...sortSel.options].some((o) => o.value === sort)) sortSel.value = sort;
  const searchInput = container?.querySelector("#search");
  if (searchInput) searchInput.value = "";
  return true;
}

const COLUMNS = [
  ["title", "Title"], ["provider", "Provider"], ["playtime", "Playtime"],
  ["last_played", "Last played"], ["release", "Year"], ["my_rating", "My ★"],
];

const fmtHours = (secs) => formatPlaytime(secs) ?? "—";

function listRow(g) {
  const tr = document.createElement("tr");
  tr.dataset.gid = g.id;            // so a repaint can hand focus back (V8)
  tr.dataset.letter = letterOf(titleKey(g));   // the A–Z strip's target
  if (!g.installed) tr.className = "missing";
  tr.innerHTML = `
    <td class="cell-thumb">${g.cover_path
      ? `<img loading="lazy" src="${mediaUrl(g.cover_path, WIDTHS.thumb)}"
          style="${focusStyle(g, g.cover_path)}" alt="">`
      : '<span class="thumb-blank"></span>'}</td>
    <td class="cell-title">${esc(g.title)}</td>
    <td><span class="chip">${esc(providerLabel(g.provider))}</span></td>
    <td>${fmtHours(effectiveSecs(g))}</td>
    <td>${lastPlayedMax(g)
      ? formatDate(lastPlayedMax(g)) : "—"}</td>
    <td>${g.release_date ? new Date(g.release_date).getFullYear() : "—"}</td>
    <td class="cell-stars">${g.user_rating
      ? "★".repeat(g.user_rating) + "☆".repeat(5 - g.user_rating) : "—"}</td>
    <td class="cell-go">${g.installed
      ? `<button class="row-play" data-tip="Play">${icon("play", { fill: true, size: 13 })} Play</button>`
      : g.owned
        ? `<button class="row-play" data-tip="Install">${icon("download", { size: 13 })} Install</button>`
        : ""}</td>`;
  tr.addEventListener("click", () => { location.hash = `#/game/${g.id}`; });
  // the list was the one place you had to open a game's page to start it
  tr.querySelector(".row-play")?.addEventListener("click", async (ev) => {
    ev.stopPropagation();
    const btn = ev.currentTarget;
    btn.disabled = true;
    try { await (g.installed ? launchGame(g.id) : installGame(g.id)); }
    catch (err) { (await import("../repair.js")).launchFailed(g, err); }
    btn.disabled = false;
  });
  return tr;
}

// A group's heading, the one markup both views use: the grid's sticky <h2> and
// the list's full-width row carry the same two spans.
const groupHeadHTML = (grp) => `<span class="lib-group-name">${esc(grp.label)}</span>
  <span class="lib-group-n">${grp.tiles.length}</span>`;

function renderList(grid, shown, groups = null) {
  const table = document.createElement("table");
  table.id = "list";
  table.innerHTML = `<thead><tr>
    <th></th>
    ${COLUMNS.map(([key, label]) => `<th data-key="${key}" class="${
      sort === key ? (sortDir === 1 ? "sorted-asc" : "sorted-desc") : ""
    }">${label}</th>`).join("")}
    <th></th>
  </tr></thead>`;
  const tbody = document.createElement("tbody");
  if (groups) {
    // The list is a table, and it scrolls sideways inside #grid — which makes
    // #grid the sticky box, so a heading here could never stick. It is a
    // full-width row instead: the same groups, in the same order, unpinned.
    for (const grp of groups) {
      const head = document.createElement("tr");
      head.className = "lib-group-row";
      head.dataset.group = grp.key;
      head.innerHTML = `<td colspan="${COLUMNS.length + 2}">${groupHeadHTML(grp)}</td>`;
      const rows = grp.tiles.map(listRow);
      // which group a row is in, for the A–Z strip's runs (a grid cell finds
      // its section; a table row has no such ancestor)
      for (const tr of rows) tr.dataset.group = grp.key;
      tbody.append(head, ...rows);
    }
  } else {
    tbody.append(...shown.map(listRow));
  }
  table.append(tbody);
  for (const th of table.querySelectorAll("th[data-key]")) {
    th.addEventListener("click", () => {
      const key = th.dataset.key;
      sortDir = sort === key ? -sortDir : 1;
      sort = key;
      const sel = container.querySelector("#sort");
      if ([...sel.options].some((o) => o.value === key)) sel.value = key;
      update();
    });
  }
  grid.replaceChildren(table);
}

/* The rich card that appears when you point at a cover (a note on the card:
   "maybe a popup over the game being hovered, with data and trailer playing
   would be nice, like a store page.)

   The DATA half. Everything it shows is already on the client — /api/games
   carries summary, genres, rating, playtime and controller — so pointing at a
   cover answers instantly. That matters more than it sounds: a card that
   arrives after a request does not feel like Steam's, it feels like waiting.

   NOT a new hover surface. `hover-card.js` is the one component for "a title
   plus detail" and this is a caller of it, exactly as the achievements grid is
   (two hover surfaces exist and there is no third).

   The TRAILER half is deliberately absent — orbit's videos are YouTube ids, so
   playing one means an iframe and a network round-trip per hover, which is a
   different feel and a real cost. A deliberate choice, with its cost in front of the user. */
// The All page's banner. The game played LAST — this page is
// about the library, and the most recent thing touched is the honest
// subject for it. Uses the `hero` surface, so a picture chosen for a game's
// own page shows here too, and nothing new is fetched.
function paintLibHero() {
  const box = document.getElementById("lib-hero");
  const img = document.getElementById("lib-hero-art");
  if (!box || !img) return;
  const withArt = games.filter((g) => lastPlayedMax(g));
  withArt.sort((a, b) => (lastPlayedMax(b) ?? "").localeCompare(lastPlayedMax(a) ?? ""));
  const g = withArt[0];
  const src = g ? artSrc(g, "hero", libGameArt) : "";
  // no art means no band — an empty strip of chrome is worse than none
  box.hidden = !src;
  if (src && img.getAttribute("src") !== src) img.setAttribute("src", src);
  // "" hands the crop back to the stylesheet's own default
  img.style.objectPosition = g ? focusFor(g, "hero", libGameArt) : "";
}

function posterHoverCard(g) {
  const rows = [];
  let genres = [];
  try { genres = JSON.parse(g.genres || "[]"); } catch { /* bad blob */ }
  if (genres.length) {
    rows.push({ icon: icon("layers", { size: 13 }),
                text: genres.slice(0, 3).join(" · ") });
  }
  const secs = effectiveSecs(g);
  if (secs) {
    rows.push({ icon: icon("clock", { size: 13 }),
                text: `${formatPlaytime(secs)} played` });
  } else if (g.hltb_main_secs) {
    rows.push({ icon: icon("clock", { size: 13 }),
                text: `${formatPlaytime(g.hltb_main_secs)} to beat` });
  }
  if (g.user_rating) {
    rows.push({ icon: icon("star", { size: 13, fill: true }),
                text: `${"★".repeat(g.user_rating)} your rating` });
  } else if (g.rating) {
    rows.push({ icon: icon("star", { size: 13 }),
                text: `${Math.round(g.rating)} / 100` });
  }
  if (g.controller_support === "full" || g.controller_support === "partial") {
    rows.push({ icon: icon("gamepad", { size: 13 }),
                text: g.controller_support === "full"
                  ? "Full controller support" : "Partial controller support" });
  }
  if (!g.installed) {
    rows.push({ icon: icon("download", { size: 13 }), text: "Not installed" });
  }
  return hoverCardHTML({
    title: g.title,
    body: firstSentence(g.summary) || "",
    bodyMuted: !g.summary,
    rows,
  });
}

/* The colour a cover is ringed in (idea-tag-rings).
   A game can carry several tags and a cover has ONE edge, so it takes the
   first of its tags in the order `/api/tags` returns them — which is the order
   the sidebar's Tags folder lists them in, so the ring on the artwork and the
   row in the rail always name the same tag. Picking `tag_ids[0]` instead would
   mean "whichever you happened to add first", which is invisible from the UI
   and differs per game.
   The hex test is not paranoia about the data (every colour orbit stores comes
   from its own picker) but about the failure MODE: `--tag-ring` is substituted
   into a `box-shadow`, and one unparseable value makes that whole declaration
   invalid — which would take the card's resting depth down with the ring. */
function tagRing(g) {
  const ids = g.tag_ids ?? [];
  if (!ids.length) return "";
  const t = allTags.find((x) => ids.includes(x.id));
  const color = t?.color ?? "";
  return /^#[0-9a-f]{3,8}$/i.test(color) ? color : "";
}

// A one-field write from a cover (the heart): to EVERY copy behind the tile,
// then to OUR copies of those rows, then repaint (V1). It used to change only
// the tile — a merged copy built by update() — so the very next update() (a
// search keystroke, a sort, a tab) rebuilt the wall from `games`, which never
// heard about it: the heart went out, Favorites didn't list the game, and the
// next click sent the same `true` again.
async function writeTile(g, body) {
  await patchCopies(g, body);
  const ids = new Set(copyIds(g));
  for (const row of [...games, ...hiddenGames]) {
    if (ids.has(row.id)) Object.assign(row, body);
  }
  tileMemo = new WeakMap();      // the merged tiles were built from the old rows
  update();
}
const favBusy = new Set();       // game ids with a heart write in flight

// ---- painting the wall without throwing it away (V8) ----------------------
// While metadata is fetching, the 2 s poll calls refresh() → update(), and
// update() rebuilt all ~300 covers every time — dropping keyboard focus (to
// <body>), any hover, and every decoded image, even when nothing on screen had
// changed. Now the wall is repainted only when something it SHOWS changed, and
// a repaint hands focus back to the same game.
// Fields no cover or list row paints. The rich hover card reads some of them,
// but it builds lazily from the fresh tiles on every update (attachHoverCard).
const UNPAINTED = new Set(["summary", "genres", "themes", "keywords",
  "franchises", "videos", "notes", "play_actions", "sidekicks", "updated_at",
  "updated_at_provider", "match_strikes", "size_measured_at",
  "install_size_bytes"]);
let paintedKey = "";
let paintedGrid = null;

function wallKey(tiles) {
  return JSON.stringify([viewMode, logoTitles, selecting, filter.kind === "hidden",
    sort, sortDir, groupBy, [...activeIds], [...picked],
    allTags.map((t) => [t.id, t.color]),
    tiles.map((g) => Object.keys(g).filter((k) => !UNPAINTED.has(k))
      .map((k) => g[k]))]);
}

// Where keyboard focus is on the wall, as "which game, which control".
function wallFocus(grid) {
  const el = document.activeElement;
  const host = el && grid.contains(el) ? el.closest("[data-gid]") : null;
  return host ? { gid: host.dataset.gid, cls: el === host ? "" : el.classList[0] } : null;
}

function restoreWallFocus(grid, f) {
  if (!f) return;
  const host = [...grid.querySelectorAll("[data-gid]")]
    .find((n) => n.dataset.gid === f.gid);
  const el = (f.cls && host?.querySelector(`.${CSS.escape(f.cls)}`)) || host;
  el?.focus({ preventScroll: true });
}

function poster(g) {
  const inHiddenView = filter.kind === "hidden";
  const el = document.createElement("article");
  const ring = tagRing(g);
  // running: ANY copy behind the tile — a game started from the Epic copy's
  // page is still this game playing
  el.className = "poster" + (g.installed || inHiddenView ? "" : " missing")
    + (copyIds(g).some((id) => activeIds.has(id)) ? " running" : "")
    + (picked.has(g.id) ? " picked" : "")
    + (ring ? " tagged" : "");
  if (ring) el.style.setProperty("--tag-ring", ring);
  // the hover card looks the game up by this (Home's mini-posters already do
  // the same, for the taskbar's running-game glow)
  el.dataset.gid = g.id;
  const art = g.cover_path
    ? `<img class="poster-art" loading="lazy" src="${mediaUrl(g.cover_path, WIDTHS.cover)}"
        style="${focusStyle(g, g.cover_path)}" alt="">`
    : coverFallback(g.title, providerLabel(g.provider), "poster-art");
  const ownedNotInstalled = !g.installed && !inHiddenView && g.owned;
  const action = inHiddenView
    ? '<button class="poster-play poster-unhide">Unhide</button>'
    : ownedNotInstalled
      ? `<button class="poster-play poster-install" data-tip="Install">${icon("download")}</button>`
      : `<button class="poster-play" data-tip="Play">${icon("play", { fill: true })}</button>`;
  // only when it says something the top-left source badge doesn't already:
  // every single-store card used to carry a redundant chip down there
  const providers = g._providers ?? [g.provider];
  // Nothing. An earlier change shrank the two wide store names to roundels; the user looked
  // at that and said "remove that", so the cover carries no second-store mark
  // at all now. The corner badge names where a game came from; which OTHER
  // shops also sell it is a fact for the game's page, not for the artwork.
  el.innerHTML = `${art}
    ${sourceBadge(g.provider)}
    ${controllerBadge(g)}
    ${hltbChip(g)}
    <span class="poster-check">${icon("check", { size: 14 })}</span>
    ${inHiddenView ? "" : `<button class="poster-fav${g.favorite ? " on" : ""}"
      data-tip="Favorite">${icon("heart", { fill: !!g.favorite, size: 16 })}</button>`}
    ${g.match_status === "needs_review"
      ? `<span class="chip warn-chip" data-tip="orbit isn't sure this is the right game — open it and use Fix match">${icon("alert", { size: 13 })}</span>` : ""}
    ${action}`;
  el.addEventListener("click", (ev) => {
    // Ctrl+click is how every file manager starts picking several, and it
    // used to open the game. The first one turns select
    // mode on with this cover ticked; after that it toggles like any click.
    if (ev.ctrlKey && !selecting) { enterSelect(g._ids ?? [g.id]); return; }
    if (selecting) { togglePick(g._ids ?? [g.id], el); return; }
    location.hash = `#/game/${g.id}`;
  });
  // keyboard: cards are tabbable, Enter/Space opens (inner buttons stay first-class)
  el.tabIndex = 0;
  el.setAttribute("role", "link");
  el.setAttribute("aria-label", g.title || "game");
  el.addEventListener("keydown", (ev) => {
    if ((ev.key === "Enter" || ev.key === " ") && ev.target === el) {
      ev.preventDefault();
      el.click();
    }
  });
  el.addEventListener("contextmenu", (ev) => {
    ev.preventDefault();
    showContextMenu(ev.clientX, ev.clientY, g, () => refresh());
  });
  el.querySelector(".poster-play").addEventListener("click", async (ev) => {
    ev.stopPropagation();
    try {
      if (inHiddenView) {
        // every copy, or the other one stays hidden and keeps the tile here
        await patchCopies(g, { hidden: false });
        await refresh();
      } else if (ownedNotInstalled) {
        await installGame(g.id);
      } else {
        await launchGame(g.id);
      }
    } catch (err) { (await import("../repair.js")).launchFailed(g, err); }
  });
  el.querySelector(".poster-fav")?.addEventListener("click", async (ev) => {
    ev.stopPropagation();
    ev.preventDefault();
    // decided once, before the request; a second click while it runs is
    // ignored — keyed by game, because the repaint below rebuilds this button
    if (favBusy.has(g.id)) return;
    favBusy.add(g.id);
    try { await writeTile(g, { favorite: !g.favorite }); }
    catch (err) { appAlert(err.message); }
    finally { favBusy.delete(g.id); }
  });
  const cell = document.createElement("div");
  cell.className = "cell";
  cell.dataset.letter = letterOf(titleKey(g));  // the A–Z strip's target
  cell.append(el);
  // The caption under a cover: the game's own logo art instead of its name
  // where there IS logo art (idea-logo-titles). Three things it deliberately
  // does NOT do:
  //   * it REPLACES the words, it does not add a second line — one caption in
  //     one lane, so `#grid.titled`'s row heights never move and the wall the user
  //     keeps its geometry at all three cover sizes;
  //   * it does not blank the games with no lockup. Roughly a third of a real
  //     library has no `logo_path`, and those keep the text, so the switch is
  //     usable across a whole wall instead of only a curated corner;
  //   * it does not build the <img> at all while the switch is off. A
  //     `display: none` image is still fetched and still decoded in this
  //     engine, and this wall is ~300 cards — that is precisely the shape of
  //     the 114 MB Home was pulling per launch before v3.30.0.
  if (logoTitles && g.logo_path) {
    const logo = document.createElement("img");
    logo.className = "poster-logo";
    logo.loading = "lazy";
    logo.decoding = "async";
    logo.alt = g.title;      // alt, never `title` — that is the Windows tooltip
    // WIDTHS.logo, not a new key: Home and the Backlog already pull every logo
    // at that width, so the wall is a cache HIT on files that are on disk
    // already. A tighter width would build a second full set of resizes to
    // save a few dozen pixels per picture.
    logo.src = mediaUrl(g.logo_path, WIDTHS.logo);
    cell.append(logo);
  } else {
    const title = document.createElement("p");
    title.className = "poster-title";
    title.textContent = g.title;
    cell.append(title);
  }
  return cell;
}

// Shimmer placeholders shown while the first load resolves (grid mode only);
// replaced by real posters as soon as refresh() lands.
function skeletonCells(n) {
  return Array.from({ length: n }, () => {
    const cell = document.createElement("div");
    cell.className = "cell";
    const sk = document.createElement("article");
    sk.className = "poster skeleton";
    cell.append(sk);
    return cell;
  });
}

// 3D tilt: a hovered cover leans toward the cursor (set via CSS vars the
// stylesheet reads). Delegated on #grid, rAF-throttled, off under reduce-motion.
function attachTilt(grid) {
  if (document.documentElement.getAttribute("data-reduce-motion") === "on") return;
  let raf = 0;
  grid.addEventListener("pointermove", (e) => {
    const card = e.target.closest(".poster:not(.skeleton)");
    if (!card) return;
    // The READ goes inside the frame too. It used to sit here, and a gaming
    // mouse delivers pointermove far faster than 60 Hz — every one of those
    // events called getBoundingClientRect() while the previous frame's custom
    // property had already dirtied style, forcing a synchronous layout of a
    // grid holding ~300 posters. Sweeping across the wall was the textbook
    // read-after-write thrash; only the WRITE was ever throttled.
    const { clientX, clientY } = e;
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(() => {
      const r = card.getBoundingClientRect();
      const px = (clientX - r.left) / r.width - 0.5;
      const py = (clientY - r.top) / r.height - 0.5;
      card.style.setProperty("--tilt-x", `${(-py * 7).toFixed(2)}deg`);
      card.style.setProperty("--tilt-y", `${(px * 7).toFixed(2)}deg`);
    });
  });
  grid.addEventListener("pointerout", (e) => {
    const card = e.target.closest(".poster");
    if (card && !card.contains(e.relatedTarget)) {
      card.style.removeProperty("--tilt-x");
      card.style.removeProperty("--tilt-y");
    }
  });
}

// The router reuses the persistent #view element, so container.isConnected is
// always true. The real "are we still on the library?" signal is whether the
// library DOM (its #grid) is present — once you open a game card, #view holds
// the game page and #grid is gone.
// "Is the library actually the page on screen?" — and `container` is a module
// variable that outlives the view. `router.js` REPLACES #view on every route
// change, so after one visit to the library `container` points at a detached
// node that still contains its old #grid: without `isConnected` this answered
// TRUE forever, and the sidebar's goLibrary below then took the update-in-place
// branch while the user was on a game's page. Clicking ALL GAMES there
// repainted a grid nobody could see and never touched the hash.
//
// It only misbehaves when you move INSIDE the app; a reload rebuilds `container`
// and hides it completely, which is why it survived so long.
function onLibrary() {
  return container?.isConnected && container.querySelector("#grid");
}

function titleForFilter(f) {
  if (f.kind === "provider") return providerLabel(f.id);
  if (f.kind === "installed") return "Installed";
  if (f.kind === "not_installed") return "Not installed";
  if (f.kind === "hidden") return "Hidden";
  if (f.kind === "favorite") return "Favorites";
  if (f.kind === "backlog") return "Backlog";
  if (f.kind === "finished") return "Finished";
  if (f.kind === "tag") {
    const t = (window.__navTags ?? []).find((x) => x.id === f.id);
    return t ? `Tag: ${t.name}` : "Tagged";
  }
  if (f.kind === "smart") return smartLabel(f.id, games) || "Smart";
  return "All games";
}

// Where the user was in each sidebar section. Steam → All games →
// Steam used to land back at the top of the Steam wall. Per section, per
// session; the router's own trail still handles Back into the library.
const sectionScroll = new Map();
const sectionKey = (f) => `${f.kind}:${f.id ?? ""}`;

function rememberSectionScroll() {
  const view = document.getElementById("view");
  if (view && onLibrary()) sectionScroll.set(sectionKey(filter), view.scrollTop);
}

function restoreSectionScroll() {
  const y = sectionScroll.get(sectionKey(filter)) || 0;
  const view = document.getElementById("view");
  if (!view) return;
  // the wall is rebuilt synchronously, but late covers still shift it
  requestAnimationFrame(() => { view.scrollTop = y; });
  setTimeout(() => { if (onLibrary()) view.scrollTop = y; }, 120);
}

function renderNav() {
  renderSidebarNav({
    games, hiddenGames, active: filter,
    // Clicking a sidebar section while on a game card must take you back to the
    // library (in-place update only when the grid is actually on screen),
    // otherwise the game card just stays put (the old bug).
    goLibrary: (next) => {
      rememberSectionScroll();            // leaving THIS section
      // a sidebar saved-view click wins — including its installed facet,
      // which is the tab now (V5); otherwise a new section shows all of it (P7)
      const viewApplied = applyPendingView();
      filter = next;
      if (!viewApplied) installedTab = "all";
      if (onLibrary()) { update(); restoreSectionScroll(); }
      else location.hash = "#/library";   // re-renders with the preset filter
    },
  });
}

// `ids` is every row behind the tile (a merged multi-store tile has more than
// one), so a bulk action hits all of them and the tile really disappears.
function togglePick(ids, el) {
  const list = Array.isArray(ids) ? ids : [ids];
  if (picked.has(list[0])) {
    for (const id of list) picked.delete(id);
    el.classList.remove("picked");
  } else {
    for (const id of list) picked.add(id);
    el.classList.add("picked");
  }
  renderBulkBar();
}

// Back to top. It closes the wall, in the
// flow after the last row, and exists only when the wall is long enough to
// need it: more than two screens of covers. Measured, not counted — the row
// count depends on the cover size, the titles and the window — by ONE module
// observer, re-pointed per render (a new one per visit would pile up, each
// pinning a dead view; home.js's heroRO is the same shape). The observer
// decides a frame later — toggling the button inside the callback could resize
// what it watches — so update() also decides at once: a wall that a search
// just emptied must not keep the button for a frame and then jolt the
// "No games match" line down when it goes. Smooth, unless orbit's own Reduce
// motion is on.
let toTopRO = null;
function decideToTop() {
  const grid = container?.querySelector("#grid");
  const btn = container?.querySelector("#to-top");
  // the list view scrolls inside #grid (library-list.css), so its end is not
  // the page's end — the button belongs to the cover wall only
  if (grid && btn) btn.hidden = !isCardsMode()
    || grid.offsetHeight <= 2 * container.clientHeight;
}

// The wall under headings. Each group is its own section — a
// sticky <h2> over its own grid — because a heading that is a grid ITEM could
// only stick inside its one fixed-height row. The grid inside repeats #grid's
// tracks per cover size (library-groups.css, literal px) and
// reserves the hover lift on top, so the first row never lifts under its
// heading; `#view`'s scroll-padding does the same for a row the keyboard or
// the A–Z strip scrolls to.
function groupedWall(groups) {
  return groups.map((grp) => {
    const sec = document.createElement("section");
    sec.className = "lib-group";
    sec.dataset.group = grp.key;
    const head = document.createElement("h2");
    head.className = "lib-group-head";
    head.innerHTML = groupHeadHTML(grp);
    const wall = document.createElement("div");
    wall.className = "lib-group-grid";
    wall.append(...grp.tiles.map(poster));
    sec.append(head, wall);
    return sec;
  });
}

// ---- the A–Z strip ----------------------------------------
// A thin column of letters on the right edge while the wall is in title order
// and long enough to scroll. A letter with no game is dimmed, not removed, so
// the strip never changes length under the pointer. A press goes to the first
// run of that letter; pressing it again walks on (grouped by store, M walks
// Steam's Ms, then GOG's — wall-groups-derive.js nextRun).
let azTitleOrder = false;               // set by update(): title sort, no search

// What scrolls: the page, except in the list view, which scrolls inside #grid
// (library-list.css — the same reason decideToTop leaves the list alone).
const wallScroller = (grid) => (viewMode === "list" ? grid : container);

function decideAZ() {
  const strip = container?.querySelector("#az-strip");
  const grid = container?.querySelector("#grid");
  if (!strip || !grid) return;
  const items = [...grid.querySelectorAll("[data-letter]")];
  const scroller = wallScroller(grid);
  strip.hidden = isShelf() || !azTitleOrder || !items.length
    || Math.max(grid.offsetHeight, grid.scrollHeight) <= scroller.clientHeight;
  if (strip.hidden) return;
  const present = new Set(items.map((el) => el.dataset.letter));
  for (const b of strip.querySelectorAll("button")) {
    b.disabled = !present.has(b.dataset.letter);
  }
}

function jumpToLetter(letter) {
  const view = container;
  const grid = view?.querySelector("#grid");
  if (!grid) return;
  const items = [...grid.querySelectorAll("[data-letter]")];
  const seq = items.map((el) => ({ letter: el.dataset.letter,
    group: el.closest("[data-group]")?.dataset.group ?? "" }));
  const scroller = wallScroller(grid);
  const origin = scroller.getBoundingClientRect().top - scroller.scrollTop;
  const starts = runStarts(seq).map((i) => ({ letter: seq[i].letter, el: items[i],
    top: items[i].getBoundingClientRect().top - origin }));
  // where the wall "is": the line a jump parks a run on (scroll-padding-top)
  const pad = parseFloat(getComputedStyle(scroller).scrollPaddingTop) || 0;
  const hit = nextRun(starts, letter, scroller.scrollTop + pad);
  hit?.el.scrollIntoView({ block: "start",
    behavior: motionReduced() ? "auto" : "smooth" });
}

function watchToTop(view) {
  view.querySelector("#to-top").addEventListener("click", () => view.scrollTo({
    top: 0, behavior: motionReduced() ? "auto" : "smooth" }));
  toTopRO?.disconnect();
  toTopRO = null;
  if (!("ResizeObserver" in window)) return;
  let queued = false;
  toTopRO = new ResizeObserver(() => {
    if (!view.isConnected) { toTopRO?.disconnect(); toTopRO = null; return; }
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; decideToTop(); decideAZ(); });
  });
  toTopRO.observe(view.querySelector("#grid"));
  toTopRO.observe(view);
}

// Select mode ON — from the ⋯ menu's "Select multiple" or a Ctrl+click, which
// arrives with its first cover (`ids`) already in hand. `update()` repaints the
// wall (select mode is part of wallKey), and the repaint reads `picked`.
function enterSelect(ids = []) {
  selecting = true;
  for (const id of ids) picked.add(id);
  container?.querySelector("#select-toggle")?.classList.add("active");
  update();
}

function exitSelect() {
  selecting = false; picked.clear();
  const bar = document.getElementById("bulk-bar"); if (bar) bar.remove();
  const st = container?.querySelector("#select-toggle");
  if (st) st.classList.remove("active");
  update();
}

// ── Undo for bulk edits ────────────────────────────────
// Twenty games change at once and the only way back was finding each one
// again. Snapshot the ONE field an op touches, then offer to put it back.
// Delete is the exception — those rows are gone, and its confirm says so.
//
// The BAR itself is `js/undo-bar.js` (the Backlog's amnesty offers the same
// one); what stays here is the part that is actually the library's — knowing
// which field each op touched and what it held before.
function undoFor(op, ids, value) {
  const all = [...games, ...hiddenGames];
  const of = (id) => all.find((g) => g.id === id);
  const per = (field, was) => async () => {
    const { patchGame } = await import("../api.js");
    for (const id of ids) await patchGame(id, { [field]: was(of(id)) });
  };
  if (op === "hide" || op === "unhide") return per("hidden", (g) => !!g?.hidden);
  if (op === "favorite" || op === "unfavorite") {
    return per("favorite", (g) => !!g?.favorite);
  }
  if (op === "completion") {
    return per("completion_status", (g) => g?.completion_status ?? null);
  }
  if (op === "tag" || op === "untag") {
    const had = ids.filter((id) => (of(id)?.tag_ids || []).includes(value));
    const hadnt = ids.filter((id) => !(of(id)?.tag_ids || []).includes(value));
    return async () => {
      if (op === "tag" && hadnt.length) await bulkGames(hadnt, "untag", value);
      if (op === "untag" && had.length) await bulkGames(had, "tag", value);
    };
  }
  return null;                                   // delete: no way back
}

// The wall has to be re-read after a restore, or the grid keeps showing the
// state that was just undone.
function offerUndo(label, restore) {
  return offerUndoBar(label,
    restore ? async () => { await restore(); await refresh(); } : null,
    { onError: (e) => appAlert(e.message) });
}

async function runBulk(op, value) {
  if (!picked.size) return;
  const ids = [...picked];
  const restore = undoFor(op, ids, value);
  try {
    await bulkGames(ids, op, value);
    picked.clear();
    await refresh();
    renderBulkBar();
    offerUndo(`${ids.length} game${ids.length === 1 ? "" : "s"} `
      + BULK_PAST[op], restore);
  } catch (e) { appAlert(e.message); }
}

const BULK_PAST = { hide: "hidden", unhide: "unhidden", favorite: "favorited",
  unfavorite: "unfavorited", completion: "updated", tag: "tagged",
  untag: "untagged", delete: "deleted" };

function renderBulkBar() {
  let bar = document.getElementById("bulk-bar");
  if (!selecting || picked.size === 0) { if (bar) bar.remove(); return; }
  if (!bar) {
    bar = document.createElement("div");
    bar.id = "bulk-bar"; bar.className = "bulk-bar";
    document.body.append(bar);
  }
  const ids = [...picked];
  const all = [...games, ...hiddenGames];
  const allManual = ids.every((id) => all.find((g) => g.id === id)?.provider === "manual");
  bar.innerHTML = `<span class="bulk-count">${ids.length} selected</span>
    <button data-op="favorite">${icon("heart", { size: 14 })} Favorite</button>
    <button data-op="status">Set status…</button>
    <button data-op="tag">Tag…</button>
    <button data-op="controller">Controller…</button>
    <button data-op="genre">Genre…</button>
    <button data-op="hide">${icon("eyeOff", { size: 14 })} Hide</button>
    ${allManual ? `<button data-op="delete" class="danger">${icon("trash", { size: 14 })} Delete</button>` : ""}
    <button data-op="clear" data-bulk-done>Done</button>`;
  bar.querySelector('[data-op="favorite"]').addEventListener("click", () => runBulk("favorite"));
  bar.querySelector('[data-op="hide"]').addEventListener("click", () => runBulk("hide"));
  bar.querySelector('[data-op="status"]').addEventListener("click", async () => {
    const v = await appChoice({ title: "Set status",
      message: `Progress for the ${ids.length} selected game(s):`,
      options: Object.entries(COMPLETION_LABELS).map(([value, label]) =>
        ({ label, value })) });
    if (v) runBulk("completion", v);
  });
  bar.querySelector('[data-op="tag"]').addEventListener("click", async () => {
    const name = await appPrompt({ title: "Tag games",
      label: "Tag the selected games (existing or new tag name):",
      placeholder: "e.g. with-the-boys" });
    if (!name || !name.trim()) return;
    let tag = allTags.find((t) => t.name.toLowerCase() === name.trim().toLowerCase());
    try {
      if (!tag) tag = await createTag(name.trim(), "#8b5cf6");
      await bulkGames([...picked], "tag", tag.id);
      allTags = await getTags().catch(() => allTags);
      picked.clear(); await refresh(); renderBulkBar();
    } catch (e) { appAlert(e.message); }
  });
  // Bulk edit extended — controller support + genres (loops the
  // per-game PATCH; edits lock against refetches exactly like single edits)
  bar.querySelector('[data-op="controller"]').addEventListener("click", async () => {
    const v = await appChoice({ title: "Controller support",
      message: `For the ${ids.length} selected game(s):`,
      options: [{ label: "Full", value: "full" },
                { label: "Partial", value: "partial" },
                { label: "⌨ Keyboard-only", value: "none" },
                { label: "Unknown (clear)", value: "unknown" }] });
    if (!v) return;
    const before = new Map(ids.map((id) => [id,
      [...games, ...hiddenGames].find((g) => g.id === id)?.controller_support ?? null]));
    try {
      const { patchGame } = await import("../api.js");
      for (const id of ids) await patchGame(id, { controller_support: v });
      picked.clear(); await refresh(); renderBulkBar();
      offerUndo(`${ids.length} game(s) updated`, async () => {
        for (const [id, was] of before) {
          await patchGame(id, { controller_support: was });
        }
      });
    } catch (e) { appAlert(e.message); }
  });
  bar.querySelector('[data-op="genre"]').addEventListener("click", async () => {
    const v = await appPrompt({ title: "Set genres",
      label: "Genres for the selected games (comma-separated — replaces"
        + " their current genres):",
      placeholder: "Strategy, Roguelike" });
    if (v === null) return;
    const genres = v.split(",").map((x) => x.trim()).filter(Boolean);
    if (!genres.length) return;
    const before = new Map(ids.map((id) => [id, (() => {
      const g = [...games, ...hiddenGames].find((x) => x.id === id);
      try { return JSON.parse(g?.genres || "[]"); } catch { return []; }
    })()]));
    try {
      const { patchGame } = await import("../api.js");
      for (const id of ids) await patchGame(id, { genres });
      picked.clear(); await refresh(); renderBulkBar();
      offerUndo(`${ids.length} game(s) re-genred`, async () => {
        for (const [id, was] of before) await patchGame(id, { genres: was });
      });
    } catch (e) { appAlert(e.message); }
  });
  const del = bar.querySelector('[data-op="delete"]');
  // It said "Delete 1 game(s)?" and never which — with the selection hidden
  // under the scrim. One game is named; several are counted, and
  // either way the dialog shows them as cover + title (dialogs.js `items`).
  if (del) del.addEventListener("click", async () => {
    const doomed = ids.map((id) => all.find((g) => g.id === id)).filter(Boolean);
    const what = doomed.length === 1 ? `"${doomed[0].title}"` : `${ids.length} games`;
    if (await appConfirm(`Delete ${what}? This can't be undone.`, {
      yes: "Delete", danger: true,
      items: doomed.map((g) => ({ title: g.title,
                                  cover: mediaUrl(g.cover_path, WIDTHS.thumb) || null })),
    })) runBulk("delete");
  });
  bar.querySelector('[data-op="clear"]').addEventListener("click", exitSelect);
}

function update() {
  if (!onLibrary()) { clearInterval(pollTimer); return; }
  if (!navQuiet) renderNav();
  // P7: keep the topbar Installed/Not-installed tab in sync with the facet
  for (const b of container.querySelectorAll("#sections button"))
    b.classList.toggle("active", b.dataset.kind === installedTab);
  const title = container.querySelector("#lib-title");
  if (title) {
    // Keep the title fixed to the SECTION (e.g. "Steam") — the active topbar tab
    // shows the installed facet; appending "· Installed" used to shift the topbar.
    title.textContent = titleForFilter(filter);
    title.dataset.tip = filter.kind === "smart"
      ? (smartDescribe(filter.id, games) || "") : "";
    if (!title.dataset.tip) delete title.dataset.tip;
  }
  const grid = container.querySelector("#grid");
  // already one tile per game (sectionGames merges first) — the grid, the list,
  // the count line and the empty state all describe the same thing
  const { list: tiles, ranked } = visibleWall();
  azTitleOrder = sort === "title" && !ranked;
  renderFilterBar(tiles.length, tilesOf(games).length);
  refreshFilterCounts();
  // The badge on the Filter pill: how many facets are on. Without it the only
  // sign that the wall is filtered is the wall being short.
  const badge = container.querySelector("#filter-count");
  if (badge) {
    const n = activeFacets().length;
    badge.textContent = String(n);
    badge.hidden = n === 0;
    container.querySelector("#filter-btn")?.classList.toggle("on", n > 0);
  }
  // "No games yet — hit Scan launchers" is a lie when 400 games are simply
  // filtered out (a typo in the search, Steam+Installed with nothing
  // installed). Say which it is, and offer the way back.
  // …and "Clear them" is a lie of its own when nothing is filtering: an empty
  // SECTION (no favourites yet, nothing hidden) offered a button that cleared
  // nothing and changed nothing (V15). That case gets the way out of the
  // section instead.
  const empty = container.querySelector("#empty");
  // A search that finds nothing names what was searched: "Nothing
  // matches these filters" left the user guessing whether a typo, a chip or a stale
  // search from earlier was to blame. The term is what the user typed — always esc().
  const term = search.trim();
  const facetsOn = activeFacets().length > 0;
  const narrowing = Boolean(term) || facetsOn;
  const why = !term ? "Nothing matches these filters."
    : `No games match “${esc(term)}”${facetsOn ? " with these filters" : ""}.`;
  empty.hidden = tiles.length > 0;
  empty.innerHTML = !games.length && !hiddenGames.length
    ? "No games yet — hit “Scan launchers”."
    : narrowing
      ? `<span class="empty-why">${why}</span> <button class="ghost"
           id="clear-filters">Clear them</button>`
      : `Nothing here yet. <button class="ghost" id="show-all-games">Show all
           games</button>`;
  // "Clear them" clears the FILTERS — it is not "take me to All games".
  // It used to also reset `filter` to {kind:"all"}, so clearing a search
  // inside Favorites dumped the user back in the full library and the user lost the
  // section the user was standing in. The
  // sidebar section is where the user is, not something filtered by.
  empty.querySelector("#clear-filters")
    ?.addEventListener("click", () => clearFilters());
  // nothing is filtering, so the only way to see games is another section
  empty.querySelector("#show-all-games")?.addEventListener("click", () => {
    filter = { kind: "all" };
    update();
  });
  grid.classList.toggle("as-list", viewMode === "list");
  grid.classList.toggle("selecting", selecting);
  grid.hidden = isShelf();
  syncShelf(tiles);
  renderBulkBar();
  const scanBtn = container.querySelector("#scan");
  const scanLabel = filter.kind === "provider"
    ? `Rescan ${providerLabel(filter.id)}` : "Scan launchers";
  if (scanBtn && scanBtn.dataset.label !== scanLabel) {
    scanBtn.innerHTML = `${icon("refresh")} ${esc(scanLabel)}`;
    scanBtn.dataset.label = scanLabel;
  }
  paintLibHero();
  // Repaint only when something the wall SHOWS changed (V8) — and hand focus
  // back to the same game when it does.
  const key = wallKey(tiles);
  if (!isShelf() && (grid !== paintedGrid || key !== paintedKey)) {
    const focus = wallFocus(grid);
    const groups = tiles.length
      ? groupTiles(tiles, groupBy, { storeLabel: providerLabel }) : null;
    // only the wall of covers becomes a block of sections; the list keeps its
    // table and gets heading rows
    grid.classList.toggle("grouped", !!groups && viewMode !== "list");
    if (viewMode === "list") renderList(grid, tiles, groups);
    else if (groups) grid.replaceChildren(...groupedWall(groups));
    else grid.replaceChildren(...tiles.map(poster));
    paintedGrid = grid;
    paintedKey = key;
    restoreWallFocus(grid, focus);
  }
  if (isCardsMode()) {
    // Re-attached with the FRESH tiles on every update: attachHoverCard is
    // idempotent per (root, selector) and swaps the builder rather than
    // stacking a listener, so the 2s poll cannot leak one per repaint — the
    // exact defect that cost a whole review pass when the Library bound a document
    // listener inside its render. (Even when the covers were not repainted,
    // so the card describes the latest data.)
    const byId = new Map(tiles.map((g) => [String(g.id), g]));
    attachHoverCard(grid, ".poster", (el) => {
      const g = byId.get(el.dataset.gid);
      return g ? posterHoverCard(g) : "";
    });
  }
  decideToTop();
  decideAZ();
}

// The Shelf. It draws the SAME list the wall painted — `tiles`
// from visibleWall() — and never filters or sorts it again. The engine is
// mounted once per visit to the Shelf and handed a new list only when the
// list it draws has changed. Its handlers are written here, at module level's
// call sites, and die with the mount (unmountShelf).
function shelfHost() {
  return container?.querySelector("#shelf-host") || null;
}

function unmountShelf() {
  if (!shelfMount) return;
  shelfFocusId = shelfMount.focusId();
  shelfMount.unmount();
  shelfMount = null;
  shelfMountStyle = null;
  shelfKey = "";
}

function shelfOpenGame(g) {
  location.hash = `#/game/${g.id}`;
}

async function shelfPlayGame(g) {
  try { await (g.installed ? launchGame(g.id) : installGame(g.id)); }
  catch (err) { (await import("../repair.js")).launchFailed(g, err); }
}

function syncShelf(tiles) {
  const host = shelfHost();
  if (!host) return;
  host.hidden = !isShelf();
  if (!isShelf()) { unmountShelf(); return; }
  const styleId = shelfStyleSetting;
  const key = JSON.stringify(tiles.map((g) => [g.id, g.title, g.installed, lastPlayedMax(g),
    effectiveSecs(g)]));
  if (shelfMount && shelfMountStyle !== styleId) unmountShelf();
  if (!shelfMount) {
    shelfMount = mountShelf(host, {
      style: SHELF_STYLE_BY_ID[styleId], games: tiles, couch: false,
      heroOf: (g) => artSrc(g, "hero", libGameArt) || null,
      onOpen: shelfOpenGame, onPlay: shelfPlayGame,
    });
    shelfMountStyle = styleId;
    shelfKey = key;
    if (shelfFocusId != null) shelfMount.focusGame(shelfFocusId);
    return;
  }
  if (key !== shelfKey) {
    shelfMount.setGames(tiles);
    shelfKey = key;
  }
}

async function refresh() {
  // The keys banner is in the flow above the wall, so its state is read HERE,
  // with the games, and not by the 2 s poll: a banner that arrives after the
  // wall is painted pushes every cover down 41px (the wall jumped on each visit
  // when no key was set). A failed status read leaves the banner as it was.
  const [list, hidden, status] = await Promise.all([
    getGames(), getGames(true), metadataStatus().catch(() => null)]);
  [games, hiddenGames] = [list, hidden];
  const banner = container.querySelector("#keys-banner");
  if (status && banner) banner.hidden = status.keys_configured;
  update();
}

// The Library's two app-wide listeners, bound on the first visit and never
// again. They are written HERE, at module level, and not inside
// renderLibrary(): a closure keeps its whole enclosing scope, so the same two
// arrow functions written inside the render function kept that FIRST visit's
// `view` — every poster of the first wall — alive for as long as orbit ran,
// even though neither of them mentions it (a heap snapshot: a detached
// <main id="view"> held by document → click listener → closure context `view`).
function bindOnce() {
  if (visBound) return;
  visBound = true;
  // resume at once when somebody is looking again (idle.js)
  onSleepChange((asleep) => { if (!asleep && onLibrary()) poll(); });
  // Close every popover on an outside click — the filter panel AND the
  // View/⋯ pair, bound ONCE. These document listeners survive navigation, so
  // a per-render bind stacks forever and each stale closure pins that
  // render's whole detached DOM. `closePops` was bound here per render for
  // three rounds (+1 listener every visit to the Library, never removed)
  // while this very flag guarded its two neighbours. Look the popovers up in
  // the live document each time instead of closing over a dead `view`.
  document.addEventListener("click", (ev) => {
    const wrap = document.querySelector("#view .filter-wrap");
    const panel = document.querySelector("#view #filter-panel");
    if (wrap && panel && !wrap.contains(ev.target)) panel.hidden = true;
    for (const [btnSel, sel] of [["#view-btn", "#view-pop"], ["#more-btn", "#more-pop"]]) {
      const pop = document.querySelector(`#view ${sel}`);
      if (pop) pop.hidden = true;
      document.querySelector(`#view ${btnSel}`)?.classList.remove("on");
    }
  });
}

async function poll() {
  if (!onLibrary()) { unmountShelf(); clearInterval(pollTimer); return; }
  if (isAsleep()) return;        // it only feeds the screen, and nobody is looking
  try {
    const [status, active] = await Promise.all([metadataStatus(), getActive()]);
    const chip = container.querySelector("#meta-progress");
    if (status.pending > 0) {
      chip.hidden = false;
      chip.textContent = `⟳ Fetching ${status.done}/${status.done + status.pending}…`;
      await refresh();
    } else if (!chip.hidden) {
      chip.hidden = true;
      await refresh();
    }
    container.querySelector("#keys-banner").hidden = status.keys_configured;
    const next = new Set(active.active_game_ids);
    const changed = next.size !== activeIds.size
      || [...next].some((id) => !activeIds.has(id));
    activeIds = next;
    if (changed) update();
  } catch { /* transient — next poll will catch up */ }
}

export async function renderLibrary(view) {
  // the view is replaced below: the Shelf's engine must let go of its listeners
  // and pinned covers first (its focused game is kept in shelfFocusId)
  unmountShelf();
  container = view;
  // Select-multiple is module state and used to survive leaving the view: you
  // came back to a library where every cover had a checkbox, Play and ♥ were
  // hidden (.selecting), clicking a cover selected instead of opening it — and
  // the toolbar button rendered inactive, so nothing explained why.
  selecting = false;
  picked.clear();
  // settings BEFORE building the DOM: grid tracks must never change after
  // first layout (stale-layout engine quirk — see the WebView2 post-mortem)
  let display = {};
  try {
    const s = await getSettings();
    display = s.display ?? {};
    shelfStyleSetting = shelfStyleOf(display.shelf_style);
    libGameArt = s.game_art ?? {};      // the banner asks the same resolver
  } catch { /* defaults are fine offline */ }
  try { allTags = await getTags(); } catch { allTags = []; }
  const gridClasses = [
    ...(["s", "l"].includes(display.poster_size)
      ? [`size-${display.poster_size}`] : []),
    ...(display.show_titles ? ["titled"] : []),
    // the caption lane is TALLER in logo mode (a logo is not reliably wide —
    // half of a real library's lockups are under 2.5:1), so the row height is
    // a variant of `.titled` rather than one size for both kinds of caption
    ...(display.logo_titles ? ["logos"] : []),
  ];
  const sizeClass = gridClasses.length ? ` class="${gridClasses.join(" ")}"` : "";
  if (!viewTouched) viewMode = libraryViewOf(display.library_view);
  mergeDuplicates = display.merge_duplicates !== false;
  logoTitles = showsLogos(display);
  if (!sortInit) { sort = display.default_sort || "title"; sortInit = true; }
  // remembered like the sort (display.library_group); anything unknown in a
  // hand-edited settings.json is the ungrouped wall
  groupBy = GROUP_BYS.includes(display.library_group) ? display.library_group : "none";
  applyPendingView();                    // a saved view clicked from Home/sidebar
  if (typeof window.__presetSearch === "string") {  // Home search hand-off
    search = window.__presetSearch; window.__presetSearch = null;
    filter = { kind: "all" }; installedTab = "all"; filterModel = emptyModel();
  }
  const sel = (v) => (sort === v ? " selected" : "");
  view.innerHTML = `
    <div id="keys-banner" class="banner" hidden>
      Get game details, and covers for games outside Steam — add a free IGDB or
      SteamGridDB key in <a href="#/settings">Settings</a>.
    </div>
    <!-- One
         game's key art behind the toolbar — the game you last played, because
         that is the one this page is most likely about. Hidden when there is
         no art rather than showing an empty band. -->
    <div class="lib-hero" id="lib-hero" hidden>
      <img class="lib-hero-art" id="lib-hero-art" alt="">
      <span class="lib-hero-shade"></span>
    </div>
    <header id="topbar">
      <h1 id="lib-title" class="lib-title">All games</h1>
      <!-- the tip lives on the WRAPPER: ::after does not render on a replaced
           element, so a data-tip on the <input> itself would show nothing -->
      <span class="search-wrap" data-tip="Search by title, or filter with
field:value — genre:rpg · platform:steam · year:&gt;2015 · rating:&gt;=4 ·
installed:yes · hours:&gt;10. Combine them: doom platform:steam installed:no">
        <input id="search" type="search" placeholder="Search games…  e.g. witcher · genre:rpg · year:&gt;2015 · installed:yes">
      </span>
      <label class="sort-wrap">Sort by
      <select id="sort">
        <option value="title"${sel("title")}>Title</option>
        <option value="last_played"${sel("last_played")}>Last played</option>
        <option value="playtime"${sel("playtime")}>Playtime</option>
        <option value="release"${sel("release")}>Release date</option>
        <option value="added"${sel("added")}>Recently added</option>
        <option value="my_rating"${sel("my_rating")}>My rating</option>
      </select>
      </label>
      <!-- The old toolbar had ELEVEN controls, every one an
           identical unlabelled 40px square, spread over two rows before you
           saw a single game — and "Scan launchers", which is housekeeping,
           was the loudest thing on the screen. It is four labelled controls
           now. Nothing was removed: grid/list, S/M/L and titles all moved
           into View (they are the same question), and Select multiple,
           Surprise me and Scan launchers into the ⋯ menu. Every id and class
           is unchanged, so every existing handler still finds its button. -->
      <span class="segmented" id="sections">
        <button data-kind="all" class="${installedTab === "all" ? "active" : ""}">All Owned</button>
        <button data-kind="installed" class="${installedTab === "installed" ? "active" : ""}">Installed</button>
        <button data-kind="not_installed" class="${installedTab === "not_installed" ? "active" : ""}">Not installed</button>
      </span>
      <span class="filter-wrap">
        <button id="filter-btn" class="tb-pill" data-tip="Narrow the wall down">
          ${icon("filter", { size: 16 })}<span class="tb-lbl">Filter</span>
          <span class="tb-n" id="filter-count" hidden>0</span></button>
        <div id="filter-panel" class="filter-panel" hidden></div>
      </span>
      <span class="tb-pop-wrap">
        <button id="view-btn" class="tb-pill" data-tip="How the wall looks">
          ${icon("grid", { size: 16 })}<span class="tb-lbl">View</span></button>
        <div class="tb-pop" id="view-pop" hidden>
          <div class="tb-pop-row">
            <span class="view-toggle">
              <button id="view-grid" class="icon-btn${viewMode === "grid" ? " active" : ""}" data-tip="Grid view">${icon("grid")}</button>
              <button id="view-list" class="icon-btn${viewMode === "list" ? " active" : ""}" data-tip="List view">${icon("list")}</button>
              <button id="view-shelf" class="icon-btn${isShelf() ? " active" : ""}" data-tip="Shelf: browse the games one at a time">${icon("shelf")}</button>
            </span>
          </div>
          <!-- Cover size + titles were in Settings →
               Display, which is the one place you AREN'T looking at covers. -->
          <div class="tb-pop-row size-toggle"${isCardsMode() ? "" : " hidden"}>
            <span class="tb-pop-lbl">Cover size</span>
            <span class="view-toggle">
              ${["s", "m", "l"].map((s) => `<button class="icon-btn size-btn${
                (display.poster_size || "m") === s ? " active" : ""}" data-size="${s}"
                data-tip="${{ s: "Small", m: "Medium", l: "Large" }[s]} covers">${
                s.toUpperCase()}</button>`).join("")}
            </span>
          </div>
          <div class="tb-pop-row titles-row"${isCardsMode() ? "" : " hidden"}>
            <span class="tb-pop-lbl">Titles under covers</span>
            <button id="titles-toggle" class="icon-btn${display.show_titles ? " active" : ""}"
              data-tip="Titles under covers">Aa</button>
          </div>
          <!-- idea-logo-titles. It lives directly under the titles switch
               because it is the same question asked twice — what the caption
               SAYS — and it hides itself when there is no caption to change,
               rather than sitting there doing nothing. -->
          <div class="tb-pop-row logos-row"${
            !isCardsMode() || !display.show_titles ? " hidden" : ""}>
            <span class="tb-pop-lbl">Use the game's logo</span>
            <button id="logos-toggle" class="icon-btn${display.logo_titles ? " active" : ""}"
              data-tip="Draw each game's own logo art instead of its name (games with no logo keep the words)">${
              icon("image", { size: 15 })}</button>
          </div>
        </div>
      </span>
      <button id="whattoplay" class="tb-pill" data-tip="Pick something for me, for the time I've got">
        ${icon("sparkles", { size: 16 })}<span class="tb-lbl">Pick for me</span></button>
      <span class="tb-pop-wrap">
        <button id="more-btn" class="icon-btn" data-tip="More" data-tip-side="left">${icon("more")}</button>
        <div class="tb-pop tb-menu" id="more-pop" hidden>
          <button id="select-toggle">${icon("check", { size: 15 })} Select multiple</button>
          <button id="surprise">${icon("dice", { size: 15 })} Surprise me</button>
          <button id="scan">${icon("refresh", { size: 15 })} Scan launchers</button>
        </div>
      </span>
      <!-- The wall under headings. "Nothing" is the wall as the user
           left as it is; the sort still orders the games inside each group.
           After ⋯, beside the tabs: when the row is full it drops WITH
           them, never pushing Pick for me and ⋯ to the second line
           (library-toolbar.css, "Wrap DELIBERATELY"). -->
      <label class="sort-wrap group-wrap"${isShelf() ? " hidden" : ""}>Group by
      <select id="group">${GROUP_BYS.map((v) => `<option value="${v}"${
        groupBy === v ? " selected" : ""}>${GROUP_LABELS[v]}</option>`).join("")}
      </select>
      </label>
      <span id="meta-progress" class="chip" hidden></span>
    </header>
    <div id="filter-bar" class="filter-bar" hidden></div>
    <section id="grid"${sizeClass}></section>
    <section id="shelf-host" class="shelf-host" hidden></section>
    <p id="empty" hidden>No games yet — hit “Scan launchers”.</p>
    <button id="to-top" class="ghost to-top" hidden>${
      icon("arrowUp", { size: 15 })} Back to top</button>
    <nav id="az-strip" class="az-strip" aria-label="Jump to a letter" hidden>${
      LETTERS.map((l) => `<button class="az-l" data-letter="${l}"
        aria-label="Jump to ${l === "#" ? "numbers and symbols" : l}">${l}</button>`).join("")}</nav>`;
  if (viewMode === "grid") {
    view.querySelector("#grid").replaceChildren(...skeletonCells(12));
  }
  attachTilt(view.querySelector("#grid"));
  watchToTop(view);
  view.querySelector("#search").value = search;   // survives a Home hand-off
  // Typing calls update() per keystroke, and update() rebuilt the ENTIRE
  // sidebar — five uncached API calls each time (35 requests for "witcher"),
  // stealing focus from anything inside it. The grid still repaints
  // immediately; only the sidebar waits for a pause in typing.
  let searchIdle = null;
  view.querySelector("#search").addEventListener("input", (ev) => {
    search = ev.target.value;
    navQuiet = true;
    update();
    navQuiet = false;
    clearTimeout(searchIdle);
    searchIdle = setTimeout(() => { if (onLibrary()) renderNav(); }, 250);
  });
  // All four View controls remember now. Cover size and titles always did;
  // grid/list and sort silently did not, while sitting in the same popover —
  // and their persistent twins lived on another screen under other names
  // ("Library opens as", "Library sorts by"). Four adjacent buttons, two with
  // memory, nothing on screen saying which.
  view.querySelector("#sort").addEventListener("change", (ev) => {
    sort = ev.target.value; sortDir = 1; update();
    saveDisplay({ default_sort: sort });
  });
  view.querySelector("#group").addEventListener("change", (ev) => {
    groupBy = GROUP_BYS.includes(ev.target.value) ? ev.target.value : "none";
    update();
    saveDisplay({ library_group: groupBy });
  });
  // the strip lives in this view's DOM, so its one listener goes with it
  view.querySelector("#az-strip").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-letter]");
    if (b && !b.disabled) jumpToLetter(b.dataset.letter);
  });
  for (const mode of ["grid", "list", "shelf"]) {
    view.querySelector(`#view-${mode}`).addEventListener("click", () => {
      viewMode = mode;
      viewTouched = true;
      saveDisplay({ library_view: mode });
      for (const m of ["grid", "list", "shelf"]) {
        view.querySelector(`#view-${m}`).classList.toggle("active", m === mode);
      }
      // the cover controls mean nothing in the list — the whole ROW, label
      // and all (V4: this hid the titles BUTTON, which left "Titles under
      // covers" standing alone in the list, and never un-hid a row that had
      // been rendered hidden, so the switch was lost on the way back to grid)
      for (const el of view.querySelectorAll(".size-toggle, .titles-row")) {
        el.hidden = mode !== "grid";
      }
      // …and the logo switch means nothing without a caption to replace
      view.querySelector(".logos-row").hidden =
        mode !== "grid" || !display.show_titles;
      // the Shelf's own scrubber replaces the A–Z strip and the group headings
      view.querySelector(".group-wrap").hidden = mode === "shelf";
      update();
    });
  }

  // Cover size + titles, right where the covers are.
  // Writes the SAME settings Settings → Display writes, so the two never
  // disagree; the grid classes are swapped in place rather than re-rendering
  // (the whole view rebuild would lose scroll position and the selection).
  const applyGridLook = () => {
    const grid = view.querySelector("#grid");
    if (!grid) return;
    for (const c of ["size-s", "size-l"]) grid.classList.remove(c);
    if (["s", "l"].includes(display.poster_size)) {
      grid.classList.add(`size-${display.poster_size}`);
    }
    grid.classList.toggle("titled", !!display.show_titles);
    grid.classList.toggle("logos", !!display.logo_titles);
  };
  const saveDisplay = (patch) => {
    display = { ...display, ...patch };
    applyGridLook();
    // fire-and-forget: the look is already applied, and a failed write just
    // means it won't survive a restart — never block the click on the network.
    // Only the keys this control changed go up, through the one settings
    // queue in api.js: switch to List, change the sort, and both stick (the
    // re-read-and-resend it replaced once put `library_view` back to grid).
    saveDisplaySettings(patch).catch(() => {});
  };
  for (const btn of view.querySelectorAll(".size-btn")) {
    btn.addEventListener("click", () => {
      for (const b of view.querySelectorAll(".size-btn")) {
        b.classList.toggle("active", b === btn);
      }
      saveDisplay({ poster_size: btn.dataset.size });
    });
  }
  // Both captions switches repaint the WALL, not just a class on the grid:
  // which element each cell carries is decided in poster(), and applyGridLook
  // (all saveDisplay can do) only swaps classes. Turning titles on with logo
  // mode already on has to build the <img>s that were deliberately not built.
  view.querySelector("#titles-toggle").addEventListener("click", (ev) => {
    const on = !display.show_titles;
    ev.currentTarget.classList.toggle("active", on);
    saveDisplay({ show_titles: on });
    logoTitles = showsLogos(display);
    view.querySelector(".logos-row").hidden = !isCardsMode() || !on;
    update();
  });
  view.querySelector("#logos-toggle").addEventListener("click", (ev) => {
    const on = !display.logo_titles;
    ev.currentTarget.classList.toggle("active", on);
    saveDisplay({ logo_titles: on });
    logoTitles = showsLogos(display);
    update();
  });
  for (const btn of view.querySelectorAll("#sections button")) {
    btn.addEventListener("click", () => {
      installedTab = btn.dataset.kind;   // P7: a FACET on the current section, not a section switch
      update();
    });
  }
  view.querySelector("#scan").addEventListener("click", async (ev) => {
    // V2: captured BEFORE the first await — `ev.currentTarget` is null after
    // one, so the old `finally` threw instead of re-enabling: the button stayed
    // dead until the next visit, and a scan that failed said nothing at all.
    const btn = ev.currentTarget;
    btn.disabled = true;
    const isFolder = filter.kind === "provider" && isCustomSource(filter.id);
    const only = filter.kind === "provider" ? filter.id : null;
    const task = beginTask(only ? `Rescanning ${providerLabel(only)}…`
                                : "Scanning launchers…");
    try {
      if (isFolder) {
        const r = await scanFolders(filter.id);
        await reviewFolderCandidates(r.candidates);
      } else {
        await scanProviders(only);
      }
      await refresh();
    } catch (err) {
      appAlert(err.message);
    } finally { endTask(task); btn.disabled = false; }
  });
  view.querySelector("#whattoplay").addEventListener("click", () => openWhatToPlay());
  view.querySelector("#surprise").addEventListener("click", () => {
    const pool = visible();
    if (pool.length) {
      const g = pool[Math.floor(Math.random() * pool.length)];
      location.hash = `#/game/${g.id}`;
    }
  });
  view.querySelector("#select-toggle").addEventListener("click", () => {
    if (selecting) exitSelect(); else enterSelect();
  });
  // The filter popover hangs from `right: 0` of the Filter button. When the
  // toolbar wraps (somewhere between 860 and 880px — an emergent flex-wrap
  // point, not a breakpoint anyone wrote) the button drops to a second row far
  // to the LEFT, and a 288px panel hung from it reached back BEHIND the
  // sidebar: measured at 820px it spanned x=177..465 against a rail ending at
  // 230, hiding 53px of itself and slicing the left edge off all 73 option
  // rows — "ttle.net", "ic Games", "eam".
  //
  // A media query would have to guess where that wrap happens and would be
  // wrong the next time a control joins the toolbar (at 880px `left: 0` threw
  // it 210px off the RIGHT edge instead). So measure at open time and hand CSS
  // a px value — the same habit as `--fit-w` for shelves.
  function keepPanelOnScreen(panel) {
    panel.style.left = "";                         // start from the CSS default
    const rail = document.querySelector("#sidebar");
    const floor = (rail ? rail.getBoundingClientRect().right : 0) + 8;
    const box = panel.getBoundingClientRect();
    if (box.left >= floor) return;                 // right-anchored is fine
    const host = panel.offsetParent?.getBoundingClientRect();
    if (!host) return;
    panel.style.left = `${Math.round(floor - host.left)}px`;
    panel.style.right = "auto";
    // …and if hanging it rightwards would now leave the window, pull it back.
    const after = panel.getBoundingClientRect();
    const ceiling = document.documentElement.clientWidth - 8;
    if (after.right > ceiling) {
      panel.style.left =
        `${Math.round(ceiling - after.width - host.left)}px`;
    }
  }
  // The View popover and the ⋯ menu. One handler for both: open one,
  // close the other, and close either on any click outside — the same contract
  // the filter panel already uses. `closePops` also takes the pill's "open"
  // highlight off; on its own the outside click left View lit with nothing open.
  const pops = [["#view-btn", "#view-pop"], ["#more-btn", "#more-pop"]];
  const closePops = () => pops.forEach(([btnSel, sel]) => {
    const el = view.querySelector(sel);
    if (el) el.hidden = true;
    view.querySelector(btnSel)?.classList.remove("on");
  });
  const filterBtn = view.querySelector("#filter-btn");
  filterBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    // V11: Filter is the third popover here. It stopped its click reaching the
    // document (which closes the other two), so opening it over an open View
    // menu painted the two on top of each other.
    closePops();
    const panel = view.querySelector("#filter-panel");
    if (panel.hidden) renderFilterPanel();
    panel.hidden = !panel.hidden;
    if (!panel.hidden) keepPanelOnScreen(panel);
  });
  for (const [btnSel, popSel] of pops) {
    const btn = view.querySelector(btnSel);
    const pop = view.querySelector(popSel);
    if (!btn || !pop) continue;
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const wasOpen = !pop.hidden;
      closePops();
      view.querySelector("#filter-panel").hidden = true;
      pop.hidden = wasOpen;
      btn.classList.toggle("on", !pop.hidden);
    });
    // a click inside must not close it (you change size, then titles, then go)
    pop.addEventListener("click", (ev) => ev.stopPropagation());
  }
  renderFilterBar();
  clearInterval(pollTimer);
  pollTimer = setInterval(poll, 2000);
  bindOnce();
  // The cover counts were removed on request, so the
  // wall no longer fetches them. The same numbers still feed the Achievements
  // screen, the game page and the backlog, all off /api/achievements/summary.
  refresh().then(poll);
}
