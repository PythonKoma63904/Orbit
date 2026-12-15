// Shared sidebar nav (#nav), used by Home, Library and Collection views so the
// static frame + collapsible folders stay identical across views.
import { getCollections, getSettings, getTags, getViews,
         getUserCollections, patchSettings } from "./api.js";
import { deserializeView } from "./filters.js";
import { pileCounts, backlogPool } from "./backlog-derive.js";
import { providerLabel, isCustomSource } from "./labels.js";
import { icon } from "./icons.js";
import { brandMark } from "./brands.js";
import { esc } from "./text.js";
import { mediaUrl, WIDTHS, focusStyle } from "./game-art.js";
import { FOLDER_ORDER, folderForActive, isOpen, setOpen, autoOpen,
         frameItems } from "./nav-folders.js";
import { paintTopBar } from "./topbar.js";

// The folder we last auto-opened for the active view — so the library's 2 s poll
// re-render doesn't keep re-opening a folder the user just collapsed.
let lastActiveFolder = null;

// The most recent render args, so editor actions can repaint the sidebar.
let lastArgs = null;

// "Show all" state for a long Collections list
// session-only, survives the 2 s poll re-render.
let collectionsExpanded = false;
const COLLECTIONS_CAP = 8;

// A provider that belongs under "My folders", not Launchers.
const isMine = (p) => p === "manual" || isCustomSource(p);

// `lead` is raw HTML placed before the label (an icon SVG, a brand logo, or a
// small cover thumbnail).
function item(label, count, active, onclick, lead = "") {
  const a = document.createElement("button");
  a.className = "nav-item" + (active ? " active" : "");
  a.innerHTML = count == null
    ? `${lead}<span class="nav-label">${esc(label)}</span>`
    : `${lead}<span class="nav-label">${esc(label)}</span><span class="nav-count">${count}</span>`;
  a.addEventListener("click", onclick);
  return a;
}

// A row whose name the two-line clamp cut ("THE LORD OF…") shows the whole
// name on hover, through the one `[data-tip]` card (qa30-coll-names). Measured
// at the moment of hovering, not at render: the rail is resizable, so a name
// that fits now may not after a drag. A row that fits gets NO tip — a tooltip
// repeating the visible text is noise — and a row with a tip of its own keeps
// it. Bound once on #nav (it outlives every route) and before the body-level
// tip listener sees the same pointerover, so the tip is there when it looks.
let cutTipsBound = false;
function bindCutTips(nav) {
  if (cutTipsBound) return;
  cutTipsBound = true;
  const mark = (ev) => {
    const row = ev.target.closest?.(".nav-item");
    const label = row?.querySelector(".nav-label");
    if (!label || (row.dataset.tip && !row.dataset.cutTip)) return;
    if (label.scrollHeight > label.clientHeight || label.scrollWidth > label.clientWidth) {
      row.dataset.tip = label.textContent;
      row.dataset.cutTip = "1";
    } else if (row.dataset.cutTip) {
      delete row.dataset.tip;
      delete row.dataset.cutTip;
    }
  };
  nav.addEventListener("pointerover", mark);
  nav.addEventListener("focusin", mark);
}

// URL keyspec for a (possibly merged) collection: "franchise:10~franchise:20".
export function collectionKeyspec(c) {
  return (c.keys ?? [{ kind: c.kind, id: c.id }])
    .map((k) => `${k.kind}:${k.id}`).join("~");
}

// local media path or fetched https URL — both render
const artSrc = (v) => mediaUrl(v, WIDTHS.thumb);

// Member games of a (franchise) collection, from the already-loaded library.
export function collectionMembers(games, c) {
  const keys = c.keys ?? [{ kind: c.kind, id: c.id }];
  return games.filter((g) => JSON.parse(g.franchises || "[]").some(
    (f) => keys.some((k) => k.kind === f.kind && k.id === f.id)));
}

// Cover thumbnail for a collection: the chosen lead art
// settings.collection_leads) wins; else the first member with art.
function collectionThumb(games, c, leads = {}) {
  const lead = leads[collectionKeyspec(c)];
  if (lead) {
    return `<span class="nav-thumb"><img loading="lazy" src="${esc(artSrc(lead))}" alt=""></span>`;
  }
  const member = collectionMembers(games, c).find((g) => g.cover_path);
  return member
    ? `<span class="nav-thumb"><img loading="lazy" src="${esc(mediaUrl(member.cover_path, WIDTHS.thumb))}"
        style="${focusStyle(member, member.cover_path)}" alt=""></span>`
    : icon("folder");
}

// --- collapsible-folder open state, persisted across launches ---
function loadOpenFolders() {
  try { return JSON.parse(localStorage.getItem("nav.openFolders")) || []; }
  catch { return []; }
}
function saveOpenFolders(list) {
  try { localStorage.setItem("nav.openFolders", JSON.stringify(list)); }
  catch { /* storage disabled — fine, folders just won't persist */ }
}

// One collapsible folder: a caption button (chevron + label + count) over a
// container of child rows. Returns null when empty (hide empty groups). Clicking
// the caption toggles the `.open` class, updates aria-expanded, and persists.
function folderBlock(id, label, children, openList, count = null,
                     onAdd = null) {
  // an empty group still shows when it has a ＋ (you can create the first
  // folder/collection right from the sidebar
  if (!children.length && !onAdd) return null;
  const wrap = document.createElement("div");
  wrap.className = "nav-folder";
  wrap.dataset.folder = id;
  const openNow = isOpen(openList, id);
  if (openNow) wrap.classList.add("open");

  const box = document.createElement("div");
  box.className = "nav-folder-items";
  box.id = `nav-folder-${id}-items`;
  box.replaceChildren(...children);

  // The caption ROW holds three siblings: the toggle, an optional ＋ and the
  // count. The ＋ used to be a `<span role="button">` INSIDE the toggle — a
  // button may not contain another control, and a span with a role is not
  // operable from the keyboard — so it is a real <button> beside it now.
  const head = document.createElement("div");
  head.className = "nav-folder-head";
  const cap = document.createElement("button");
  cap.className = "nav-folder-cap";
  cap.setAttribute("aria-expanded", String(openNow));
  cap.setAttribute("aria-controls", box.id);
  cap.innerHTML =
    `<span class="nav-folder-chevron">${icon("chevronRight", { size: 14 })}</span>` +
    `<span class="nav-folder-label">${esc(label)}</span>`;
  cap.addEventListener("click", () => {
    const nowOpen = wrap.classList.toggle("open");
    cap.setAttribute("aria-expanded", String(nowOpen));
    saveOpenFolders(setOpen(loadOpenFolders(), id, nowOpen));
  });
  head.append(cap);
  if (onAdd) {
    const add = document.createElement("button");
    add.className = "nav-folder-add";
    add.type = "button";
    add.textContent = "＋";
    add.setAttribute("aria-label", `Add to ${label}`);
    add.dataset.tip = `Add to ${label}`;
    add.addEventListener("click", () => onAdd());
    head.append(add);
  }
  const num = document.createElement("span");
  num.className = "nav-folder-count";
  num.textContent = String(count ?? children.length);
  head.append(num);
  // The whole row still toggles for the mouse (it was one big button): a click
  // on the padding or the count lands on the row, not on either button.
  head.addEventListener("click", (ev) => {
    if (!ev.target.closest(".nav-folder-cap, .nav-folder-add")) cap.click();
  });

  wrap.append(head, box);
  return wrap;
}

// What a sidebar row that opens the library does when its page didn't say
// otherwise: preset the filter, then go. ONE copy, here. Stats and
// Achievements passed nothing at all, so every library row on those pages threw
// "goLibrary is not a function" — and kept throwing on every page after them,
// because the sidebar is only filled once and the next page inherits it.
async function openLibrary(next) {
  const { presetFilter } = await import("./views/library.js");
  presetFilter(next);
  if (location.hash === "#/library") {
    // Already there (the fallback sidebar can win the race on a cold load of
    // the library): setting the same hash fires nothing, so the row would be
    // dead. Re-enter the view instead; it reads the preset.
    const { navigate } = await import("./router.js");
    navigate();
  } else {
    location.hash = "#/library";
  }
}

/**
 * @param games        all non-hidden games
 * @param hiddenGames  hidden games (for the Hidden entry + count)
 * @param active       {kind:"home"} | {kind:"all"|"installed"|"hidden"|"favorite"|"backlog"|"finished"}
 *                     | {kind:"provider", id} | {kind:"collection", key}
 *                     | {kind:"tag", id} | {kind:"smart", id}
 * @param goLibrary    fn(filter) — Library sets local state in place; leave it
 *                     out and the default presets the filter then navigates to
 *                     #/library (what every other page wants)
 */
/**
 * Fill the sidebar for a view that doesn't build one itself. Home, Library,
 * Backlog, Store, Stats, Discover and Collection all call renderSidebarNav
 * with their own `active` highlight — but Wishlist, Storage, Settings,
 * Calendar, Connections and the game page never did, so opening one of them
 * FIRST (a desktop shortcut, an orbit:// link, a reload) left the whole
 * sidebar blank. No-op when a view already filled it, so the pages
 * that do it properly never render twice.
 */
export async function ensureSidebarNav() {
  const nav = document.getElementById("nav");
  if (!nav || nav.childElementCount) return;
  const { getGames } = await import("./api.js");
  const [games, hiddenGames] = await Promise.all([
    getGames().catch(() => []),
    getGames({ hidden: true }).catch(() => []),
  ]);
  if (nav.childElementCount) return;          // a view won the race — leave it
  await paintSidebarNav({ games, hiddenGames, active: null, fallback: true });
}

/** The page on screen has no entry in #nav: drop the old page's highlight,
 * and forget it too — the sidebar's own actions (a folder's picture, adding a
 * folder) re-render from `lastArgs` and would otherwise light it again. */
export function clearNavActive() {
  if (lastArgs) lastArgs = { ...lastArgs, active: null };
  for (const a of document.querySelectorAll("#nav .nav-item.active, #navbar .nb-place.active")) {
    a.classList.remove("active");
  }
}

// How many of the VIEWS' own renders are in flight. The fallback above and a
// view's render race on a fresh load (both start with #nav empty and both
// await five fetches), and whichever wrote last won: a fresh load of
// #/backlog could come up with no BACKLOG highlight at all. The fallback now
// gives way at the moment it would write — to a view's render that is still
// running (it will paint) or one that already painted. A view that starts
// later writes later, so it wins on its own.
let viewRenders = 0;

export async function renderSidebarNav(args) {
  viewRenders++;
  try { await paintSidebarNav({ ...args, fallback: false }); }
  finally { viewRenders--; }
}

/** Paint the sidebar again for the page already on screen, after something
 * it shows has changed — a folder's picture, a collection pinned or unpinned
 * on its own page. No-op before any view has painted it.
 * `games: true` when the GAMES changed (a folder linked or removed): the rows
 * and their counts are built from the list, and repainting from the one it
 * already had showed a newly linked folder nowhere until the user left the page. */
export async function refreshSidebarNav({ games = false } = {}) {
  if (!lastArgs) return undefined;
  if (games) {
    const { getGames } = await import("./api.js");
    const [all, hiddenGames] = await Promise.all([getGames(), getGames(true)]);
    lastArgs = { ...lastArgs, games: all, hiddenGames };
  }
  return renderSidebarNav(lastArgs);
}

// --- one place, as DATA (topbar-nav) --------------------------------------
// The rail's rows and the top bar's buttons and menu rows are all built from
// these, so a place has ONE label, ONE count and ONE click. `kind` is the frame
// kind (or the group's own name); `cls` is the rail row's extra class.
function place(p) {
  return { kind: "", label: "", count: null, active: false, onclick: () => {},
           lead: "", cls: "", provider: null, edit: null, ...p };
}

// The rail's row for a place: the same nav-item button it always was.
function railRow(p) {
  const el = item(p.label, p.count, p.active, p.onclick, p.lead);
  if (p.cls) el.classList.add(p.cls);
  if (p.provider) el.dataset.provider = p.provider;   // CSS tints the row in the brand colour
  if (p.edit) el.append(p.edit());
  return el;
}

// ✎ on a My-folders row rail-side: pick the artwork that fronts it.
function folderEdit(p, games) {
  const edit = document.createElement("span");
  edit.className = "nav-edit";
  edit.dataset.tip = "Choose artwork for this folder";
  edit.textContent = "✎";
  edit.addEventListener("click", async (ev) => {
    ev.stopPropagation();
    const { openArtPicker } = await import("./edit-art.js");
    const picked = await openArtPicker({
      title: `Artwork for "${providerLabel(p)}"`,
      sub: "Fronts this folder in the sidebar — filter your own covers, or fetch extra art.",
      choices: games.filter((g) => g.cover_path).map((g) => (
        { src: mediaUrl(g.cover_path, WIDTHS.cover), label: g.title,
          value: g.cover_path })),
      kind: "cover",
      searchTerm: providerLabel(p),
    });
    if (!picked) return;
    try {
      await patchSettings((s) => ({ folder_art: { ...(s.folder_art ?? {}), [p]: picked } }));
      refreshSidebarNav();
    } catch { /* next poll repaints */ }
  });
  return edit;
}

// "＋" on My folders: link a new folder. Shared by both navigations.
async function addWatchedFolder() {
  try {
    const { pickFolder, addFolder } = await import("./api.js");
    const p = await pickFolder();
    if (!p.path) return;
    const r = await addFolder({ path: p.path });
    const { reviewFolderCandidates } = await import("./folder-review.js");
    await reviewFolderCandidates(r.candidates || []);
    refreshSidebarNav({ games: true });
  } catch (err) {
    const { appAlert } = await import("./dialogs.js");
    appAlert(err.message);
  }
}

// "＋" on Collections: a hand-picked collection, created right here.
async function newCollection() {
  try {
    const { appPrompt } = await import("./dialogs.js");
    const name = await appPrompt({ title: "New collection",
      label: "Name it — e.g. Games with Friends",
      placeholder: "Games with Friends" });
    if (!name || !name.trim()) return;
    const { createUserCollection } = await import("./api.js");
    const created = await createUserCollection(name.trim());
    location.hash = `#/collection/user:${created.id}`;
  } catch (err) {
    const { appAlert } = await import("./dialogs.js");
    appAlert(err.message);
  }
}

async function paintSidebarNav({ games, hiddenGames, active,
                                 goLibrary = openLibrary, fallback }) {
  let collections = [], settingsAll = {}, tags = [], views = [], userColls = [];
  try {
    [collections, settingsAll, tags, views, userColls] = await Promise.all([
      getCollections().catch(() => []),
      getSettings().catch(() => ({})),
      getTags().catch(() => []),
      getViews().catch(() => []),
      getUserCollections().catch(() => [])]);
  } catch { /* offline: skip */ }
  window.__navTags = tags;          // shared cache for the library title lookup
  const display = settingsAll.display ?? {};
  const folderArt = settingsAll.folder_art ?? {};
  const leads = settingsAll.collection_leads ?? {};
  const navPrefs = display.nav ?? {};
  const hidden = new Set(display.hidden_providers ?? []);
  const nav = document.getElementById("nav");
  if (!nav) return;
  bindCutTips(nav);
  if (fallback && (viewRenders > 0 || nav.childElementCount)) return;
  lastArgs = { games, hiddenGames, active, goLibrary };
  const is = (kind, id) =>
    active?.kind === kind && (id === undefined || active.id === id);
  const providers = [...new Set(games.map((g) => g.provider))]
    .sort().filter((p) => !hidden.has(p));
  const activeFolder = folderForActive(active, isMine);
  // Seed-open the active view's folder on a real navigation (not on the 2 s poll
  // re-render), then leave it under the user's control ("remembered").
  const saved = loadOpenFolders();
  const openList = autoOpen(saved, activeFolder, lastActiveFolder);
  if (openList !== saved) saveOpenFolders(openList);
  lastActiveFolder = activeFolder;

  // --- static frame: always present, fixed order, dimmed at 0. Store and
  // Backlog are their own PAGES (Backlog was repointed to #/backlog with the
  // pile count in Batch A) — the other rows preset a library filter. ---
  // ONE derive call for BOTH numbers: pileCounts already walks the merged pool
  // and returns `total` (the pile) beside `finished` (what left it). Asking
  // pileGames for one and counting statuses for the other would be two answers
  // to the same question, which is how they drift apart.
  // The frame counts the same merged pool the wall shows: a game owned on two
  // stores is one cover, so it is one game here too ("All games 306" over a
  // wall of 287 was the sidebar counting rows).
  const pool = backlogPool(games, display);
  const pile = pileCounts(pool);
  const frame = frameItems({ games: pool, navPrefs,
      backlogCount: pile.total, finishedCount: pile.finished }).map((f) => place({
    kind: f.kind, label: f.label, count: f.count, active: is(f.kind),
    lead: icon(f.icon), cls: f.empty ? "nav-empty" : "",
    onclick: f.kind === "home" ? () => { location.hash = "#/"; }
      : f.kind === "store" ? () => { location.hash = "#/store"; }
      : f.kind === "backlog" ? () => { location.hash = "#/backlog"; }
      : () => goLibrary({ kind: f.kind }),
  }));

  // --- pinned user collections: top-level sections of their own, right under
  // the frame. Pin/unpin lives on the
  // collection page; the ids sit in display.pinned_collections. ---
  const pinnedIds = new Set(display.pinned_collections ?? []);
  const pinned = userColls.filter((u) => pinnedIds.has(u.id)).map((uc) => {
    const key = `user:${uc.id}`;
    return place({
      kind: "collection", label: uc.name, count: uc.count, cls: "nav-pinned",
      active: active?.kind === "collection" && active.key === key,
      onclick: () => { location.hash = `#/collection/${key}`; },
      lead: uc.cover_path
        ? `<span class="nav-thumb"><img loading="lazy" src="${esc(mediaUrl(uc.cover_path, WIDTHS.thumb))}" alt=""></span>`
        : icon("bookmark"),
    });
  });

  // --- the groups, by id. Each is its label, its places, its count and the
  // ＋ it offers (if any); the rail folds them into collapsible blocks and the
  // top bar into dropdowns. Empty groups are dropped by whichever paints them.
  const groups = {};
  const providerPlace = (p) => place({
    kind: "provider", provider: p, label: providerLabel(p),
    count: games.filter((g) => g.provider === p).length,
    active: is("provider", p),
    onclick: () => goLibrary({ kind: "provider", id: p }),
    lead: isMine(p) && folderArt[p]
      ? `<span class="nav-thumb"><img loading="lazy" src="${esc(artSrc(folderArt[p]))}" alt=""></span>`
      : brandMark(p) || (isMine(p) ? icon("folder") : icon("gamepad")),
    edit: isMine(p) ? () => folderEdit(p, games) : null,
  });
  // Launchers — real store launchers only; the user's linked folders and
  // manual adds moved to their own "My folders" group.
  groups.launchers = { label: "Launchers", count: null, onAdd: null,
    places: providers.filter((p) => !isMine(p)).map(providerPlace) };
  groups.folders = { label: "My folders", count: null, onAdd: addWatchedFolder,
    places: providers.filter(isMine).map(providerPlace) };

  // Collections — franchise + user collections, capped with a "Show all" row
  // when the list gets long.
  if (navPrefs.collections !== false) {
    const all = [];
    for (const c of collections) {
      const key = collectionKeyspec(c);
      all.push(place({ kind: "collection", label: c.name, count: c.count,
        active: active?.kind === "collection" && active.key === key,
        onclick: () => { location.hash = `#/collection/${key}`; },
        lead: collectionThumb(games, c, leads) }));
    }
    for (const uc of userColls) {
      const key = `user:${uc.id}`;
      const lead = leads[key] || uc.cover_path;
      all.push(place({ kind: "collection", label: uc.name, count: uc.count,
        active: active?.kind === "collection" && active.key === key,
        onclick: () => { location.hash = `#/collection/${key}`; },
        lead: lead
          ? `<span class="nav-thumb"><img loading="lazy" src="${esc(artSrc(lead))}" alt=""></span>`
          : icon("bookmark") }));
    }
    const total = all.length;
    let shown = all;
    if (total > COLLECTIONS_CAP + 1 && !collectionsExpanded) {
      // keep the active collection visible even when it sits below the cap
      shown = all.slice(0, COLLECTIONS_CAP);
      for (const p of all.slice(COLLECTIONS_CAP)) if (p.active) shown.push(p);
      shown = [...shown, place({ kind: "more", label: `Show all ${total}…`,
        cls: "nav-more", lead: icon("chevronRight", { size: 14 }),
        onclick: () => {
          collectionsExpanded = true;
          renderSidebarNav({ games, hiddenGames, active, goLibrary });
        } })];
    } else if (total > COLLECTIONS_CAP + 1) {
      shown = [...all, place({ kind: "more", label: "Show fewer",
        cls: "nav-more", lead: icon("chevronRight", { size: 14 }),
        onclick: () => {
          collectionsExpanded = false;
          renderSidebarNav({ games, hiddenGames, active, goLibrary });
        } })];
    }
    groups.collections = { label: "Collections", count: total, onAdd: newCollection,
      places: shown, all };
  }

  // Tags.
  if (navPrefs.tags !== false) {
    groups.tags = { label: "Tags", count: null, onAdd: null, places: tags.map((t) => place({
      kind: "tag", label: t.name, count: t.count,
      active: active?.kind === "tag" && active.id === t.id,
      onclick: () => goLibrary({ kind: "tag", id: t.id }),
      lead: `<span class="nav-dot" style="background:${esc(t.color)}"></span>`,
    })) };
  }

  // Saved views.
  if (navPrefs.saved_views !== false) {
    groups.saved_views = { label: "Saved views", count: null, onAdd: null,
      places: views.map((v) => place({ kind: "view", label: v.name,
        onclick: () => {
          window.__applyView = deserializeView(v.filter_json);
          goLibrary({ kind: "all" });
        },
        lead: icon("bookmark") })) };
  }

  // (The "Smart" sidebar section was removed —
  // smart groupings still exist in couch mode and as library filters.)

  // Hidden — its own category at the very bottom, only when present
  if (hiddenGames.length) {
    groups.hidden = { label: "Hidden", count: hiddenGames.length, onAdd: null,
      places: [place({ kind: "hidden", label: "Hidden games",
        count: hiddenGames.length, active: is("hidden"),
        onclick: () => goLibrary({ kind: "hidden" }), lead: icon("eyeOff") })] };
  }

  const children = [...frame.map(railRow), ...pinned.map(railRow)];
  for (const id of FOLDER_ORDER) {
    const g = groups[id];
    if (!g) continue;
    const block = folderBlock(id, g.label, g.places.map(railRow), openList,
                              g.count, g.onAdd);
    if (block) children.push(block);
  }
  nav.replaceChildren(...children);

  // The same places, once more, for the top bar (topbar.js) — when it is not
  // the one on screen it still paints, so switching to it is instant.
  paintTopBar({ frame, pinned, groups, navPrefs });
}
